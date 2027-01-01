"""Очередь простого режима переживает перезагрузку (штаб 21.12, T373): реплика, которая ждёт конца хода, лежит в
IndexedDB (outbox) — закрыли вкладку, и она не пропала."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

WEB = Path(__file__).resolve().parent.parent / "src" / "gas_pult" / "web"


def test_source_persists_simple_pending():
    js = (WEB / "js" / "outbox.js").read_text(encoding="utf-8")
    assert "SIM.pending" in js and 'p.hold ? "hold"' in js
    html = (WEB / "index.html").read_text(encoding="utf-8") + _SIMPLE
    assert "OB?.persist();" in html and "w," in html.split("function sQueue(")[1][:400]


def test_held_reply_is_stored_on_disk():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 390, "height": 844})
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.wait_for_function("SIM.on && SIM.list.length > 0")
            pg.evaluate("sPick(SIM.list[0].id)")
            pg.wait_for_function("SIM.w")
            pg.evaluate("SIM.busy = true; SIM.act = { phase: 'working', since: Date.now() / 1000 }; sAct()")
            pg.fill("#sInput", "не потерять эту реплику")
            pg.evaluate("void sSend()")
            pg.wait_for_selector("[data-sholdcancel]")
            pg.wait_for_timeout(1200)                                                # сверка очереди раз в 0,7 с
            texts = pg.evaluate("""() => new Promise((ok) => {
              const r = indexedDB.open("gas-pult-outbox-demo");
              r.onsuccess = () => { const q = r.result.transaction("pending").objectStore("pending").getAll();
                q.onsuccess = () => ok(q.result.map((x) => x.text)); };
            })""")
            assert "не потерять эту реплику" in texts, texts
            b.close()
    finally:
        srv.shutdown()
