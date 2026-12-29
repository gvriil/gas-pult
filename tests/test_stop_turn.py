"""«Остановить» у поля ввода: видна, пока ход идёт, а не через минуту; в покое и «Готово» — скрыта (задача 19.12)."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_stop_button_is_in_the_composer_and_shares_the_stop_action():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "data-stopturn" in html and "function paintStopTurn()" in html
    assert html.count('key: "Escape"') >= 1 and "return stopTurn(w);" in html
    assert "stopTurn\"" not in html                                          # в строку кнопок поля ввода не добавляли


def freeze_polls(pg):
    """Причина мигания (29.12): демо-панель опрашивает /api/activity каждые 1,5 с; ответ, ушедший до подмены состояния,
    приходит после неё и возвращает «working» — кнопка видна при «done». Человек видит состояние сервера, это
    гонка теста: прячем вкладку для опроса (он пропускает такты) и ждём, пока дойдёт уже идущий."""
    pg.evaluate("Object.defineProperty(document, 'hidden', { configurable: true, get: () => true })")
    pg.wait_for_function("!SIM.busy")


def test_e2e_stop_button_follows_the_turn():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            for w, h in ((390, 844), (1440, 900)):
                for simple in (False, True):
                    pg = b.new_page(viewport={"width": w, "height": h})
                    errs = []
                    pg.on("pageerror", lambda e, errs=errs: errs.append(str(e)))
                    pg.goto(base + ("?demo" if simple else "?demo&dev"))
                    pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
                    pg.wait_for_timeout(500)
                    if simple:
                        pg.wait_for_function("SIM.on && SIM.list.length > 0")
                        pg.evaluate("(w) => sPick(w)", pg.evaluate("SIM.list[0].id"))
                        pg.wait_for_function("SIM.w")
                        btn = "#sAct [data-stopturn]"
                        show = "(ph) => { SIM.act = { phase: ph, since: Date.now() / 1000 }; sAct(); }"
                    else:
                        pg.evaluate("(w) => openSession(w)", pg.evaluate("sessions[0].id"))
                        pg.wait_for_function("current && view === 'session'")
                        btn = "#act [data-stopturn]"
                        show = ("(ph) => { actShow = { key: ph, at: Date.now(), st: { phase: ph }, w: current }; "
                                "paintStopTurn(); }")
                    freeze_polls(pg)                       # фоновый опрос не должен подменить показанное состояние
                    for phase, shown in (("working", True), ("thinking", True), ("done", False), ("idle", False)):
                        pg.evaluate(show, phase)
                        assert pg.is_visible(btn) is shown, (w, simple, phase)
                    pg.evaluate(show, "working")
                    assert pg.inner_text(btn).strip() in ("Остановить", "Stop")       # подпись, не только значок
                    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    pg.locator(btn).scroll_into_view_if_needed()
                    box = pg.locator(btn).bounding_box()
                    row = pg.locator(btn + " >> xpath=..").bounding_box()
                    assert row["height"] <= 31, (w, simple, row)                      # высота строки статуса прежняя
                    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                    for dy in (-20, 12):                                              # зона нажатия — не меньше 44 px
                        assert pg.evaluate("([x, y]) => !!document.elementFromPoint(x, y)?.closest('[data-stopturn]')",
                                           [cx, cy + dy]), (w, simple, dy)
                    pg.click(btn)
                    pg.wait_for_selector(".sheet.ask")                                     # подтверждение остаётся
                    want = "Остановить ответ" if simple else "Остановить текущий ход"
                    assert want in pg.inner_text("#askT"), (w, simple)
                    assert pg.inner_text(".ask [data-yes]") == "Остановить"
                    pg.click(".ask [data-no]")
                    assert not errs, (w, simple, errs)
                    pg.close()
            b.close()
    finally:
        srv.shutdown()
