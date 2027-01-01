"""Панель чатов слева (как в ChatGPT / Claude.ai): разметка и сценарий в браузере (tests/e2e/nav_demo.py).

Статически: ✎ «Новый чат» сверху панели, поиск (Ctrl+K), «⋯» у строки открывает меню у строки (popMenu, не sheet),
первым — «Закрепить»; удаление — с плашкой «Отменить» до запроса к серверу; окно нового чата — при первой отправке.
"""

import re
from pathlib import Path

import pytest
from webtext import read_page

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html"
_JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js"
MOVED = "".join((_JS / f"{n}.js").read_text(encoding="utf-8")   # вынесено из ядра
                for n in ("spaceviews", "tourrun", "focusviews", "connviews", "voicecards", "accountviews",
                          "setupviews"))
PAGE = read_page(WEB) + MOVED


def fn(name: str) -> str:
    i = PAGE.rindex(f"function {name}(")   # настоящее тело — после заглушки в ядре
    return PAGE[i:PAGE.index("\n}\n", i)]


def test_nav_markup():
    head = PAGE[PAGE.index('<aside class="nav" id="nav"'):PAGE.index("</aside>")]
    assert head.index('id="navNew"') < head.index('id="navList"'), "«Новый чат» — сверху"
    for x in ('id="navSearchBtn"', 'id="navMoreBtn"', 'id="navQ"'):
        assert x in head, x
    for x in ('id="navBtn"', 'id="composeBtn"'):
        assert x in PAGE, x


def test_row_menu_is_popover_and_pin_first():
    items = fn("navItems0")                                             # 20.11: navItems = navItems0 + «Выше/Ниже»
    sess = items[items.index("const name = s.title || s.name;"):]       # меню владельца (у фокуса — своё, выше)
    assert sess.index('"Открепить" : "Закрепить"') < sess.index('"Переименовать"') < sess.index('"Удалить"')
    assert "sheet(" not in fn("popMenu")
    assert re.search(r'e\.target\.closest\("\[data-nmore\]"\)\) return popMenu', PAGE)


def test_delete_goes_right_away_and_new_chat_waits_for_send():
    d = fn("chatDelete")                                                 # navDelete — через chatDelete (пункт 9)
    assert "chatDelete(" in fn("navDelete")
    assert "undoBar(" in d and "/api/chat/delete" in d
    # #179 P1.4: запрос — сразу (через 5 с закрытая панель не удаляла ничего), «Отменить» — из корзины
    assert d.index("/api/chat/delete") < d.index("undoBar("), "запрос уходит сразу, плашка — после"
    assert "/api/project/session" not in fn("newChat") and "/api/new" not in fn("newChat")
    nc = (WEB.parent / "js/newchat.js").read_text(encoding="utf-8")   # черновик — часть js/newchat.js (19.11)
    assert "export async function send()" in nc and "/api/project/session" in nc
    assert "if (DRAFT) return draftSend();" in fn("sendText")


def test_recent_by_last_message():
    assert "const lastMsg = (s) => Math.max(+s.said || 0, +s.asked || 0)" in PAGE


def test_e2e_nav_demo():
    import importlib.util
    import shutil
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    pytest.importorskip("playwright.sync_api")
    if not shutil.which("google-chrome") and not shutil.which("chrome"):
        pytest.skip("нет Chrome для Playwright")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB.parent)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    spec = importlib.util.spec_from_file_location("nav_demo", Path(__file__).resolve().parent / "e2e" / "nav_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.run(f"http://127.0.0.1:{srv.server_address[1]}/?demo&dev")
    finally:
        srv.shutdown()


def test_rail_is_beside_nav_with_projects():
    """Узкая полоса (свёрнутая панель на ПК): рядом с #nav, не внутри главной; четыре инструмента и стрелки."""
    home = PAGE[PAGE.index('<section id="home"'):PAGE.index("</section>", PAGE.index('<section id="home"'))]
    assert 'id="rail"' not in home
    assert PAGE.index('id="navBg"') < PAGE.index('id="rail"') < PAGE.index('id="scroller"')
    assert "body.split.side-mini.has-nav { --side: 60px; }" in PAGE
    rail = fn("renderRail")
    for x in ("railOpen", "railNew", "railSearch", "railSettings"):
        assert x in rail, x
    assert "data-rp" not in rail and "railProjects()" not in rail           # 20.11: без разноцветных значков
    assert "if (!t) return setMini(false);" in PAGE                          # пустая полоса — развернуть
    for n in range(1, 7):
        assert PAGE.count(f"--pj{n}-bg:") == 2 and PAGE.count(f"--pj{n}-fg:") == 2, n     # светлая и тёмная тема


def test_new_chat_like_claude():
    """Владелец 19.11: «Новый чат» — одно поле и настройки в нём; первая отправка создаёт чат; в пространстве — тоже."""
    nc = (WEB.parent / "js/newchat.js").read_text(encoding="utf-8")
    for x in ("data-dfold", "data-dmodel", 'part("picker")', "data-dmcp", 'store("lastProfile"', 'store("lastEffort"',
              '"/api/new", { name: "", effort: dr.effort || ""', 'effort: dr.effort'):
        assert x in nc, x
    assert 'ic("compose") + "Новый чат"' in PAGE
    assert "if (!p && !meta?.space) return newSession();" in fn("newChat")
    assert "body.drafting .dock { bottom: auto;" in PAGE                       # на компьютере — поле посередине


def test_e2e_rail_demo():
    """Свёрнутая панель в браузере (tests/e2e/rail_demo.py): раньше сценарий не запускался ни одним тестом."""
    import importlib.util
    import shutil
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    pytest.importorskip("playwright.sync_api")
    if not shutil.which("google-chrome") and not shutil.which("chrome"):
        pytest.skip("нет Chrome для Playwright")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB.parent)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    spec = importlib.util.spec_from_file_location("rail_demo", Path(__file__).resolve().parent / "e2e" / "rail_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.run(f"http://127.0.0.1:{srv.server_address[1]}/?demo&dev")
    finally:
        srv.shutdown()
