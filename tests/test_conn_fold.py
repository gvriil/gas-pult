"""«Подключения» без повторов (T622): одна плитка на сервис, способ — внутри; «Назад» на каждом шаге.

Каталог здесь настоящий, из Python, и роли все (0015): в демо названия и коды другие — повторов там не видно."""
import functools
import http.server
import re
import threading
from pathlib import Path

import pytest

from gas_pult import calkeys, executors, mcp, messengers, space_mcp

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "gas_pult" / "web"
FOLD = (WEB / "js" / "connfold.js").read_text(encoding="utf-8")
CODES = set(re.findall(r'"((?:p|c|msg|cal|go|card|ex|apple):[\w:-]+)"', FOLD))
NAMES = {"whatsapp": "WhatsApp", "max": "MAX", "vk": "VK", "mail": "Почта", "google": "Google", "apple": "Apple",
         "claude": "Claude", "notion": "Notion"}
PERSON = set(NAMES) - {"whatsapp", "claude"}           # не владелец: WhatsApp — одним способом, Claude ведёт владелец
ROLES = ["owner", "member", "space"]


def test_codes_exist_in_the_catalog():
    """Опечатка в коде или переименованный шаблон — и повтор вернётся молча."""
    js = (WEB / "js" / "connections.js").read_text(encoding="utf-8")
    known = {f"p:{p['id']}" for p in [*mcp.PRESETS, *space_mcp.presets()]} | {f"c:{c['id']}" for c in mcp.CONNECTORS}
    known |= {f"card:{c['id']}" for c in mcp.CARDS} | {"card:mail"}        # card:mail — только в демо
    known |= {f"msg:{c['id']}" for c in messengers.CATALOG} | {f"cal:{k}" for k in calkeys.KINDS}
    known |= {f"ex:executor:{x}" for x in executors.EXECUTORS} | {f"ex:provider:{x}" for x in executors.SUBSCRIPTIONS}
    known |= {f"go:{x}" for x in re.findall(r'entry\("(\w+)"', js)}
    known |= {f"apple:{x}" for x in re.findall(r'^\s+mac\(.*"(\w+)"\)', js, re.M)}
    assert CODES and not CODES - known


def test_families_and_map_doc():
    assert re.findall(r'\{ id: "(\w+)", title: "([^"]+)"', FOLD) == list(NAMES.items())
    doc = (ROOT / "docs" / "CONNECTIONS-MAP.md").read_text(encoding="utf-8")
    assert not [n for n in NAMES.values() if f"**{n}**" not in doc]
    assert not [c for c in sorted(CODES) if f"`{c}`" not in doc]           # карта не отстаёт от кода


def srv(name, ok=True, state=""):
    return {"name": name, "ok": ok, "state": state or ("Connected" if ok else "Failed to connect"), "removable": False}


def catalog(role, servers):
    own = role == "owner"
    return {"presets": mcp.PRESETS if own else space_mcp.presets(), "connectors": mcp.CONNECTORS, "cats": mcp.CATS,
            "connectors_url": mcp.CONNECTORS_URL, "cards": mcp.CARDS if own else [], "personal": False,
            "servers": list(servers)}


STUB = """() => { const was = api; window.__ans = {}; window.__sent = [];
  api = async (u, b, ...rest) => { const key = String(u).split("?")[0]; if (b !== undefined) __sent.push([key, b]);
    return key in __ans ? structuredClone(__ans[key]) : was(u, b, ...rest); }; }"""
OPEN = """([d, ans, role]) => { document.querySelectorAll(".sheet-bg").forEach((x) => x.remove()); sheetFrom = null;
  if (role === "space") meta.space = { slug: "demo", channels: true, title: "Демо" };
  window.__ans = ans; window.__sent = []; mcpData = d; document.getElementById("mcpBox")?.setAttribute("data-was", "1");
  show("home"); setHome("integrations"); }"""
CALM = """() => new Promise((done) => { const box = document.getElementById("integrationsView");
  const o = new MutationObserver(() => { clearTimeout(t); t = setTimeout(end, 250); });
  let t = setTimeout(end, 250); o.observe(box, { childList: true, subtree: true }); setTimeout(end, 5000);
  function end() { o.disconnect(); done(); } })"""
TILES = """() => [...document.querySelectorAll("#mcpBox .tile:not(.skel)")].map((t) => ({
  fam: t.dataset.fam || "", cn: t.dataset.cn || "", hid: t.classList.contains("cn-folded"),
  only: !!t.closest("details"), cat: t.closest(".cn-cat")?.dataset.cat || "", seen: t.getClientRects().length > 0,
  name: (t.querySelector(".tl-title, .tl-head > span:not(.mono)") || t.querySelector("span:not(.mono)") || t)
    .textContent.trim() }))"""
STATE = """(fam) => { const e = document.querySelector(`#mcpBox .cn-fam[data-fam="${fam}"]`);
  return e && [e.querySelector(".cn-st")?.textContent.trim() || "", e.querySelector("small").textContent.trim()]; }"""
REDRAW = """async () => { await part("messengers").then((m) => m.section(document.getElementById("msgKeys")));
  if (meta.role === "owner") paintCalKeys();
  renderMcp(true); renderMcp(); }"""
PASS = """async () => { const m = await part("connfold"), box = document.getElementById("mcpBox");
  const o = new MutationObserver(() => {});
  o.observe(box, { childList: true, subtree: true, attributes: true, characterData: true });
  m.wire(box, box.__fold); const n = o.takeRecords().length; o.disconnect(); return n; }"""
MARK = '() => document.querySelectorAll(".sheet-bg").forEach((x) => { x.dataset.old = "1"; })'
FRESH = """(title) => { const all = document.querySelectorAll(".sheet-bg"), s = all[0];
  return all.length === 1 && !s.dataset.old && !!s.querySelector("button[data-i]")
    && s.querySelector("h3").textContent === title; }"""
OPENED = '() => view === "mcpForm" || !!document.querySelector(".sheet-bg:not([data-old])")'
WAYS = ".sheet-bg button[data-i]:not(.info)"
BACK = ".sheet-bg .sback:visible, .sheet-bg [data-mbback]:visible"


@pytest.fixture(scope="module")
def pages():
    """Страница по роли: owner, member, space — человек пространства, demo — без своего каталога."""
    sync_api = pytest.importorskip("playwright.sync_api")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(WEB)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    made, errs = {}, []
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()

            def get(role):
                if role not in made:
                    pg = made[role] = br.new_page(viewport={"width": 390, "height": 844})
                    pg.on("pageerror", lambda e: errs.append(f"{role}: {e}"))
                    who = "member" if role in ("member", "space") else "owner"
                    pg.goto(f"http://127.0.0.1:{web.server_address[1]}/index.html?demo&dev&simple=0&role={who}")
                    pg.wait_for_timeout(1200)
                    pg.evaluate('show("home"); setHome("integrations")')
                    pg.wait_for_selector("#mcpBox .tile[data-p]", timeout=15000)
                    pg.wait_for_timeout(1500)                              # демо догружается — потом свой каталог
                    if role != "demo":
                        pg.evaluate(STUB)
                return made[role]

            yield get
            assert errs == []
            br.close()
    finally:
        web.shutdown()


def paint(pages, role, *servers, ans=None):
    """Открыть «Подключения» заново: настоящий каталог роли, серверы ``servers``, ответы сервера ``ans``."""
    pg, d = pages(role), catalog(role, servers)
    base = {"/api/mcp": d, "/api/mailbox": {"boxes": [], "presets": []}, "/api/email": {},
            "/api/feedback": {"ok": True}}
    pg.evaluate(OPEN, [d, {**base, **(ans or {})}, role])
    parts = ["#mcpBox:not([data-was]) .tile[data-p]", "#msgKeys .tile"] + ["#calKeys .tile"] * (role == "owner")
    for sel in parts:
        pg.wait_for_selector(sel, timeout=15000, state="attached")
    pg.evaluate(CALM)
    return pg


def shown(pg):
    return [t["name"] for t in pg.evaluate(TILES) if t["seen"]]


def says(pg, fam, want):
    """Чип и подпись общей плитки. Часть состояний приходит после отрисовки — ждём."""
    for _ in range(50):
        got = pg.evaluate(STATE, fam)
        if got == want:
            break
        pg.wait_for_timeout(100)
    assert got == want, fam


def open_family(pg, fam):
    pg.locator(f'#mcpBox .cn-fam[data-fam="{fam}"]').click()
    pg.wait_for_function(FRESH, arg=NAMES[fam])


def way(pg, name):
    return pg.locator(WAYS).filter(has_text=name)


def close(pg):
    pg.locator(".sheet-bg [data-close]").click()
    assert pg.locator(".sheet-bg").count() == 0


@pytest.mark.parametrize("role", ROLES)
def test_e2e_one_tile_per_service(pages, role):
    tiles = paint(pages, role).evaluate(TILES)
    names = [t["name"] for t in tiles if not t["hid"]]
    plain = [n.split(" (")[0] for n in names]
    assert len(plain) == len(set(plain)), sorted(plain)
    for word in ("WhatsApp", "MAX", "VK", "Notion", "Диск", "Календарь", "Почт", "iCloud"):
        assert sum(word in n for n in names) <= 1, (word, names)
    fams = {t["fam"]: t for t in tiles if t["fam"]}
    assert set(fams) == (set(NAMES) if role == "owner" else PERSON)
    assert fams["mail"]["cat"] == "link" and not [f for f, t in fams.items() if t["only"]]      # не в «Только в Claude»
    assert not [t for t in tiles if t["hid"] and t["cn"] not in CODES]     # спрятано то, что откроется из листа


@pytest.mark.parametrize("role", ROLES)
def test_e2e_redraw_brings_nothing_back(pages, role):
    pg = paint(pages, role)
    was = [t["name"] for t in pg.evaluate(TILES) if not t["hid"]]
    pg.evaluate(REDRAW)                                                    # разделы перерисовываются сами, по одному
    pg.evaluate(CALM)
    assert [t["name"] for t in pg.evaluate(TILES) if not t["hid"]] == was
    assert pg.evaluate(PASS) == 0                                          # лишний проход страницу не трогает


def test_e2e_late_state_reaches_the_tile(pages):
    def box(host, state="connected"):
        one = {"box": "b1", "who": "name@example.com", "host": host, "state": state}
        return {"/api/mailbox": {"boxes": [one], "presets": []}}

    pg = paint(pages, "space", ans=box("imap.mail.me.com"))
    says(pg, "mail", ["подключено", "Почтовый ящик"])
    says(pg, "apple", ["подключено", "Почта iCloud"])
    pg = paint(pages, "space", ans=box("imap.yandex.ru"))
    says(pg, "mail", ["подключено", "Почтовый ящик"])
    assert pg.evaluate(STATE, "apple")[0] == "не подключено"               # ящик не Apple
    pg = paint(pages, "space", ans=box("imap.mail.me.com", "error"))
    says(pg, "mail", ["ошибка", "Почтовый ящик"])
    says(pg, "apple", ["ошибка", "Почта iCloud"])
    pg = paint(pages, "owner", ans={"/api/email": {"address": "name@example.com"}})
    assert pg.evaluate(STATE, "mail")[0] == "не подключено"                # почта для входа — не почта помощника


def test_e2e_tile_says_what_to_do(pages):
    login = srv("notion", ok=False, state="Needs authentication")
    says(paint(pages, "owner", login), "notion", ["нужен вход", "Через вход Notion"])
    says(paint(pages, "owner", login, srv("notion-api")), "notion",
         ["нужен вход", "Через вход Notion · работает: По ключу интеграции"])
    says(paint(pages, "owner", srv("notion-api", ok=False)), "notion", ["ошибка", "По ключу интеграции"])
    pg = paint(pages, "owner", srv("google-drive"))
    says(pg, "google", ["подключено", "Диск"])
    says(pg, "notion", ["не подключено", "По ключу интеграции · Через вход Notion · Через Claude"])


@pytest.mark.parametrize("role", ROLES)
def test_e2e_every_way_opens_and_back_returns(pages, role):
    pg = paint(pages, role)
    for fam in sorted({t["fam"] for t in pg.evaluate(TILES)} - {""}):
        open_family(pg, fam)
        for name in [x.split("\n")[0] for x in pg.locator(WAYS).all_inner_texts()]:
            if name.startswith("Попросить"):
                continue
            pg.evaluate(MARK)
            way(pg, name).click()
            pg.wait_for_function(OPENED)
            back = pg.locator("#backBtn" if pg.evaluate("view") == "mcpForm" else BACK)
            assert back.count() == 1, (fam, name)                          # «Назад» есть, и она одна
            pg.evaluate(MARK)
            back.click()
            pg.wait_for_function(FRESH, arg=NAMES[fam])                    # и ведёт в лист этого же сервиса
        close(pg)


def test_e2e_mail_wizard_has_one_back(pages):
    pg = paint(pages, "owner")
    back = pg.locator(BACK)
    open_family(pg, "mail")
    way(pg, "Почтовый ящик").click()
    pg.locator('[data-pv="gmail"]').click()
    pg.locator("#mbMail").fill("name@gmail.com")
    pg.locator("#mbPw").fill("synthetic")
    assert back.count() == 1
    back.click()                                                           # шаг 2 → «Чья почта?»
    assert pg.locator("#mbWho").is_visible() and back.count() == 1
    pg.locator('[data-pv="gmail"]').click()
    pg.wait_for_selector("#mbPw")
    assert pg.locator("#mbMail").input_value() == "name@gmail.com" and pg.locator("#mbPw").input_value() == ""
    back.click()
    back.click()                                                           # «Чья почта?» → лист «Почта»
    pg.wait_for_function(FRESH, arg="Почта")
    close(pg)
    open_family(pg, "apple")
    way(pg, "Почта iCloud").click()                                        # поставщик уже ясен — не спрашиваем
    pg.wait_for_selector("#mbPw")
    assert pg.locator("#mbMail").get_attribute("placeholder") == "name@icloud.com"
    assert not pg.locator("#mbWho").is_visible() and back.count() == 1
    back.click()
    pg.wait_for_function(FRESH, arg="Apple")


def test_e2e_unavailable_says_why_and_can_ask(pages):
    mac = "Напоминания, заметки, календарь Mac"
    pg = paint(pages, "member")
    open_family(pg, "apple")
    info = pg.locator(".sheet-bg button.info").inner_text()
    assert mac in info and "только у владельца" in info
    way(pg, "Попросить администратора").click()
    pg.wait_for_function("() => __sent.length > 0")
    want = {"text": f"Прошу подключить: Apple — {mac}", "screen": "подключения"}
    assert pg.evaluate("__sent") == [["/api/feedback", want]]
    pg = paint(pages, "owner")
    open_family(pg, "vk")
    assert "Личный аккаунт" in pg.locator(".sheet-bg button.info").inner_text()
    assert way(pg, "Попросить").count() == 0                               # владельцу просить некого


def test_e2e_search_finds_by_any_way(pages):
    pg = paint(pages, "owner")
    was, q = shown(pg), pg.locator("#connQ")
    for word, name in (("gmail", "Почта"), ("напоминания", "Apple"), ("rclone", "Google")):
        q.fill(word)
        assert name in shown(pg) and len(shown(pg)) < 6, (word, shown(pg))
    q.fill("whatsapp")
    pg.evaluate("renderMcp(true)")                                         # пока ищут, список обновился
    pg.evaluate(CALM)
    assert shown(pg) == ["WhatsApp"]
    q.fill("нетакогосервиса")
    assert pg.locator("#connNone").is_visible() and shown(pg) == []
    pg.locator("#connReset").click()
    assert shown(pg) == was


def test_e2e_after_success_back_goes_to_the_list(pages):
    pg = paint(pages, "owner", ans={"/api/mcp/add": {"result": "Подключено"}})
    open_family(pg, "notion")
    way(pg, "По ключу интеграции").click()
    pg.locator("#f_token").fill("synthetic")
    assert pg.evaluate("formBack?.fam") == "notion"
    pg.locator("#mcpAdd").click()
    pg.locator("[data-agree]").check()
    pg.locator("[data-ok]").click()
    pg.wait_for_selector("#mcpDone")
    pg.evaluate("(d) => { __ans['/api/mcp'] = d; }", catalog("owner", [srv("notion-api")]))
    pg.locator("#mcpDone").click()
    says(pg, "notion", ["подключено", "По ключу интеграции"])
    assert pg.locator(".sheet-bg").count() == 0                            # в список, а не в лист с прежним состоянием


def test_e2e_demo_looks_the_same(pages):
    pg = pages("demo")
    tiles = pg.evaluate(TILES)
    assert set(NAMES) - {"notion"} <= {t["fam"] for t in tiles}            # в демо у Notion один способ
    names = [t["name"] for t in tiles if not t["hid"]]
    assert sum("WhatsApp" in n for n in names) == 1 and sum("MAX" in n for n in names) == 1
    open_family(pg, "whatsapp")
    pg.evaluate(MARK)
    pg.locator(WAYS).first.click()
    pg.wait_for_function(OPENED)
    assert pg.locator(BACK).count() == 1
