"""Страница «Люди» /users (владелец 18.12: «отдельная страница со списком пользователей в виде таблицы… постоянной
ссылкой; доступ — только у администраторов»). Сервер отдаёт ту же страницу пульта, таблицу рисует js/users.js; данные —
/api/people (владелец и админ, остальным 403)."""

import importlib.util
import threading
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_project_chats import server as server

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "gas_pult" / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "js" / "users.js").read_text(encoding="utf-8")
PEOPLE = (WEB / "js" / "people.js").read_text(encoding="utf-8")


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


@pytest.mark.parametrize("path,code", [("/users", 200), ("/users/", 200), ("/users?id=5", 200), ("/users/x", 404)])
def test_users_path_serves_the_panel_page(server, path, code):
    _, base, *_ = server
    st, body = get(base + path)
    assert st == code
    if code == 200:
        assert body == get(base + "/")[1]                                # та же страница: права — на сервере


def test_page_opens_users_part():
    assert "|| /^\\/(users)\\/?$/.exec(location.pathname) || [];" in HTML
    assert 'if (POP_KIND === "users") part("users").then((m) => m.open());' in HTML


def test_only_owner_and_admins():
    assert 'const ADMINS = ["owner", "admin"];' in JS
    assert "const may = () => ADMINS.includes(meta?.role) && !FOCUS && !SLINK;" in JS
    assert "Эта страница — для владельца и админов пульта." in JS
    assert 'api("/api/people")' in JS                                     # данные — только через права сервера


def test_card_link_and_refresh():
    assert 'import { LEVEL, PROV, personRename, personSheet } from "./people.js";' in JS   # карточка как во всплывающем
    assert "LEVEL[p.level] || LEVEL.tester" in JS                          # уровень в пространстве (амбассадор, 18.12)
    assert 'history.replaceState(null, "", "/users?id=" + encodeURIComponent(p.id));' in JS   # ссылка на человека
    assert "body:has(.us-bg) .sheet-bg { z-index: 62; }" in JS            # карточка — поверх таблицы
    assert "if (had && !has)" in JS and "load(bg);" in JS                  # закрыли карточку — данные свежие
    assert "const wide = () => meta?.role === \"owner\" || dev();" in JS   # ID, страна, Linux — как в карточке


def test_entry_from_team_sheet():
    assert 'label: "Таблица людей"' in PEOPLE and 'part("users").then((m) => m.usersGo())' in PEOPLE
    assert 'if (!POP_KIND && split() && !tg?.initData) window.open("/users", "_blank");' in JS


def test_e2e_users_demo():
    pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    spec = importlib.util.spec_from_file_location("users_demo", ROOT / "tests" / "e2e" / "users_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.run(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
    finally:
        srv.shutdown()
