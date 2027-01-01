"""«Да» на экране «Компьютеры» само доходит до чата агента (владелец 01.01: «один раз подтвердил — этого достаточно»).

Сообщение не прошло или чата нет — экран говорит, что «Да» записано и что написать агенту. Демо в браузере.
"""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
PID = "a1b2c3d4e5f6"                                         # ждёт «Да» в демо: «НАЖАТЬ «Отправить»»
SPY = """(mode) => { const was = window.api; window.calls = [];
  window.api = (p, b) => {
    if (p === "/api/bridge/confirm") calls.push([p, b.id]);
    if (p === "/api/send") {
      calls.push([p, b.w, b.text]);
      if (mode === "fail") return Promise.reject(new Error("окна уже нет")); }
    return was(p, b).then((r) => {
      if (p === "/api/bridge/drafts" && mode === "nochat") r.drafts.forEach((d) => { delete d.w; });
      return r; }); }; }"""
SAY = f"Напишите агенту: «выполни черновик {PID}»"
CASES = [(390, "ok", "Подтверждено — агент выполнит и напишет в чате"),
         (1440, "ok", "Подтверждено — агент выполнит и напишет в чате"),
         (390, "fail", "Подтверждено, но в чат не дошло: окна уже нет. " + SAY),
         (390, "nochat", "Подтверждено. " + SAY)]


@pytest.fixture(scope="module")
def demo():
    pw = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b, f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&open=@1"
        b.close()
    srv.shutdown()


@pytest.mark.parametrize("width, mode, says", CASES)
def test_e2e_yes_on_computers_screen_goes_to_chat(demo, width, mode, says):
    b, url = demo
    pg = b.new_page(viewport={"width": width, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    try:
        pg.goto(url)
        pg.wait_for_function("typeof part === 'function' && typeof api === 'function'")
        pg.evaluate(SPY, mode)
        pg.evaluate("part('bridge').then(() => { bridgeSheet(); })")
        pg.locator('[data-yes="0"]').click()
        pg.wait_for_function("(t) => document.body.innerText.includes(t)", arg=says)
        calls = pg.evaluate("calls")
        assert calls[0] == ["/api/bridge/confirm", PID]
        if mode == "nochat":
            assert len(calls) == 1                           # писать некуда — агента не зовём
        else:
            ((_, w, text),) = calls[1:]                      # ровно одно сообщение и в тот же чат
            assert w == "@1" and text.startswith(f"Да — черновик {PID} (") and text.endswith("Выполни его.")
        pg.locator(".br-wait", has_text="вы уже сказали «Да»").wait_for()          # второй раз не спрашиваем
        assert pg.locator("[data-yes]").count() == 0
        assert not errs, errs
    finally:
        pg.close()
