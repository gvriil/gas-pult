"""T680 (UX-обзор 1.88.5): при сбое сети блок «Подключения», «Задачи», «Мессенджер» не исчезают молча и не выдают
сырой текст ошибки — человеческая фраза и «Повторить»."""
import os
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def test_failures_have_retry_and_no_raw_text():
    core = (WEB / "index.html").read_text(encoding="utf-8")
    hub = (WEB / "js" / "hub.js").read_text(encoding="utf-8")
    health = (WEB / "js" / "connhealth.js").read_text(encoding="utf-8")
    assert "function toast(text, ms = 2600, act)" in core
    assert '"Задачи не загрузились: " + er.message' not in core and "openTasks" in core
    assert "data-ch-retry" in health and '() => { box.innerHTML = ""; }' not in health
    assert 'toast(tr("hub.title", "Мессенджер") + ": " + e.message' not in hub
    assert hub.count("feedFail(err)") == 2 and "data-feedretry" in hub
    assert "run: open" in hub


@pytest.mark.skipif(not shutil.which("chromium") and not os.environ.get("GAS_PULT_CHROME")
                    and not Path.home().joinpath(".cache/ms-playwright").exists(), reason="нет браузера")
def test_e2e_toast_retry_and_health_block_on_network_failure():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 390, "height": 800})
            pg.goto(base + "?demo&dev")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("() => { window.__n = 0; toast('Не открылось', 9000, { run: () => { window.__n++; } }); }")
            pg.click(".toast .toast-undo")
            assert pg.evaluate("window.__n") == 1 and pg.locator(".toast").count() == 0
            pg.evaluate("""async () => {
                const box = document.createElement("div"); box.id = "hbx"; document.body.append(box);
                const real = window.api; window.__real = real;
                window.api = () => Promise.reject(Object.assign(new Error("x"), { net: true }));
                const m = await part("connhealth"); await m.section(box);
            }""")
            assert "Повторить" in pg.inner_text("#hbx"), pg.inner_text("#hbx")
            b.close()
    finally:
        srv.shutdown()
