"""Владелец 17.11: «после того как выбрал модель — обязательно дать выбрать усилия». Один лист (19.12): модель и усилие
выбираются за один заход, применяется одной кнопкой «Выбрать». Демо панели в Chromium."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def test_e2e_effort_step_after_model():
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 390, "height": 844})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@1&noscroll")
            pg.wait_for_selector("#content .msg")
            pg.evaluate("window.__api = api; window.__calls = [];"
                        " window.api = async (path, body) => path === '/api/model'"
                        " ? (__calls.push(body), { id: body.w }) : __api(path, body); cur().effort = 'high';"
                        " cur().profile = 'claude'; 0")
            # 19.11: модель и усилие — одно окно (js/picker.js): слева модели, справа усилия выбранной модели
            pg.evaluate("ACTIONS.models()")
            pg.wait_for_selector(".mpick #spBody [data-p='claude'][data-m='sonnet']", timeout=5000)
            pg.locator("#spBody [data-p='claude'][data-m='haiku']").click()
            assert pg.locator("#spBody [data-e='low']").count() == 1          # 20.11: у Haiku усилия есть
            pg.locator("#spBody [data-p='claude'][data-m='sonnet']").click()
            pg.locator("#spBody [data-e='max']").click()
            assert pg.evaluate("__calls.length") == 0                 # по касанию не применяется — только «Выбрать»
            assert "Выбрать: Claude · Sonnet · максимум" in pg.inner_text("#spOk")
            pg.locator("#spOk").click()
            pg.wait_for_function("__calls.length === 1", timeout=5000)
            assert pg.evaluate("__calls[0]") == {"w": "@1", "name": "sonnet", "effort": "max"}
            assert pg.locator(".mpick").count() == 0 and pg.evaluate("tab") == "chat"   # «Экран» не открывается
            assert not errs, errs
            br.close()
    finally:
        srv.shutdown()
