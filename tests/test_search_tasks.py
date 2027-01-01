"""T718: общий поиск ⌘K находит задачи; в шторке «Задачи» у поиска есть очистка и фокус (с мышью)."""
import functools
import http.server
import pathlib
import threading

import pytest

WEB = pathlib.Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_static():
    t = (WEB / "js" / "tasks.js").read_text(encoding="utf-8")
    assert 'id="tskFx"' in t and "fi.focus(" in t and "tasksFind" in t
    p = (WEB / "js" / "palette.js").read_text(encoding="utf-8")
    assert '"Задачи"' in p and "tasksFind()" in p


def test_e2e_palette_and_find():
    pw = pytest.importorskip("playwright.sync_api")
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WEB))
    h.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception:
                pytest.skip("нет браузера")
            pg = br.new_page(viewport={"width": 1366, "height": 800})
            pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html?demo&dev")
            pg.wait_for_function("typeof tasksLoad === 'function' || !!window.part", timeout=20000)
            pg.evaluate("part('tasks').then(() => tasksLoad()).then(() => 0);0")
            pg.wait_for_function("typeof tasksFind === 'function' && tasksFind().length > 0", timeout=15000)
            title = pg.evaluate("tasksFind()[0].title")
            pg.evaluate("part('palette').then((m) => m.open());0")
            pg.fill(".pal input", title[:12])
            pg.wait_for_selector(".pal li.grp:text('Задачи')", timeout=5000)
            assert title in pg.inner_text(".pal ul")
            br.close()
    finally:
        srv.shutdown()
