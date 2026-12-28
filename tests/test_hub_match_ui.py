"""Экран «Возможные совпадения» (web/js/hubmatch.js, T609 PR 3): галочки, предпросмотр, «Объединить», «Отменить»,
«Разные люди»; кнопки от 44 px на 390 и 1366; на экране нет телефонов и адресов. Демо-данные внутри модуля."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"


def run_browser(width):
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": width, "height": 800})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("part('hubmatch').then((m) => m.open())")
            pg.wait_for_selector(".hm-r")
            out = {"groups": pg.evaluate("[...document.querySelectorAll('#hmBox .hm-h b, #hmBox summary b')]"
                                         ".map((x) => x.textContent.trim())"),
                   "go_disabled": pg.evaluate("document.querySelector('[data-go]').disabled")}
            pg.click("[data-all]")
            size = pg.evaluate("""(() => { const q = (s) => document.querySelector(s).getBoundingClientRect();
              const box = document.querySelector('#hmBox');
              return {go: [q('[data-go]').width, q('[data-go]').height], no: q('.hm-r .no').height,
                      ck: q('.hm-r .ck').height, overflow: box.scrollWidth > box.clientWidth + 1}; })()""")
            out["size"] = size
            out["screen"] = pg.evaluate("document.querySelector('#hmBox').innerText")
            pg.click("[data-go]")
            pg.wait_for_selector("#hmYes")
            out["preview"] = pg.evaluate("document.querySelector('#hmYes').closest('.sheet').innerText")
            pg.click("#hmYes")
            pg.wait_for_selector("#hmUndo")
            out["after"] = pg.evaluate("document.querySelectorAll('.hm-r').length")
            pg.click("#hmUndo")
            pg.wait_for_function("document.querySelectorAll('.hm-r').length === 3")
            pg.click(".hm-r .no")
            pg.wait_for_function("document.querySelectorAll('.hm-r').length === 2")
            out["errs"] = errs
            b.close()
            return out
    finally:
        srv.shutdown()


@pytest.mark.parametrize("width", [390, 1366])
def test_screen_flow_sizes_and_no_contact_values(width):
    pytest.importorskip("playwright.sync_api")
    o = run_browser(width)
    assert o["errs"] == []
    assert [g.split(" · ")[0] for g in o["groups"]] == ["Точно", "Вероятно", "Возможно, тёзки"]
    assert o["go_disabled"] is True
    s = o["size"]
    assert s["go"][1] >= 44 and s["no"] >= 44 and s["ck"] >= 44 and s["overflow"] is False
    assert "(1)" in o["screen"] and "Один телефон или одна почта" in o["screen"]
    assert "@example" not in o["screen"] and "79" not in o["screen"]
    assert "Анна К. + Anna K." in o["preview"] and "Ничего не удаляется" in o["preview"]
    assert o["after"] == 2
