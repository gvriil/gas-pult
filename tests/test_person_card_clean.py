"""Карточка человека не печатает «undefined»/«null»/«NaN», если у записи нет устройства, даты условий или роли."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
BAD = ("undefined", "null", "NaN")


def test_person_details_guard_optional_fields_in_source():
    js = (WEB / "js" / "people.js").read_text(encoding="utf-8")
    assert "(p.last.device ?" in js
    assert "(p.terms.at ?" in js and "ROLE[p.role] || p.role" in js


def test_e2e_person_card_has_no_undefined():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    people = [
        {"id": 5, "name": "Алексей", "role": "member", "last": {"at": 1766000000}},          # нет устройства
        {"id": 6, "role": "weird", "terms": {"version": 1}},                         # нет роли в списке и даты
        {"id": 7, "name": "Без входа", "role": "viewer", "kind": "guest", "tenant": "t1"},
    ]
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 390, "height": 844})
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo")
            pg.wait_for_timeout(1500)
            for rec in people:
                pg.evaluate("""async (p) => { const m = await import('/js/people.js'); m.personSheet(p) }""", rec)
                pg.wait_for_timeout(400)
                text = pg.inner_text("body")
                assert not [w for w in BAD if w in text], (rec, text)
                pg.keyboard.press("Escape")
            b.close()
    finally:
        srv.shutdown()
