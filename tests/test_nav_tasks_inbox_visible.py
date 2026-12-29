"""T682 (UX-обзор 1.88.5): «Задачи» и «Входящие» — на виду в левой колонке даже при свёрнутой группе «Разделы»;
шторка «Задачи» на компьютере начинается под шапкой и не перекрывает её кнопки. Остальные пункты группы на месте."""
import os
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def test_static_tasks_outside_group_and_rest_kept():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    pin = page.index('id="navTasks"')
    assert pin < page.index('id="navGrp"')                                   # «Задачи» — выше группы
    for rest in ("navToday", "navBoard", "navMeet", "navSys"):                # из группы ничего не убрано
        assert page.index('id="navGrp"') < page.index(f'id="{rest}"'), rest
    assert "body.nav-rows-off .nav .nav-row { display: none !important; }" in page
    assert "navInbox" in (WEB / "js" / "inbox.js").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("chromium") and not os.environ.get("GAS_PULT_CHROME")
                    and not Path.home().joinpath(".cache/ms-playwright").exists(), reason="нет браузера")
def test_e2e_rows_visible_when_group_folded_and_drawer_below_header():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 1440, "height": 900})
            pg.goto(base + "?demo&dev&space=1")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("part('inbox').then((m) => m.init())")
            pg.evaluate("document.body.classList.add('nav-rows-off')")           # группа «Разделы» свёрнута
            pg.wait_for_timeout(300)
            assert pg.is_visible("#navTasks") and pg.is_visible("#navInbox")
            assert not pg.is_visible("#navToday")
            lst = pg.locator("#navList").bounding_box()
            assert lst and lst["height"] > 150, lst
            pg.click("#navTasks")
            pg.wait_for_selector(".sheet[data-tasks]")
            top = pg.evaluate("document.getElementById('top').getBoundingClientRect().bottom")
            box = pg.locator(".sheet[data-tasks]").bounding_box()
            assert box["y"] >= top - 1, (box, top)
            pg.close()
            low = b.new_page(viewport={"width": 1440, "height": 640})              # низкий экран
            low.goto(base + "?demo&dev&space=1")
            low.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            low.evaluate("part('inbox').then((m) => m.init())")
            low.wait_for_timeout(400)
            lb = low.locator("#navList").bounding_box()
            assert lb and lb["height"] > 70 and lb["y"] + lb["height"] <= 640, lb
            low.close()
            ph = b.new_context(viewport={"width": 390, "height": 664}, has_touch=True, is_mobile=True).new_page()
            ph.goto(base + "?demo&dev&space=1")
            ph.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            ph.evaluate("part('inbox').then((m) => m.init()); navOpen(true)")
            ph.wait_for_timeout(500)
            for i in ("navTasks", "navInbox"):                                     # палец: строки не ниже 44 px
                bx = ph.locator("#" + i).bounding_box()
                assert bx and bx["height"] >= 43.5, (i, bx)
            b.close()
    finally:
        srv.shutdown()
