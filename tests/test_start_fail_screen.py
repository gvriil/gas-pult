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


def test_e2e_expired_link_keeps_own_screen():
    """410 по ссылке пространства: остаётся «Срок ссылки вышел», а не «Не удалось загрузить» поверх."""
    import json

    pw = pytest.importorskip("playwright.sync_api")

    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _j(self, code, d):
            b = json.dumps(d, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            p = self.path.split("?")[0]
            if p == "/api/meta":
                return self._j(410, {"error": "Срок ссылки закончился.", "why": "expired"})
            if p.startswith("/api/"):
                return self._j(200, {})
            return super().do_GET()

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            return self._j(200, {})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception:
                pytest.skip("нет браузера")
            pg = br.new_page(viewport={"width": 390, "height": 800})
            pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html?slink")
            pg.wait_for_selector("#focusEnd", timeout=15000)
            pg.wait_for_timeout(1500)
            assert pg.locator("#startFail").count() == 0
            assert "Срок ссылки" in pg.inner_text("#focusEnd")
            br.close()
    finally:
        srv.shutdown()
