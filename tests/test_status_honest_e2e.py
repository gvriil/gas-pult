"""Строка статуса на экране: отказ, повтор, обрыв и остановка — словами и с нужной кнопкой (16.12). Демо, 390 и 1440."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
CASES = {"retry": ("Модель временно недоступна. Повтор 4 из 10", "Сменить модель"),
         "auth": ("Требуется повторный вход", "Сменить модель"),
         "half": ("Работа прервалась посреди действия — проверьте его итог", "Продолжить"),
         "stop": ("Выполнение остановлено", "")}


@pytest.fixture
ACT_BTN = "#act button:not([data-stopturn])"                         # «Остановить» — отдельная кнопка (stop_turn)


def web():
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo"
    srv.shutdown()


def test_e2e_status_row_tells_the_truth(web):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        br = p.chromium.launch()
        for w, h in ((390, 844), (1440, 900)):
            for act, (text, button) in CASES.items():
                pg = br.new_page(viewport={"width": w, "height": h})
                errs = []
                pg.on("pageerror", lambda e, errs=errs: errs.append(str(e)))
                pg.goto(f"{web}&dev&noscroll&open=@1&act={act}")
                pg.wait_for_function("(t) => document.querySelector('#act .t')?.textContent === t", arg=text)
                assert pg.evaluate("(() => { const t = document.querySelector('#act .t'); "
                                   "return t.scrollWidth <= t.clientWidth + 1; })()"), (w, act)       # фраза целиком
                assert [b.inner_text().strip() for b in pg.locator(ACT_BTN).all()] == ([button] if button else [])
                if act == "half":                                               # «Продолжить» — обычное сообщение в чат
                    pg.click(ACT_BTN)
                    pg.wait_for_selector(".msg.me:has-text('итог последнего действия сначала проверь')")
                assert not errs, (w, act, errs)
                pg.close()
        pg = br.new_page(viewport={"width": 390, "height": 844})                  # простой режим — те же слова
        pg.goto(f"{web}&simple=1&act=auth")
        pg.wait_for_function("() => document.querySelector('#sAct .t')?.textContent === 'Требуется повторный вход'")
        br.close()
