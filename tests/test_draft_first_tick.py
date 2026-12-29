"""Черновик не пропадает, если его набрали сразу после открытия чата (до первого секундного тика черновиков).

Простой режим: открыли чат Б и сразу (в пределах секунды) набрали текст — раньше тик принимал поле «как есть», но не
записывал; потом человек уходил в чат А — текст Б терялся. Набранное в А за секунду до перехода тоже терялось.
"""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
LS = "Object.fromEntries(Object.entries(localStorage).filter(([k]) => k.includes('draft')))"


def _page(p, w, h):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": w, "height": h})
    pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo")
    pg.wait_for_function("SIM.on && SIM.list.length > 1")
    ids = pg.evaluate("SIM.list.slice(0, 2).map((s) => s.id)")
    return srv, b, pg, ids


def test_e2e_simple_draft_typed_right_after_opening_chat_survives():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        srv, b, pg, ids = _page(p, 390, 844)
        try:
            pg.evaluate(f"sPick({ids[0]!r})")
            pg.wait_for_function("SIM.w")
            pg.wait_for_timeout(1500)                               # чат А открыт давно, тики прошли
            pg.evaluate(f"sPick({ids[1]!r})")
            pg.fill("#sInput", "набрал сразу")                      # через миллисекунды после открытия Б
            pg.wait_for_timeout(1500)
            assert "набрал сразу" in str(pg.evaluate(LS).values())   # записан, а не только лежит в поле
            pg.evaluate(f"sPick({ids[0]!r})")
            pg.wait_for_timeout(1500)
            assert pg.input_value("#sInput") == ""                  # в А — не текст Б
            pg.evaluate(f"sPick({ids[1]!r})")
            pg.wait_for_timeout(1500)
            assert pg.input_value("#sInput") == "набрал сразу"      # вернулись в Б — текст на месте
        finally:
            b.close()
            srv.shutdown()


def test_e2e_simple_draft_typed_just_before_switching_is_kept_in_its_chat():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        srv, b, pg, ids = _page(p, 390, 844)
        try:
            pg.evaluate(f"sPick({ids[0]!r})")
            pg.wait_for_function("SIM.w")
            pg.wait_for_timeout(1500)
            pg.fill("#sInput", "для чата А")
            pg.evaluate(f"sPick({ids[1]!r})")                       # ушли раньше, чем тик записал черновик
            pg.wait_for_timeout(1500)
            assert pg.input_value("#sInput") == ""                  # в Б чужого текста нет
            pg.evaluate(f"sPick({ids[0]!r})")
            pg.wait_for_timeout(1500)
            assert pg.input_value("#sInput") == "для чата А"
        finally:
            b.close()
            srv.shutdown()
