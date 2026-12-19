"""Терминал v2, PR 1 (владелец 30.11): любая панель — в отдельное окно браузера (/w/terminal/<окно>, /w/chat/<окно>,
/w/browser) с тем же входом и данными; на широком экране терминал — панель справа, чат рядом рабочий."""

import urllib.error
import urllib.request
from pathlib import Path

import pytest
from test_project_chats import server as server

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
HTML = (
    (WEB / "index.html").read_text(encoding="utf-8")
    + (WEB / "index.html").with_name("js").joinpath("sheets.js").read_text(encoding="utf-8")
)
TTY = (WEB / "js" / "tty.js").read_text(encoding="utf-8")


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


@pytest.mark.parametrize("path,code", [("/w/terminal/%401", 200), ("/w/chat/%403", 200), ("/w/browser", 200),
                                       ("/w/overview", 200),
                                       ("/w/terminal", 200), ("/w/nope", 404), ("/w/chat/a/b", 404)])
def test_pop_paths_serve_the_panel_page(server, path, code):
    _, base, *_ = server
    st, body = get(base + path)
    assert st == code
    if code == 200:
        root = get(base + "/")[1]
        assert body == root                                             # та же страница: права — на сервере, как всегда


def test_page_knows_pop_kind_and_opens_panel():
    assert "const POP = /^\\/w\\/(terminal|chat|browser|overview)" in HTML     # «Обзор» (GAS-79) — тоже в окно
    assert 'if (POP_KIND === "terminal")' in HTML and 'if (POP_KIND === "chat" && POP_ID)' in HTML
    assert 'classList.add("popwin", "popwin-" + POP_KIND)' in HTML     # не «pop»: так зовутся всплывающие меню ядра
    assert 'window.open("/w/chat/" + encodeURIComponent(id), "_blank")' in HTML
    for rel in ('url(brand/', 'fetch("i18n/'):                         # страница бывает по /w/… — пути от корня
        assert rel not in HTML


def test_terminal_docks_and_pops_out():
    assert 'const dock = !POP_KIND && matchMedia("(min-width: 1100px)").matches;' in TTY
    assert 'bg.className = dock ? "ttypanel ttybg" : "sheet-bg ttybg"' in TTY   # не .sheet-bg: чужие листы не закроют
    assert 'window.open("/w/terminal/" + encodeURIComponent(wid), "_blank")' in TTY
    assert "bg.isConnected ? poll() : bg.__ttyClose()" in TTY           # убрали снаружи — опрос остановлен
    assert "body.ttydock main" in HTML
