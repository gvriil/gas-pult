"""«Подключения»: плитка показывает настоящее состояние сервиса, даже если сервер назван иначе (T622, 01.01.2027).

Было: Диск (``google-drive``) и веб-поиск (``searxng``) работают, а плитки пишут «не подключено» и зовут подключить ещё
раз: состояние искали только по коду шаблона. Каталог здесь настоящий, из Python: в демо названия и коды другие."""
import functools
import http.server
import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from gas_pult import mcp, space_mcp

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
NODE = shutil.which("node")
CATALOG = {"presets": mcp.PRESETS, "connectors": mcp.CONNECTORS, "connectors_url": mcp.CONNECTORS_URL,
           "cats": mcp.CATS, "cards": mcp.CARDS, "personal": False}


def srv(name, ok=True, state=""):
    return {"name": name, "ok": ok, "state": state or ("Connected" if ok else "Failed to connect"), "removable": False}


def test_names_start_with_id_and_never_collide():
    ids = {p["id"] for p in mcp.PRESETS}
    assert set(mcp.SAME) <= ids                                            # опечатка в таблице — плитка снова соврёт
    seen = {}
    for p in mcp.PRESETS:
        assert p["names"][0] == p["id"]
        for n in p["names"]:
            assert seen.setdefault(n, p["id"]) == p["id"], n               # одно имя — у одного сервиса
    assert "google-drive" in next(p["names"] for p in mcp.PRESETS if p["id"] == "drive")
    assert all(p["names"][0] == p["id"] for p in space_mcp.presets())      # в пространстве — та же таблица


@pytest.mark.skipif(not NODE, reason="нужен node")
def test_server_of_prefers_the_working_one(tmp_path):
    (tmp_path / "c.mjs").write_text((WEB / "js/connections.js").read_text(encoding="utf-8"), encoding="utf-8")
    drive = {"id": "drive", "names": ["drive", "google-drive"]}
    two = [srv("drive", ok=False), srv("google-drive")]
    cases = [(drive, two), (drive, two[:1]), (drive, []), (drive, None), ({"id": "drive"}, two), ({"id": "mail"}, two)]
    code = (f"const C = await import('{tmp_path / 'c.mjs'}');\n"
            f"console.log(JSON.stringify({json.dumps(cases)}.map(([p, s]) => C.serverOf(p, s)?.name ?? null)));")
    r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == ["google-drive", "drive", None, None, "drive", None]


@pytest.fixture(scope="module")
def page():
    sync_api = pytest.importorskip("playwright.sync_api")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(WEB)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 390, "height": 844})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{web.server_address[1]}/index.html?demo&dev&simple=0&role=owner")
            pg.wait_for_timeout(1200)
            pg.evaluate('show("home"); setHome("integrations")')
            pg.wait_for_selector("#mcpBox .tile[data-p]", timeout=15000)
            pg.wait_for_timeout(1500)                                      # демо догружается — потом свой каталог
            yield pg
            assert errs == []
            br.close()
    finally:
        web.shutdown()


def paint(pg, *servers):
    pg.evaluate("(d) => { mcpData = d; renderMcp(); }", {**CATALOG, "servers": list(servers)})


def tile(pg, pid):
    """Состояние плитки шаблона: on — подключено, err — ошибка, off — не подключено."""
    i = next(i for i, p in enumerate(mcp.PRESETS) if p["id"] == pid)
    cls = pg.eval_on_selector(f'#mcpBox .tile[data-p="{i}"]', "e => e.className").split()
    return "on" if "on" in cls else "err" if "cn-err" in cls else "off"


def test_e2e_tile_knows_the_server_by_its_other_name(page):
    paint(page, srv("google-drive"), srv("searxng"), srv("notion-api", ok=False), srv("mail"))
    got = {k: tile(page, k) for k in ("drive", "websearch", "notion-key", "mail", "gcal", "gdrive")}
    assert got == {"drive": "on", "websearch": "on", "notion-key": "err", "mail": "on", "gcal": "off", "gdrive": "off"}


def test_e2e_any_working_way_means_connected(page):
    claude = next(c for c in mcp.CONNECTORS if c["id"] == "gdrive")
    paint(page, srv("google-drive", ok=False), srv("claude.ai " + claude["match"]))
    assert tile(page, "drive") == "on"                                     # свой сервер упал, но через Claude работает
    paint(page, srv("google-drive", ok=False))
    assert tile(page, "drive") == "err"


def open_form(pg, pid, *servers):
    paint(pg, *servers)
    pg.evaluate("async (id) => { await mcpForm(mcpData.presets.find((p) => p.id === id)); }", pid)
    pg.wait_for_selector("#mcpAdd", timeout=10000, state="attached")


def seen(pg):
    """Что видно на экране сервиса: текст состояния и главная кнопка (одна)."""
    have, main = pg.locator("#mcpHave"), pg.locator("#mcpForm .btn:not(.ghost):visible")
    assert main.count() <= 1                                               # две одинаковые кнопки — какую нажимать?
    return have.inner_text() if have.count() else "", main.inner_text().strip() if main.count() else ""


def test_e2e_form_says_already_connected(page):
    open_form(page, "drive", srv("google-drive"))
    text, main = seen(page)
    assert "Уже подключено и работает: «google-drive»" in text and main == ""
    assert not page.locator("#mcpAdd").is_visible()                        # форма — по желанию, свёрнута
    page.locator("#mcpForm summary").click()
    assert page.locator("#mcpAdd").is_visible()
    open_form(page, "notion", srv("notion", ok=False, state="Needs authentication"))
    text, main = seen(page)
    assert "нужен вход" in text and main == "Войти в Notion"               # вход — тут же, без второго подключения
    assert page.locator("#mcpForm [data-login]").get_attribute("data-login") == "notion"
    open_form(page, "drive")
    assert seen(page) == ("", "Подключить")                                # не подключён — форма как раньше


def test_e2e_form_checks_again_and_keeps_back(page):
    open_form(page, "notion-key", srv("notion-api", ok=False))
    text, main = seen(page)
    assert "«notion-api», но сейчас не отвечает" in text and main == "Проверить ещё раз"
    page.evaluate("""(d) => { window.__api = api;
                              api = async (u) => u.startsWith("/api/mcp?fresh") ? d : window.__api(u);
                              window.__back = () => "модуль"; formBack = window.__back; }""",
                  {**CATALOG, "servers": [srv("notion-api")]})
    try:
        page.locator("#mcpRecheck").click()
        page.wait_for_selector("#mcpHave.ok", timeout=5000)
        assert "Уже подключено и работает: «notion-api»" in seen(page)[0]
        assert page.evaluate("formBack === window.__back")                 # пришёл из модуля — «Назад» ведёт туда же
    finally:
        page.evaluate("() => { api = window.__api; formBack = null; }")


def test_e2e_module_counts_the_server_too(page):
    c = next(c for c in mcp.CONNECTORS if c["id"] == "gmail")
    gmail = {"kind": "connector", "id": "gmail", "match": c["match"], "title": c["title"]}
    ask = "(x) => integrOn(x)"
    paint(page, srv("mail"))
    assert page.evaluate(ask, gmail) is True                               # почта работает через сервер пульта
    paint(page, srv("mail", ok=False))
    assert page.evaluate(ask, gmail) is False
    paint(page, srv("google-drive"))
    assert page.evaluate(ask, {"kind": "preset", "id": "drive"}) is True
    assert page.evaluate(ask, {"kind": "manual", "id": "x"}) is None
