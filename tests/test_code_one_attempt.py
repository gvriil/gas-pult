"""Один ввод кода — одна попытка (штаб 21.12): шесть цифр уходят сами, «Подтвердить» тот же код второй раз не шлёт."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "src" / "gas_pult" / "web"


def test_source_has_one_attempt_guard():
    js = (WEB / "js" / "focusauth.js").read_text(encoding="utf-8")
    assert "let tried" in js and "c === tried" in js
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "emTried" in html and "tfTried" in html


def test_same_code_is_sent_once():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 390, "height": 800})
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("""async () => {
              await part("demo");                              // ответы демо — отдельная часть: подключаем до подмены
              document.getElementById("input").focus = () => {};      // чат под окном не забирает курсор у почты
              window.__verify = 0; const old = window.demoApi;
              window.demoApi = (path, body) => {
                if (path.endsWith("/verify")) { window.__verify++; return Promise.reject(new Error("Неверный код")); }
                return old(path, body);
              };
              const bk = document.createElement("div"); bk.id = "bk";
              bk.style.cssText = "position:fixed;inset:0;background:#fff;z-index:99;padding:20px";
              document.body.append(bk);
              part("focusauth").then((m) => m.back(document.getElementById("bk")));
            }""")
            pg.wait_for_selector('#bk button[data-fa="email"]')
            pg.click('#bk button[data-fa="email"]')
            pg.fill("#faMail", "ann@example.test")
            pg.click("[data-fa-send]")
            pg.wait_for_selector("#faCode")
            pg.fill("#faCode", "123456")                       # шесть цифр — oninput сам нажимает «Подтвердить»
            pg.dispatch_event("#faCode", "input")
            pg.wait_for_function("window.__verify >= 1")
            pg.wait_for_selector("[data-fa-ok]:not([disabled])")
            pg.click("[data-fa-ok]")                           # тот же код вторым нажатием
            pg.wait_for_timeout(400)
            assert pg.evaluate("window.__verify") == 1                           # ушёл один раз
            assert "уже проверили" in pg.inner_text("#bk")
            b.close()
    finally:
        srv.shutdown()
