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
    fn = hub[hub.index("async function delegateMsg"):hub.index("function openMsgMenu")]
    assert "ov.act.task" in fn and "Open the task" not in fn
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


_STUB = """
(() => {
  const real = window.api;
  const msg = { svc: "telegram", chat: "c1", ts: 1000, from: "Анна", text: "Привезли витрины" };
  window.__calls = [];
  window.api = (...a) => {
    const p = String(a[0]);
    window.__calls.push(p.split("?")[0]);
    if (p.startsWith("/api/hub/feed") || p.startsWith("/api/inbox/chat")) return Promise.resolve({ messages: [msg] });
    const row = { id: "i1", svc: "telegram", chat: "c1", ts: 1000, line: msg.text };
    if (p.startsWith("/api/inbox?")) return Promise.resolve({ items: window.__inbox ? [row] : [] });
    const task = { title: "Анна: Привезли витрины", status: "todo", kind: "other", dup: !!window.__dup };
    if (p === "/api/inbox/task") return Promise.resolve({ id: "t-inbox", ...task });
    if (p === "/api/tasks/add") return Promise.resolve({ id: "t-new", ...task });
    return real(...a);
  };
})();
0
"""


@pytest.mark.skipif(not shutil.which("chromium") and not os.environ.get("GAS_PULT_CHROME")
                    and not Path.home().joinpath(".cache/ms-playwright").exists(), reason="нет браузера")
@pytest.mark.parametrize("lang,label", [("ru", "Открыть задачу"), ("en", "Open the task")])
@pytest.mark.parametrize("path,inbox,dup", [
    ("/api/tasks/add", False, False),
    ("/api/tasks/add", False, True),       # повторная: задача уже есть
    ("/api/inbox/task", True, False),
    ("/api/inbox/task", True, True),
])
def test_e2e_messenger_task_button_text_and_card_ru_en(lang, label, path, inbox, dup):
    """«Мессенджер»: кнопка в плашке — на языке интерфейса (не «Open the task» в русском), по нажатию — карточка."""
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 1200, "height": 800})
            pg.goto(f"{base}?demo&dev&lang={lang}")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.wait_for_function("typeof DICT !== 'undefined' && !!DICT['ov.act.task']")
            pg.evaluate(f"window.__inbox = {str(inbox).lower()}; window.__dup = {str(dup).lower()};")
            pg.evaluate(_STUB)
            pg.evaluate("part('hub').then((m) => m.open())")
            pg.wait_for_selector(".hub-list .hub-row")
            pg.click(".hub-list .hub-row")
            pg.wait_for_selector("[data-mmenu]")
            pg.click("[data-mmenu]")
            pg.evaluate("document.querySelector('[role=menuitem], .pop button, .popmenu button').click()")
            pg.wait_for_selector(".toast .toast-undo")
            assert pg.inner_text(".toast .toast-undo").strip() == label
            assert path in pg.evaluate("window.__calls")
            pg.click(".toast .toast-undo")
            pg.wait_for_selector(".sheet")
            assert "Привезли витрины" in pg.inner_text(".sheet")
            b.close()
    finally:
        srv.shutdown()
