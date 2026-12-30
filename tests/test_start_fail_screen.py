"""T711: сбой /api/meta на старте — экран с «Повторить», а не вечные скелетоны."""
import functools
import http.server
import pathlib
import threading

import pytest

WEB = pathlib.Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_static():
    s = (WEB / "index.html").read_text(encoding="utf-8")
    assert "function startFail(" in s and "Повторить" in s
    assert "нет связи: ${esc(e.message)}" not in s


def test_e2e_retry():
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
            pg = br.new_page(viewport={"width": 390, "height": 800})
            pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html?demo&dev")
            pg.wait_for_function("typeof startFail === 'function' && !!meta", timeout=20000)
            pg.evaluate("window.start = () => { window.__again = 1; }; 0")
            pg.evaluate("startFail(Object.assign(new Error('x'), {net: true}));0")
            pg.wait_for_selector("#startRetry", timeout=5000)
            assert "Нет связи" in pg.inner_text("#startFail")
            pg.click("#startRetry")
            assert pg.evaluate("window.__again") == 1
            assert "Не удалось загрузить" in pg.inner_text("#startFail")
            br.close()
    finally:
        srv.shutdown()
