"""После привязки канала — плашка «Перезапустите чаты» (T376): окна, запущенные раньше mcp_at, с кнопкой
«Перезапустить»; само ничего не перезапускается."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "src" / "gas_pult" / "web"


def test_sessions_carry_born():
    src = Path(__file__).resolve().parent.parent / "src" / "gas_pult"
    assert '"born": int(w.get("born") or 0)' in (src / "panel" / "sessions.py").read_text(encoding="utf-8")
    assert 'w["born"] = proc_started(' in (src / "tmux.py").read_text(encoding="utf-8")


def test_bar_lists_old_windows_and_restarts_only_on_click():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 390, "height": 844})
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("""async () => {
              await part("demo"); window.__calls = []; const old = window.demoApi;
              window.demoApi = async (path, body) => {
                window.__calls.push(path);
                if (path === "/api/messengers") {
                  const r = await old(path, body), at = Math.floor(Date.now() / 1000) + 100;
                  r.services = [{ id: "telegram", connected: true, mcp_at: at, mcp_harness: {} }]; return r;
                }
                if (path === "/api/restart") return { id: body.w };
                return old(path, body);
              };
              sessions.forEach((s) => { s.born = 1; s.status = "idle"; });
              const box = document.createElement("div"); box.id = "mbox"; document.body.append(box);
              (await part("messengers")).section(box);
            }""")
            pg.wait_for_selector("#rsBar")
            assert pg.locator("[data-rs]").count() >= 1 and "Перезапустите чаты" in pg.inner_text("#rsBar")
            assert "/api/restart" not in pg.evaluate("window.__calls")                  # без нажатия — ничего
            pg.locator("[data-rs]").first.click()
            pg.wait_for_function("window.__calls.includes('/api/restart')")
            b.close()
    finally:
        srv.shutdown()
