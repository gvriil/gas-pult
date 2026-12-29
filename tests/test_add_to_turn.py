"""«Добавить» во время хода (владелец 19.12: «добавить что-то на лету»): пока агент работает, кнопка — «Добавить»,
сообщение 4 секунды ждёт с «Отменить» и «Изменить» (текст возвращается в поле, ничего не ушло), потом уходит в ход и
честно «убрать уже нельзя». Без хода — отправка сразу, как прежде. Обычный и простой режим."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
PATCH = """() => { window.__sent = []; const old = api;
  api = (path, body, ...r) => path === '/api/send'
    ? (window.__sent.push(body), Promise.resolve({ ok: true })) : old(path, body, ...r); }"""


def test_source_has_hold_and_honest_words():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    box = (WEB / "js" / "outbox.js").read_text(encoding="utf-8")
    assert "function holdSend(" in html and "const HOLD_POLL_MS = 500" in html and "убрать уже нельзя" in box
    assert "data-holdcancel" in box and "data-holdedit" in box


def run(mode, w, h):
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    simple = mode == "simple"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": w, "height": h})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo" + ("" if simple else "&dev"))
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.wait_for_timeout(500)
            if simple:
                pg.wait_for_function("SIM.on && SIM.list.length > 0")
                pg.evaluate("sPick(SIM.list[0].id)")
                pg.wait_for_function("SIM.w")
                field, send = "#sInput", "sSend()"
                running = "SIM.busy = true; SIM.act = { phase: 'working', since: Date.now() / 1000 }; sAct()"
                idle = "SIM.busy = true; SIM.act = { phase: 'done', since: Date.now() / 1000 }; sAct()"
            else:
                pg.evaluate("openSession(sessions[0].id)")
                pg.wait_for_function("current && view === 'session'")
                field, send = "#input", "sendText()"
                running = ("actShow = { key: 'w', at: Date.now(), st: { phase: 'working', text: 'Работает' }, "
                           "w: current }; paintStopTurn()")
                idle = "actShow = { key: 'd', at: Date.now(), st: { phase: 'done' }, w: current }; paintStopTurn()"
            pg.evaluate(PATCH)
            btn = "#sSend" if simple else "#send"
            # 1) без хода — сразу, кнопка «Отправить»
            pg.evaluate(idle)
            pg.fill(field, "сразу")
            assert pg.get_attribute(btn, "data-add") is None
            pg.evaluate(f"void {send}")
            pg.wait_for_function("window.__sent.length === 1")
            pg.evaluate("window.__sent = []")
            # 2) ход идёт — «Добавить», 4 с на отмену
            pg.evaluate(running)
            assert pg.get_attribute(btn, "data-add") is not None
            assert pg.get_attribute(btn, "aria-label") in ("Добавить", "Add")
            pg.fill(field, "а ещё про паллеты")
            pg.evaluate(f"void {send}")
            pg.wait_for_selector("[data-holdcancel], [data-sholdcancel]")
            state = pg.inner_text(".state:has([data-holdcancel]), .state:has([data-sholdcancel])")
            assert "когда агент закончит" in state or "finishes its answer" in state
            pg.wait_for_timeout(5500)                                                 # дольше прежних 4 с: таймера нет
            assert pg.evaluate("window.__sent.length") == 0                           # ещё не ушло
            pg.click("[data-holdcancel], [data-sholdcancel]")
            assert pg.input_value(field) == "а ещё про паллеты"                         # вернулось в поле
            pg.wait_for_timeout(1500)
            assert pg.evaluate("window.__sent.length") == 0                           # отменено — не ушло и потом
            # 2б) пока реплика ждёт, начат новый черновик: «Отменить» его не трогает (T650), «Отменить» на плашке
            #     возвращает реплику перед черновиком — ничего не теряется и не уходит
            pg.evaluate(f"void {send}")
            pg.wait_for_selector("[data-holdcancel], [data-sholdcancel]")
            pg.fill(field, "новый черновик")
            pg.click("[data-holdcancel], [data-sholdcancel]")
            assert pg.input_value(field) == "новый черновик"                            # черновик цел
            pg.wait_for_selector(".toast.undo")
            pg.click(".toast.undo button")
            assert pg.input_value(field) == "а ещё про паллеты\n\nновый черновик"        # реплика — перед черновиком
            pg.wait_for_timeout(1000)
            assert pg.evaluate("window.__sent.length") == 0
            pg.fill(field, "а ещё про паллеты")
            # 3) «Изменить» — то же, но курсор в конце; затем отправка и уход через 4 с
            pg.evaluate(f"void {send}")
            pg.wait_for_selector("[data-holdedit], [data-sholdedit]")
            pg.click("[data-holdedit], [data-sholdedit]")
            assert pg.input_value(field) == "а ещё про паллеты"
            pg.fill(field, "а ещё про паллеты и стеллажи")
            pg.evaluate(running)
            pg.evaluate(f"void {send}")
            pg.wait_for_selector("[data-holdcancel], [data-sholdcancel]")
            pg.wait_for_timeout(5000)
            assert pg.evaluate("window.__sent.length") == 0                           # ход идёт — ждёт
            pg.evaluate(idle)                                                         # ход закончился — уходит сама
            pg.wait_for_function("window.__sent.length === 1", timeout=9000)
            assert pg.evaluate("window.__sent[0].text").startswith("а ещё про паллеты и стеллажи") and not errs, errs
            b.close()
    finally:
        srv.shutdown()


@pytest.mark.parametrize("mode", ["full", "simple"])
@pytest.mark.parametrize(("w", "h"), [(390, 844), (1440, 900)])
def test_e2e_add_waits_for_the_turn_end_and_can_be_taken_back(mode, w, h):
    pytest.importorskip("playwright.sync_api")
    run(mode, w, h)


def run_cross_chat(mode, w, h):
    """Плашка «Отменить» пережила уход в другой чат: реплика из А возвращается в черновик А, а не в поле Б."""
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    simple = mode == "simple"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": w, "height": h})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo" + ("" if simple else "&dev"))
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 1")
            pg.wait_for_timeout(500)
            if simple:
                pg.wait_for_function("SIM.on && SIM.list.length > 1")
                ids = pg.evaluate("SIM.list.slice(0, 2).map((s) => s.id)")
                open_ = "sPick({})"
                pg.evaluate(open_.format(repr(ids[0])))
                pg.wait_for_function("SIM.w")
                field, send = "#sInput", "sSend()"
                running = "SIM.busy = true; SIM.act = { phase: 'working', since: Date.now() / 1000 }; sAct()"
            else:
                ids = pg.evaluate("sessions.slice(0, 2).map((s) => s.id)")
                open_ = "openSession({})"
                pg.evaluate(open_.format(repr(ids[0])))
                pg.wait_for_function("current && view === 'session'")
                field, send = "#input", "sendText()"
                running = ("actShow = { key: 'w', at: Date.now(), st: { phase: 'working', text: 'Работает' }, "
                           "w: current }; paintStopTurn()")
            pg.wait_for_timeout(1500)                                                  # первый тик черновиков прошёл
            pg.evaluate(PATCH)
            pg.evaluate(running)
            pg.fill(field, "реплика из А")
            pg.evaluate(f"void {send}")
            pg.wait_for_selector("[data-holdcancel], [data-sholdcancel]")
            pg.fill(field, "черновик А")
            pg.wait_for_timeout(1300)                                                  # черновик А записался на диск
            pg.click("[data-holdcancel], [data-sholdcancel]")
            assert pg.input_value(field) == "черновик А"                                # T650: черновик цел
            pg.wait_for_selector(".toast.undo")
            pg.evaluate(open_.format(repr(ids[1])))                                     # за 15 с ушли в чат Б
            pg.wait_for_function(f"{'SIM.w' if simple else 'current'} === {ids[1]!r}")
            pg.wait_for_timeout(1300)
            pg.click(".toast.undo button")
            pg.wait_for_timeout(500)
            assert "реплика из А" not in pg.input_value(field)                          # в поле Б чужого текста нет
            assert "черновик А" not in pg.input_value(field)
            pg.evaluate(open_.format(repr(ids[0])))                                     # вернулись в А
            pg.wait_for_function(f"{'SIM.w' if simple else 'current'} === {ids[0]!r}")
            pg.wait_for_function(f"document.querySelector({field!r}).value.includes('реплика из А')", timeout=5000)
            assert pg.input_value(field) == "реплика из А\n\nчерновик А"
            assert pg.evaluate("window.__sent.length") == 0 and not errs, errs
            b.close()
    finally:
        srv.shutdown()


@pytest.mark.parametrize("mode", ["full", "simple"])
def test_e2e_undo_plate_after_switching_chat_goes_to_own_draft(mode):
    pytest.importorskip("playwright.sync_api")
    run_cross_chat(mode, 390, 844)
