"""Пилот Н1 (аудит 06.12): вопрос агента (меню разрешений Claude Code) — по-русски всем, кроме владельца: сотруднику
в пространстве клиента и участнику в полном режиме. Незнакомый диалог — «Разрешить» / «Не разрешать», нажатие —
тот же пункт меню (/api/select, /api/key). Владельцу вид не меняется: сырое меню, как раньше."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gas_pult import humanize

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
RAW = ("Do you want", "Yes, and don't ask", "tell Claude")

BASH = [" Bash command", "   rm -rf dist && npm run build", "", " Do you want to proceed?", " ❯ 1. Yes",
        "   2. Yes, and don't ask again for rm commands in this project",
        "   3. No, and tell Claude what to do differently (esc)", "", " Esc to cancel · Tab to amend"]
ODD = [" Something new", "", " Allow the experimental thing?", " ❯ 1. Sure", "   2. Nope", "",
       " Enter to confirm · Esc to cancel"]


def test_parse_gives_russian_and_same_menu_items():
    a = humanize.parse(BASH, target=True)                    # /api/screen — полный режим
    labels = [o["label_ru"] for o in a["options"]]
    assert a["known"] and not any(r in " ".join(labels) for r in RAW)
    assert [o["send"] for o in a["options"] if not o["send"].get("show")][:2] == [{"n": "1"}, {"n": "2"}]
    u = humanize.parse(ODD, target=True)                     # незнакомый диалог — без сырого английского
    assert not u["known"] and u["title_ru"] == "Агент спрашивает разрешение"
    assert [(o["label_ru"], o["send"]) for o in u["options"][:2]] == [("Разрешить", {"n": "1"}),
                                                                      ("Не разрешать", {"key": "Escape"})]


def test_russian_menu_stays_as_is():
    """Незнакомое меню с русскими вариантами («1. Первый») — не «Разрешить / Не разрешать»: смысл не теряется
    (демо-фокус-ссылка, tests/e2e/focus_demo_live.py)."""
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert "const ruMenu = !ask?.known &&" in page and "human && ask && !ruMenu" in page


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def _ask(pg, url, setup=""):
    pg.goto(url)
    pg.wait_for_selector("#ask .ask", timeout=10000)
    if setup:
        pg.evaluate(setup)
        pg.evaluate("loadContent()")
        pg.wait_for_timeout(800)
    return pg.inner_text("#ask")


def test_e2e_human_ask_for_everyone_but_owner():
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@2&noscroll"
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            for w, theme in ((390, "light"), (1440, "dark")):
                pg = br.new_page(viewport={"width": w, "height": 844})
                errs = []
                pg.on("pageerror", lambda e, errs=errs: errs.append(str(e)))
                # участник: разрешение — карточка «Да / Нет» по-русски
                t = _ask(pg, f"{base}&role=member&theme={theme}")
                assert pg.locator("#ask .ask.tc .tc-yes").inner_text() == "Да", t
                assert not any(r in t for r in RAW), t
                # участник, незнакомый диалог — «Разрешить» / «Не разрешать»; «Разрешить» выбирает пункт 1
                t = _ask(pg, f"{base}&role=member&tool=unknown&theme={theme}")
                assert "Агент спрашивает разрешение" in t and "Не разрешать" in t, t
                assert not any(r in t for r in RAW), t
                pg.click("#ask .ask.cc button[data-tc='0']")
                pg.wait_for_function("!document.querySelector('#ask .ask')", timeout=10000)
                # пространство клиента (tenant): незнакомый диалог тоже по-русски
                t = _ask(pg, f"{base}&tool=unknown&theme={theme}",
                         "meta.space = { slug: 'demo', title: 'Демо', ready: true }; meta.role = 'member'")
                assert "Разрешить" in t and not any(r in t for r in RAW), t
                # владелец: вид прежний — сырое меню Claude Code с номерами
                for q in ("", "&tool=unknown"):
                    t = _ask(pg, f"{base}{q}&theme={theme}")
                    assert "Do you want to proceed?" in t and pg.locator("#ask button[data-n]").count() == 3, t
                assert not errs, errs
                pg.close()
            br.close()
    finally:
        srv.shutdown()
