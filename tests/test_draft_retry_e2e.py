"""«Повторить» у неудавшегося действия — одно нажатие (владелец 01.01: «один раз подтвердил — этого достаточно»).

Тот же текст — черновик возвращается и сразу подтверждается; текст стал другим — ждёт обычного «Да». Демо в браузере.
"""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
KEY = "mail:9a8b7c6d5e4f"                                    # «Не удалось» в демо (?demo&drafts)
SPY = """([changed, act]) => { const was = window.api; window.calls = [];
  window.api = (p, b) => { if (p.startsWith("/api/drafts/") || p === "/api/send") calls.push(p + " " + (b?.id || ""));
    return was(p, b).then((r) => {
      if (p === "/api/drafts/yes") return { ok: true, auto: true };
      if (p === "/api/drafts") [...r.drafts, ...(r.recent || [])].forEach((d) => {
        if (d.id === "9a8b7c6d5e4f") { d.action = act; if (changed) d.fp = "other"; } });
      return r; }); }; }"""


@pytest.fixture(scope="module")
def demo():
    pw = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b, f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&drafts&open=@1"
        b.close()
    srv.shutdown()


@pytest.mark.parametrize("width, changed, act, does", [(390, False, "send", "отправляю"), (390, True, "send", ""),
                                                       (1440, False, "send", "отправляю"),
                                                       (390, False, "draft", "выполняю")])   # письмо в «Черновики»
def test_e2e_retry_is_one_tap(demo, width, changed, act, does):
    b, url = demo
    pg = b.new_page(viewport={"width": width, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    try:
        pg.goto(url)
        retry = pg.locator(f'[data-drs="{KEY}"] [data-drf-retry]').first
        retry.wait_for()
        pg.evaluate(SPY, [changed, act])
        retry.click()
        if changed:                                          # другой текст: прежнее «Да» не про него
            pg.wait_for_function("document.body.innerText.includes('Черновик снова ждёт вашего «Да»')")
            assert pg.evaluate("calls") == ["/api/drafts/retry 9a8b7c6d5e4f"]
        else:
            pg.wait_for_function("(t) => document.body.innerText.includes(t)",
                                 arg=f"Подтверждено — {does}; итог появится здесь")
            assert pg.evaluate("calls") == ["/api/drafts/retry 9a8b7c6d5e4f", "/api/drafts/yes 9a8b7c6d5e4f"]
            card = pg.locator(f'[data-drs="{KEY}"]').first
            card.wait_for()
            assert f"Подтверждено — {does}" in card.inner_text()                  # не «ждёт агента»
            assert pg.locator(f'[data-drf="{KEY}"]').count() == 0                 # второй раз не спрашиваем
        assert not errs, errs
    finally:
        pg.close()
