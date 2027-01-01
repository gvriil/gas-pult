"""«Назад» в Telegram закрывает то, что сверху: лист, раздел, меню, картинку. Экран под ними не меняется.

Было: кнопка Telegram звала общую ``back()`` страницы. Под открытым листом менялся экран, а лист оставался; на главной и
в простом режиме кнопки при открытом листе не было. То же делал свайп от левого края. Esc закрывал два окна сразу:
вопрос и раздел под ним. «Штаб» → «Править» открывал окно ввода под разделом — его не было видно."""

import threading
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"

# Поддельный Telegram.WebApp. Кнопка «Назад» — как в telegram-web-app.js: обработчики вызываются по порядку подписки,
# список живой (обработчик может отписаться во время вызова), ошибка одного не мешает остальным.
STUB = """(() => {
  const on = [], bb = { shown: false, show() { bb.shown = true; return bb; }, hide() { bb.shown = false; return bb; },
    onClick(f) { if (!on.includes(f)) on.push(f); return bb; },
    offClick(f) { const i = on.indexOf(f); if (i >= 0) on.splice(i, 1); return bb; } };
  window.__bb = bb; window.__bbErr = [];
  window.__back = () => {
    for (let i = 0; i < on.length; i++) try { on[i](); } catch (e) { window.__bbErr.push(String(e)); } };
  const base = { initData: '', initDataUnsafe: {}, colorScheme: 'light', themeParams: {}, platform: 'ios',
    version: '8.0',
    isFullscreen: false, contentSafeAreaInset: { top: 46 }, safeAreaInset: { top: 24 }, isVersionAtLeast: () => true,
    BackButton: bb, onEvent() {}, offEvent() {} };
  const noop = new Proxy(function () {}, { get: () => noop, apply: () => undefined });
  window.Telegram = { WebApp: new Proxy(base, { get: (t, k) => (k in t ? t[k] : noop) }) }; })();"""

OVER = ".sheet-bg, .hub-bg, .brief-bg, .bd-bg, .sys-bg, .us-bg, .ov-bg, .dv-bg, .pal-bg"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@contextmanager
def phone(query="demo&dev", width=390):
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": width, "height": 844})
            pg.set_default_timeout(15000)
            pg.add_init_script(STUB)
            pg.route("**/telegram-web-app.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
            pg.errs = []
            pg.on("pageerror", lambda e: pg.errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?{query}")
            pg.wait_for_function("typeof start === 'function' && start.done === true")
            pg.wait_for_timeout(500)
            yield pg
            assert pg.errs == [] and pg.evaluate("window.__bbErr") == []
            br.close()
    finally:
        srv.shutdown()


NESTED = """sheet('Первый', [{ label: 'Дальше', run() {
  sheet('Второй', [{ label: 'Пункт', run() {} }]); } }])"""


def where(pg):
    return pg.evaluate("[view, homeView, current]")


def windows(pg):
    return pg.evaluate(f"[...document.querySelectorAll('{OVER}')].map((x) => x.className)")


def tap_back(pg):
    """Кнопка видна — человек нажал её в шапке Telegram."""
    pg.wait_for_function("window.__bb.shown")
    pg.evaluate("window.__back()")
    pg.wait_for_timeout(350)


def go_home(pg):
    """Демо на телефоне открывается сразу в чате — выходим к списку."""
    pg.evaluate("show('home'); setHome('sessions')")
    pg.wait_for_function("view === 'home'")
    pg.wait_for_timeout(300)


def swipe_from_edge(pg):
    """Палец от левого края вправо: в чате это «назад», на главной — панель чатов."""
    pg.evaluate("""async () => { const el = document.elementFromPoint(6, 400) || document.body;
      const t = (x) => new Touch({ identifier: 1, target: el, clientX: x, clientY: 400 });
      const fire = (n, x) => el.dispatchEvent(new TouchEvent(n, { bubbles: true, cancelable: true,
        touches: n === 'touchend' ? [] : [t(x)], targetTouches: [], changedTouches: [t(x)] }));
      fire('touchstart', 6);
      for (const x of [30, 90, 180, 260, 330]) { fire('touchmove', x); await new Promise((r) => setTimeout(r, 20)); }
      fire('touchend', 330); await new Promise((r) => setTimeout(r, 500)); }""")


def on_top(pg, sel):
    """Окно видно: в его середине — оно само, а не раздел поверх."""
    return pg.evaluate("""(q) => { const w = [...document.querySelectorAll(q)].at(-1),
        r = w.firstElementChild.getBoundingClientRect();
      return w.contains(document.elementFromPoint(r.left + r.width / 2, r.top + Math.min(30, r.height / 2))); }""", sel)


def go_chat(pg):
    pg.evaluate("openSession(sessions[0].id)")
    pg.wait_for_function("view === 'session'")
    pg.wait_for_timeout(400)


def test_sheet_closes_and_screen_stays():
    with phone() as pg:
        go_home(pg)
        pg.evaluate("setHome('integrations')")
        pg.wait_for_timeout(400)
        before = where(pg)
        assert before[:2] == ["home", "integrations"]
        pg.evaluate("sheet('Проверка', [{ label: 'Пункт', run() {} }])")
        tap_back(pg)
        assert windows(pg) == [] and where(pg) == before
        tap_back(pg)                                          # окон нет — как раньше: к списку чатов
        assert where(pg)[:2] == ["home", "sessions"]


def test_button_appears_on_home_only_while_window_is_open():
    with phone() as pg:
        go_home(pg)
        assert where(pg)[:2] == ["home", "sessions"] and not pg.evaluate("window.__bb.shown")
        pg.evaluate("sheet('Проверка', [{ label: 'Пункт', run() {} }])")
        tap_back(pg)
        assert windows(pg) == [] and where(pg)[:2] == ["home", "sessions"]
        pg.wait_for_function("!window.__bb.shown")


def test_nested_sheet_returns_to_parent():
    with phone() as pg:
        pg.evaluate(NESTED)
        pg.locator(".sheet button", has_text="Дальше").click()
        pg.wait_for_function("document.querySelector('.sheet h3')?.textContent === 'Второй'")
        tap_back(pg)
        assert pg.evaluate("[...document.querySelectorAll('.sheet h3')].map((x) => x.textContent)") == ["Первый"]
        tap_back(pg)
        assert windows(pg) == []


OPEN = {"brief": "briefOpen('fresh')"}                         # остальные разделы открывает open()


def open_part(pg, name, cls):
    pg.evaluate(f"part('{name}').then((m) => {{ m.{OPEN.get(name, 'open()')}; }})")
    pg.wait_for_selector("." + cls)
    pg.wait_for_timeout(500)


@pytest.mark.parametrize("name,cls", [("brief", "brief-bg"), ("board", "bd-bg"), ("system", "sys-bg"),
                                      ("users", "us-bg"),
                                      ("overview", "ov-bg"), ("hub", "hub-bg"), ("onevoice", "ov-bg")])
def test_section_closes_and_chat_stays(name, cls):
    with phone() as pg:
        go_chat(pg)
        before = where(pg)
        open_part(pg, name, cls)
        tap_back(pg)
        assert windows(pg) == [] and where(pg) == before


def test_sheet_over_section_goes_first():
    with phone() as pg:
        open_part(pg, "brief", "brief-bg")
        pg.evaluate("confirmDanger('Удалить?', () => { window.__gone = true; })")
        pg.wait_for_selector(".ask-bg")
        tap_back(pg)
        assert [c.split()[0] for c in windows(pg)] == ["brief-bg"]
        assert not pg.evaluate("window.__gone")                # «Назад» — не согласие
        tap_back(pg)
        assert windows(pg) == []


def test_menu_and_chats_panel_close_first():
    with phone() as pg:
        go_chat(pg)
        before = where(pg)
        pg.evaluate("navOpen(true)")
        pg.wait_for_function("NAV.open")
        pg.evaluate("confirmDanger('Удалить?', () => {})")       # вопрос из меню чата — поверх панели
        pg.wait_for_selector(".ask-bg")
        tap_back(pg)
        assert windows(pg) == [] and pg.evaluate("NAV.open")
        tap_back(pg)
        assert where(pg) == before and not pg.evaluate("NAV.open")


def test_picture_closes_and_chat_stays():
    dot = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="
    with phone() as pg:
        go_chat(pg)
        before = where(pg)
        pg.evaluate("(u) => part('media').then(() => lightbox([u], 0))", dot)
        pg.wait_for_selector(".lb")
        tap_back(pg)
        assert pg.locator(".lb").count() == 0 and where(pg) == before
        tap_back(pg)
        assert where(pg)[0] == "home"


def test_simple_mode_shows_button_only_for_window():
    with phone("demo&simple=1") as pg:
        assert pg.evaluate("SIM.on") and not pg.evaluate("window.__bb.shown")
        pg.locator("#sSet").click()
        pg.wait_for_selector(".sheet-bg")
        tap_back(pg)
        assert windows(pg) == [] and pg.evaluate("SIM.on")
        pg.wait_for_function("!window.__bb.shown")


def test_board_edit_opens_over_section():
    """«Штаб» → «Править» у строки доски: окно ввода видно, «Назад» закрывает сначала его, потом раздел."""
    with phone() as pg:
        pg.evaluate("sessions[0].wname = 'shtap-demo'")          # правку получает окно штаба
        open_part(pg, "board", "bd-bg")
        n = pg.evaluate("""[...document.querySelectorAll('.bd-bg [data-a=edit]')]
          .findIndex((b) => !document.querySelector('.bd-bg')._rows[b.dataset.k].task)""")
        pg.locator(".bd-bg [data-a=edit]").nth(n).click()
        pg.wait_for_selector("#taskText")
        pg.wait_for_timeout(300)
        assert on_top(pg, ".sheet-bg")
        tap_back(pg)
        assert windows(pg) == ["bd-bg"]
        tap_back(pg)
        assert windows(pg) == []


@pytest.mark.parametrize("name,cls", [("brief", "brief-bg"), ("users", "us-bg"), ("hub", "hub-bg")])
def test_edge_swipe_does_not_move_screen_under_section(name, cls):
    with phone() as pg:
        go_chat(pg)
        before = where(pg)
        open_part(pg, name, cls)
        swipe_from_edge(pg)
        assert windows(pg) == [cls] and where(pg) == before
        tap_back(pg)
        swipe_from_edge(pg)                                     # окон нет — жест работает, как раньше
        assert where(pg)[0] == "home"


@pytest.mark.parametrize("name,cls", [("brief", "brief-bg"), ("board", "bd-bg"), ("system", "sys-bg"),
                                      ("users", "us-bg"),
                                      ("overview", "ov-bg"), ("hub", "hub-bg")])
def test_esc_closes_question_then_section(name, cls):
    with phone(width=1280) as pg:
        open_part(pg, name, cls)
        pg.evaluate("confirmDanger('Удалить?', () => { window.__gone = true; })")
        pg.wait_for_selector(".ask-bg")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        assert windows(pg) == [cls] and not pg.evaluate("window.__gone")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        assert windows(pg) == []


def test_search_opens_over_section_and_leads_to_chat():
    """Ctrl+K поверх «Сегодня»: поиск виден, Esc закрывает только его, выбранный чат не остаётся под разделом."""
    with phone(width=1280) as pg:
        open_part(pg, "brief", "brief-bg")
        pg.keyboard.press("Control+k")
        pg.wait_for_selector(".pal-bg li[data-k]")
        assert on_top(pg, ".pal-bg")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        assert windows(pg) == ["brief-bg"]
        pg.keyboard.press("Control+k")
        title = pg.evaluate("sessions.at(-1).title || sessions.at(-1).name")
        pg.locator(".pal-bg input").fill(title)
        pg.keyboard.press("Enter")
        pg.wait_for_function("view === 'session' && current === sessions.at(-1).id")
        assert windows(pg) == []


def test_search_keeps_section_for_windows_and_closes_nested_sheets_for_chat():
    """«Отзыв» из поиска открывается поверх «Сегодня», раздел на месте; переход в чат закрывает и листы с «Назад»."""
    with phone(width=1280) as pg:
        open_part(pg, "brief", "brief-bg")
        pg.keyboard.press("Control+k")
        pg.locator(".pal-bg li[data-k]", has_text="Отзыв").click()
        pg.wait_for_function("document.querySelectorAll('.sheet-bg').length === 1")
        assert windows(pg)[0] == "brief-bg" and on_top(pg, ".sheet-bg")
        pg.evaluate("document.querySelectorAll('.sheet-bg').forEach((x) => x.remove())")
        pg.evaluate(NESTED)
        pg.locator(".sheet-bg button", has_text="Дальше").click()
        pg.wait_for_selector(".sheet-bg [data-back]")
        pg.keyboard.press("Control+k")
        pg.locator(".pal-bg input").fill(pg.evaluate("sessions.at(-1).title || sessions.at(-1).name"))
        pg.keyboard.press("Enter")
        pg.wait_for_function("view === 'session' && current === sessions.at(-1).id")
        assert windows(pg) == []


@pytest.mark.parametrize("where_from", ["экран", "раздел"])
def test_help_opens_over_window_it_explains(where_from):
    """«Подсказать» в листе: подсказка видна поверх него, «Назад» и Esc возвращают к листу."""
    with phone() as pg:
        if where_from == "раздел":
            open_part(pg, "board", "bd-bg")
        pg.evaluate("sheet('Проверка', [{ label: 'Пункт', run() {} }])")
        pg.wait_for_selector(".sheet-bg .hpill.insheet")
        before = windows(pg)
        for leave in (tap_back, lambda p: p.keyboard.press("Escape")):
            pg.locator(".sheet-bg .hpill.insheet").click()
            pg.wait_for_selector(".help-bg")
            pg.wait_for_timeout(300)
            assert on_top(pg, ".help-bg")
            pg.wait_for_selector(".help-bg .hchips .btn")
            assert pg.evaluate("""Math.min(...[...document.querySelectorAll('.help-bg .btn')]
              .map((b) => b.getBoundingClientRect().height))""") >= 44          # были сжаты до 11 px
            leave(pg)
            pg.wait_for_timeout(200)
            assert windows(pg) == before


def test_esc_closes_menu_or_picture_before_window():
    dot = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="
    with phone(width=1280) as pg:
        pg.evaluate("sheet('Проверка', [{ label: 'Пункт', run() {} }])")
        pg.evaluate("popMenu(document.querySelector('.sheet [data-i]'), [{ label: 'Один', run() {} }])")
        pg.wait_for_selector(".pop")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        assert pg.locator(".pop").count() == 0 and windows(pg) == ["sheet-bg"]
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        open_part(pg, "hub", "hub-bg")
        pg.evaluate("(u) => part('media').then(() => lightbox([u], 0))", dot)
        pg.wait_for_selector("body > .lb")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        assert pg.locator("body > .lb").count() == 0 and windows(pg) == ["hub-bg"]


def test_esc_closes_only_top_window():
    with phone(width=1280) as pg:
        open_part(pg, "brief", "brief-bg")
        pg.evaluate("part('whatsnew').then((m) => m.open())")
        pg.wait_for_selector(".sheet-bg")
        pg.wait_for_timeout(300)
        pg.locator(".sheet-bg [data-close]").focus()
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        assert windows(pg) == ["brief-bg"]
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        assert windows(pg) == []
