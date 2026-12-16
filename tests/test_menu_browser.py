"""Новое меню в браузере (T133): каждый пункт нажат, каждый раздел открыт, 390 и 1440 px, светлая и тёмная тема."""

import importlib.util
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "gas_pult" / "web"


def test_e2e_menu_demo():
    pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sys.path.insert(0, str(ROOT / "tests" / "e2e"))
    spec = importlib.util.spec_from_file_location("menu_demo", ROOT / "tests" / "e2e" / "menu_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.run(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&menu=2")
    finally:
        srv.shutdown()
