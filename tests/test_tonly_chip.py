"""Чип «Только текст · инструменты выключены» и кнопка «Вернуть обычный» (GAS-122 PR3d): пока чат в режиме
«Только текст», это видно у поля ввода; в обычном режиме и у наблюдателя чипа нет; кнопка возвращает обычный режим тем
же вызовом, что меню. Демо-панель в браузере (Playwright) и разбор страницы."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"


def test_page_has_chip_text_button_and_paint_rule():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="tonly"' in html and 'id="tonlyBack">Вернуть обычный<' in html
    assert "Только текст · инструменты выключены" in html and 's.mode !== "text_only"' in html
    again = (WEB / "js" / "again.js").read_text(encoding="utf-8")
    assert "export async function backToNormal" in again and 'mode: "normal"' in again


def run(width):
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": width, "height": 800})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("openSession(sessions[0].id)")
            pg.wait_for_function("current && view === 'session'")
            out = {"normal": pg.is_visible("#tonly")}
            pg.evaluate("paintTools({ ...cur(), mode: 'text_only' })")
            out["text_only"] = pg.is_visible("#tonly")
            out["text"] = pg.inner_text("#tonlyText").strip()
            out["button"] = pg.inner_text("#tonlyBack").strip()
            pg.evaluate("window.__calls = []; const old = api;"
                        " api = (p, b) => { __calls.push([p, b]); return old(p, b); }; 0")
            pg.click("#tonlyBack")
            pg.wait_for_function("__calls.some((c) => c[0] === '/api/chat/mode')")
            out["call"] = pg.evaluate("__calls.find((c) => c[0] === '/api/chat/mode')")
            pg.evaluate("paintTools({ ...cur(), mode: 'normal' })")
            out["back"] = pg.is_visible("#tonly")
            pg.evaluate("meta.role = 'viewer'; paintTools({ ...cur(), mode: 'text_only' })")
            out["viewer"] = pg.is_visible("#tonly")
            out["errs"] = errs
            b.close()
            return out
    finally:
        srv.shutdown()


@pytest.mark.parametrize("width", [390, 1366])
def test_chip_shows_only_in_text_only_mode_and_button_returns_normal(width):
    pytest.importorskip("playwright.sync_api")
    o = run(width)
    assert o["normal"] is False and o["text_only"] is True
    assert o["text"] == "Только текст · инструменты выключены" and o["button"] == "Вернуть обычный"
    assert o["call"][0] == "/api/chat/mode" and o["call"][1]["mode"] == "normal"
    assert o["back"] is False and o["viewer"] is False and o["errs"] == []
