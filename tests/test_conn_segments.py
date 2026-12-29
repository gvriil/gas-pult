"""«Подключения» по сегментам (владелец 19.12): Модели и подписки / Связь / Данные / Компьютеры / Для бизнеса.
Один код для владельца, участника и пространства — разница только в правах: входы «Компьютеры» и «Токены 1С и CRM»
показываются при тех же условиях, что были у пунктов настроек. Проверяем в node на каталоге пульта (mcp.CATS,
PRESETS, CONNECTORS)."""
# ruff: noqa: E501  (в строках node — JavaScript)
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from gas_pult import mcp

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="нужен node")


def node(tmp_path, body: str):
    (tmp_path / "c.mjs").write_text((WEB / "js/connections.js").read_text(encoding="utf-8"), encoding="utf-8")
    code = ("globalThis.esc = (x) => String(x); globalThis.mono = (t, id) => `<i>${id}</i>`;\n"
            "globalThis.isGuest = () => globalThis.__guest === true;\n"
            "globalThis.FOCUS = false; globalThis.LANG = 'ru';\n"
            "globalThis.PERS = () => ['owner', 'member', 'admin'].includes(meta.role) && !meta.space;\n"
            "globalThis.CHAN = () => PERS() || (!!meta.space?.channels && ['member', 'admin'].includes(meta.role));\n"
            f"const C = await import('{tmp_path / 'c.mjs'}');\n" + body)
    r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_every_catalog_section_lands_in_a_segment(tmp_path):
    cats = sorted({c["id"] for c in mcp.CATS} | {p["cat"] for p in mcp.PRESETS} | {c["cat"] for c in mcp.CONNECTORS})
    got = node(tmp_path, f"const L = {json.dumps(cats)};\n"
                         "console.log(JSON.stringify(Object.fromEntries(L.map((c) => [c, C.segOf(c)]))));")
    assert got["ai"] == "models" and got["messengers"] == "link" and got["mail"] == "link"
    assert got["docs"] == "data" and got["research"] == "data" and got["other"] == "data"
    assert set(got.values()) <= {"models", "link", "data", "pc", "biz", "dev"}
    segs = node(tmp_path, "console.log(JSON.stringify(C.SEGS.map((s) => s[1])));")
    assert segs == ["Связь", "Модели и подписки", "Данные", "Компьютеры", "Для бизнеса", "Для работы с кодом",
                    "Только в Claude"]
    unknown = node(tmp_path, "console.log(JSON.stringify(C.segOf('новый-раздел-сервера')));")
    assert unknown == "data"                                                                   # неизвестный — «Данные»


@pytest.mark.parametrize("role,space,focus,pc,biz", [
    ("owner", False, False, True, True),
    ("owner", True, False, True, False),           # владелец внутри пространства — токены только в своём
    ("admin", False, False, False, False),
    ("member", False, False, False, False),
    ("member", True, False, False, True),          # человек пространства — свои токены
    ("viewer", True, False, False, False),
    ("owner", False, True, False, False),          # по фокус-ссылке входов нет
])
def test_entry_tiles_follow_the_old_settings_rules(tmp_path, role, space, focus, pc, biz):
    body = (f"globalThis.meta = {{ role: '{role}', space: {str(space).lower()} }};\n"
            f"const d = {{ focus: {str(focus).lower()} }};\n"
            "console.log(JSON.stringify({ pc: C.goTiles('pc', d).includes('data-go=\"bridge\"'),"
            " biz: C.goTiles('biz', d).includes('data-go=\"apitokens\"'),"
            " gcal: C.goTiles('data', d).includes('data-go=\"gcal\"') }));")
    got = node(tmp_path, body)
    gcal = space and role in ("member", "admin") and not focus                # «Данные» человека пространства (0015)
    assert got == {"pc": pc, "biz": biz, "gcal": gcal}, (role, space, focus, got)


def test_developer_things_go_to_their_own_group(tmp_path):
    got = node(tmp_path, "console.log(JSON.stringify(Object.fromEntries("
                         "[['github', 'other'], ['linear', 'other'], ['http', 'other'], ['stdio', 'other'], ['context7', 'research'],"
                         " ['notion', 'docs'], ['gdrive', 'docs'], ['gmail', 'mail']].map(([i, c]) => [i, C.segOf(c, i)]))));")
    assert [got[i] for i in ("github", "linear", "http", "stdio", "context7")] == ["dev"] * 5
    assert [got[i] for i in ("notion", "gdrive", "gmail")] == ["data", "data", "link"]       # не разработческое — на месте


@pytest.mark.parametrize("role,space,guest", [("owner", False, False), ("admin", False, False), ("member", False, False),
                                              ("member", True, False), ("member", True, True), ("owner", True, False)])
def test_link_group_is_the_same_for_every_role(tmp_path, role, space, guest):
    """Связь: почта и уведомления — всем, кроме наблюдателя; Telegram — тому, у кого его ещё нет (гостю)."""
    body = (f"globalThis.meta = {{ role: '{role}', space: {str(space).lower()} }}; globalThis.__guest = {str(guest).lower()};\n"
            "const t = C.goTiles('link', { focus: false });\n"
            "console.log(JSON.stringify({ email: t.includes('data-go=\"email\"'), push: t.includes('data-go=\"push\"'),"
            " tg: t.includes('data-go=\"tg\"') }));")
    assert node(tmp_path, body) == {"email": True, "push": True, "tg": guest}


def test_link_group_has_nothing_for_viewer_and_focus(tmp_path):
    for meta, focus in (("viewer", "false"), ("member", "true")):
        body = (f"globalThis.meta = {{ role: '{meta}' }}; console.log(JSON.stringify(C.goTiles('link', {{ focus: {focus} }})));")
        assert node(tmp_path, body) == ""


@pytest.mark.parametrize("space,role,shown", [(True, "member", True), (False, "member", False), (True, "viewer", False)])
def test_space_servers_tile_is_in_developer_group(tmp_path, space, role, shown):
    body = (f"globalThis.meta = {{ role: '{role}', space: {str(space).lower()} }};\n"
            "console.log(JSON.stringify(C.goTiles('dev', { focus: false }).includes('data-go=\"smcp\"')));")
    assert node(tmp_path, body) is shown


@pytest.mark.parametrize("stub,want", [("globalThis.dev = (c) => c === 'dev_models_mcp';", True),
                                       ("globalThis.dev = () => false;", False), ("", True)])
def test_developer_group_follows_the_personal_dev_mode_in_both_modes(tmp_path, stub, want):
    """Режим разработчика включён — группа «Для работы с кодом» видна; выключен — её нет; нет признака — как у владельца."""
    assert node(tmp_path, stub + "\nconsole.log(JSON.stringify(C.devOn()));") is want


def test_developer_group_follows_the_personal_dev_mode():
    js = (WEB / "js/connections.js").read_text(encoding="utf-8")
    assert 'const devOn = () => typeof dev !== "function" || dev("dev_models_mcp");' in js
    assert 'if (id === "dev" && !devOn()) return "";' in js                      # режим разработчика выключен — группы нет


def test_items_survive_partial_answer():
    """Ответ /api/mcp у человека пространства может не нести presets и connectors — экран не падает."""
    js = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/connections.js").read_text(encoding="utf-8")
    assert "(d.presets || []).forEach(" in js and "(d.connectors || []).forEach(" in js


def test_polish_scroll_margin_back_button_and_order():
    """Заголовок группы не прячется под липким поиском; «назад» не закрывает поле; неподдерживаемое — в конце группы."""
    root = Path(__file__).resolve().parent.parent / "src/gas_pult/web"
    js = (root / "js/connections.js").read_text(encoding="utf-8")
    html = (root / "index.html").read_text(encoding="utf-8")
    assert "scroll-margin-top: calc(" in js
    assert "body:has(.cn-search) .top.hide #backBtn { visibility: hidden;" in html
    # «Связь»: сначала свои плитки (Telegram, почта, уведомления), потом доступные карточки, в конце неподдерживаемое
    first = js.index('id === "link" ? go : ""')
    ok = js.index('mine.filter((x) => x.st !== "no")', first)
    bad = js.index('mine.filter((x) => x.st === "no")', ok)
    assert first < ok < bad


def test_sticky_search_follows_visible_header():
    """Липкий поиск стоит под видимой шапкой при любом способе перехода: top считается от --nz-top (placeNotices),
    а не от «шапка спрятана по прокрутке»."""
    js = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/connections.js").read_text(encoding="utf-8")
    assert "top: max(0px, calc(var(--nz-top, 8px) - 8px))" in js
    assert "scroll-margin-top: calc(max(0px, var(--nz-top, 8px) - 8px) + 104px)" in js


def test_compact_rows_and_group_jump():
    js = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/connections.js").read_text(encoding="utf-8")
    assert ".cn-cat .tiles { grid-template-columns: 1fr;" in js and ".cn-cat .tile > small:not(.chip)" in js
    assert 'class="cn-jump"' in js and "data-jump" in js and "scrollIntoView({ behavior" in js
    assert "jb.hidden = sec.hidden" in js                       # поиск прячет чипы пустых групп


def test_harness_block_and_ways_chooser():
    js = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/connections.js").read_text(encoding="utf-8")
    assert "harness: true" in js and 'class="cn-harness"' in js and "details.cn-harness" in js     # свёрнут, поиск раскрывает
    assert "wayOf" in js and "data-ways=" in js and "export function ways(" in js                  # один сервис — одна строка
    assert "Через пульт — рекомендуем" in js and js.index('data-way="p"') < js.index('data-way="c"')
    html = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
    assert "CONN.ways(mcpData" in html


def test_space_data_tiles_calendar_and_drive_note(tmp_path):
    got = node(tmp_path, "globalThis.meta = { role: 'member', space: true };\n"
                         "const t = C.goTiles('data', { focus: false });\n"
                         "console.log(JSON.stringify({ cal: t.includes('Календарь'), drive: t.includes('подключает владелец'),"
                         " off: t.includes('aria-disabled') }));")
    assert got == {"cal": True, "drive": True, "off": True}              # Диск — честная пометка, а не кнопка-пустышка


@pytest.mark.parametrize("role,space,mail,mac", [("owner", False, True, True), ("member", False, True, False),
                                                 ("admin", False, True, False), ("member", True, False, False),
                                                 ("owner", True, False, False)])
def test_apple_group_by_role(tmp_path, role, space, mail, mac):
    """«Apple» в «Данных»: Календарь iCloud — у всех, кроме наблюдателя и фокуса; почта iCloud — у владельца, участника и админа (свои каналы), мост (Напоминания, Заметки,
    Календарь Мака) — только у владельца, у остальных — неактивная плитка с причиной."""
    body = (f"globalThis.meta = {{ role: '{role}', space: {str(space).lower()} }};\n"
            "const h = C.appleGroup({ focus: false });\n"
            "console.log(JSON.stringify({ cal: h.includes('data-go=\"icloud\"'), mail: h.includes('data-go=\"mailicloud\"'),"
            " mac: h.includes('data-go=\"bridge\"'), off: (h.match(/aria-disabled/g) || []).length }));")
    got = node(tmp_path, body)
    assert got["cal"] is True and got["mail"] is mail and got["mac"] is mac
    assert got["off"] == (0 if mail else 1) + (0 if mac else 3)


def test_apple_group_hidden_for_viewer_and_focus(tmp_path):
    for meta, d in (("{ role: 'viewer', space: false }", "{ focus: false }"), ("{ role: 'owner', space: false }", "{ focus: true }")):
        got = node(tmp_path, f"globalThis.meta = {meta}; console.log(JSON.stringify(C.appleGroup({d})));")
        assert got == ""


def test_icloud_card_text():
    root = Path(__file__).resolve().parent.parent / "src/gas_pult/web/js"
    ck = (root / "calkeys.js").read_text(encoding="utf-8")
    assert "https://account.apple.com" in ck and "«Пароли приложений»" in ck and "/api/calendars/icloud/check" in ck
    assert '"/api/mcp/add", { preset: "icloud"' in ck and 'kind === "icloud"' in ck
    assert 'p.id === "icloud"' in (root / "connections.js").read_text(encoding="utf-8")       # прежняя плитка скрыта

def test_other_service_for_space_person_opens_space_list_not_claude_catalog():
    root = Path(__file__).resolve().parent.parent / "src/gas_pult/web"
    html = (root / "index.html").read_text(encoding="utf-8")
    assert 'if (more) return meta?.space && meta?.role !== "owner" ? part("spacemcp")' in html
    more = (root / "js" / "connviews.js").read_text(encoding="utf-8")      # moreView вынесена из ядра
    assert "mcpData.connectors_url ? `<p" in more and "mcpData.presets.length ? '<div class=\"section\">Для продвинутых" in more
    conn = (root / "js/connections.js").read_text(encoding="utf-8")
    assert 'part("spacemcp").then((m) => m.open("", "gcal"))' in conn         # «Календарь» участника → форма gcal


def test_icloud_card_uses_space_addresses_for_space_person():
    ck = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/calkeys.js").read_text(encoding="utf-8")
    assert '"/api/space/mcp/add" : "/api/mcp/add"' in ck and '"/api/space/mcp/remove" : "/api/mcp/remove"' in ck
    assert "{ space: !!meta?.space }" in (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/connections.js"
                                          ).read_text(encoding="utf-8")


def test_no_jargon_in_connection_titles_t681():
    web = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js"
    conns, mess, health = [(web / n).read_text(encoding="utf-8")
                           for n in ("connections.js", "messengers.js", "connhealth.js")]
    assert '["harness", "Только в Claude", []]' in conns and "Подключения harness" not in conns
    assert '"Для работы с кодом"' in conns
    assert 'github: "GitHub"' in health
    assert "Входящие видны в «Сегодня»" not in mess and "во «Входящих»" in mess
    root = web.parents[3]                                   # старая фраза — нигде: ни в справке, ни в собранной карте, ни в docs
    for rel in ("src/gas_pult/help/screens.toml", "src/gas_pult/web/help-map.json", "docs/MESSENGERS.md"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "видны в «Сегодня»" not in text and "во «Входящих»" in text, rel
