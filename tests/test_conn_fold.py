"""«Подключения» без повторов (T622): одна плитка на сервис, способ — внутри; «Назад» на каждом шаге."""
import functools
import http.server
import re
import threading
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
FOLD = (WEB / "js" / "connfold.js").read_text(encoding="utf-8")


def test_families_and_map_doc():
    ids = re.findall(r'\{ id: "(\w+)", title:', FOLD)
    assert ids == ["whatsapp", "max", "vk", "mail", "google", "apple", "claude"]
    doc = (Path(__file__).resolve().parents[1] / "docs" / "CONNECTIONS-MAP.md").read_text(encoding="utf-8")
    for name in ("WhatsApp", "MAX", "VK", "Почта", "Google", "Apple", "Claude"):
        assert f"**{name}**" in doc


def test_mailbox_two_steps_and_back():
    mb = (WEB / "js" / "mailbox.js").read_text(encoding="utf-8")
    assert "Чья почта?" in mb and "data-mbback" in mb and 'const PROV = [["gmail", "Gmail"' in mb
    assert 'data-back="1"' in (WEB / "index.html").read_text(encoding="utf-8").split("function sSheet(", 1)[1][:900]


def test_e2e_fold_in_demo():
    sync_api = pytest.importorskip("playwright.sync_api")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 390, "height": 844})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&simple=0&role=owner")
            pg.wait_for_timeout(1500)
            pg.evaluate('show("home"); setHome("integrations")')
            pg.wait_for_timeout(3000)
            fams = pg.evaluate("[...document.querySelectorAll('.cn-fam')].map(e => e.dataset.fam)")
            assert {"whatsapp", "max", "vk", "mail", "google", "apple", "claude"} <= set(fams), fams
            sel = "[...document.querySelectorAll('#mcpBox .tile:not(.cn-folded)')].map(e => e.textContent)"
            visible = pg.evaluate(sel)
            assert sum("WhatsApp" in t for t in visible) == 1 and sum("MAX" in t for t in visible) == 1
            pg.locator('.cn-fam[data-fam="whatsapp"]').click()
            pg.wait_for_timeout(400)
            pg.locator(".sheet button[data-i]").first.click()
            pg.wait_for_timeout(900)
            assert pg.locator(".sback").count() == 1                       # «Назад» — на лист выбора способа
            assert errs == []
    finally:
        srv.shutdown()
