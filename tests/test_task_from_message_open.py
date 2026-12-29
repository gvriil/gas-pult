"""T675 (UX-обзор 1.88.5): задача из сообщения «Мессенджера» и чата — в плашке сразу «Открыть задачу»."""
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


def test_static_toasts_carry_open_action():
    hub = (WEB / "js" / "hub.js").read_text(encoding="utf-8")
    act = (WEB / "js" / "msgact.js").read_text(encoding="utf-8")
    assert 'part("msgact").then((m) => m.openTask(t))' in hub
    assert "export async function openTask(t)" in act and 'path === "/api/tasks/add"' in act


@pytest.mark.skipif(not shutil.which("chromium") and not os.environ.get("GAS_PULT_CHROME")
                    and not Path.home().joinpath(".cache/ms-playwright").exists(), reason="нет браузера")
def test_e2e_chat_message_to_task_has_open_button():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 1200, "height": 800})
            pg.goto(base + "?demo&dev")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("part('msgact').then((m) => m.menu(document.body, 'Нужно согласовать сроки', sessions[0]))")
            pg.wait_for_selector(".pop, .popmenu, [role=menu]")
            pg.get_by_text("В задачу", exact=False).first.click()
            pg.wait_for_selector(".toast .toast-undo")
            assert "Открыть задачу" in pg.inner_text(".toast")
            pg.click(".toast .toast-undo")
            pg.wait_for_selector(".sheet")
            assert "Нужно согласовать сроки" in pg.inner_text(".sheet")
            b.close()
    finally:
        srv.shutdown()
