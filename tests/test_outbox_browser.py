"""Черновик и очередь отправки в браузере (P0 14.12): пузырёк не стирается по таймеру, текст переживает перезагрузку."""

import importlib.util
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "gas_pult" / "web"


def test_no_timer_removal_in_core():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "> 120000));" not in html and 'part("outbox")' in html
    assert "keepText(r.text); await del(id)" in (WEB / "js" / "voicejob.js").read_text(encoding="utf-8")


def test_e2e_outbox_demo():
    pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sys.path.insert(0, str(ROOT / "tests" / "e2e"))
    spec = importlib.util.spec_from_file_location("outbox_demo", ROOT / "tests" / "e2e" / "outbox_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.run(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
    finally:
        srv.shutdown()
