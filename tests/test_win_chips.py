"""Окно из ответа — кнопка-чип, «Назад» возвращает (владелец 20.12), и ссылка ``?win=`` находит окно по имени.

Причина «Окно не найдено» при живом окне: ядро кладёт в ``name`` названием чата, имя окна tmux — в ``wname``
(``named``, 19.11), а ``winlink.find`` сравнивал ``name`` — ни одно окно не находилось."""

import importlib.util
import json
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).parent.parent / "src/gas_pult/web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="нет node")
def test_win_link_finds_window_by_tmux_name_not_chat_title():
    js = ("import * as w from '" + (WEB / "js/winlink.js").as_uri() + "';\n"
          "const list = [{id:'@181', name:'Чаты и проекты', wname:'gas-pult-chaty', status:'idle'},"
          "{id:'@185', name:'Новый чат', wname:'gas-pult-pr', status:'idle'},"
          "{id:'@9', name:'gas-pult-chaty', wname:'старое', status:'stopped'}];\n"
          "console.log(JSON.stringify({a: w.find(list, 'gas-pult-chaty')?.id, b: w.find(list, 'gas-pult-pr')?.id,"
          " c: w.find(list, 'нет'), d: w.similar(list, 'gas-pult-cha').map((s) => s.id),"
          " e: w.find([{id:'@1', name:'x', wname:'a-b', space:'demo'}], 't:demo:a-b')?.id}));")
    out = json.loads(subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True,
                                    check=True).stdout)
    assert out == {"a": "@181", "b": "@185", "c": None, "d": ["@181", "@185"], "e": "@1"}   # имя окна, не название чата


def test_core_wires_chips_back_button_and_resets_the_stack():
    assert 'part("winlink").then((m) => m.chips(' in INDEX                         # чипы в ответах
    assert "function winGo(name)" in INDEX.replace("async function", "function")   # нажатие
    assert "WINBACK.push({ w: current, y: SC.scrollTop" in INDEX                  # место чтения запоминается
    assert "if (view === \"session\" && WINBACK.length) return winBackGo();" in INDEX   # «Назад» возвращает
    assert "if (!WINNAV) { WINBACK.length = 0; winBackPaint(); }" in INDEX         # другой путь в чат — стопка сброшена


def test_e2e_chips_in_browser():
    pytest.importorskip("playwright.sync_api")
    if not shutil.which("google-chrome") and not shutil.which("chrome"):
        pytest.skip("нет Chrome для Playwright")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    spec = importlib.util.spec_from_file_location("win_chips_demo", Path(__file__).parent / "e2e" / "win_chips_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.run(f"http://127.0.0.1:{srv.server_address[1]}/?demo&dev")
    finally:
        srv.shutdown()
