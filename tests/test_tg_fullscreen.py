"""Полный экран в Telegram — только по явному выбору человека (владелец 18.12, P0: «приложение не должно само
переходить в полноэкранный режим»). Раньше (iPad 17.11) панель сама просила полный экран, если окно уже 60 % экрана, —
так она разворачивалась в Telegram на компьютере. Теперь: не выбирали — обычный режим; выбрали в настройках
(``tgFull = "1"``) — полный экран только в плавающем окне; вышел из полного экрана — выбор снимается."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"

# Поддельный Telegram.WebApp: любые незнакомые методы — пустые; requestFullscreen — счётчик
STUB = """(() => { window.__fs = 0; window.__ev = {};
  const base = { initData: '', initDataUnsafe: {}, colorScheme: 'light', themeParams: {}, platform: 'ios',
  version: '8.0', isFullscreen: false, contentSafeAreaInset: { top: 46 }, safeAreaInset: { top: 24 },
  isVersionAtLeast: () => true, requestFullscreen() { window.__fs++; },
  exitFullscreen() {}, onEvent(ev, fn) { (window.__ev[ev] = window.__ev[ev] || []).push(fn); }, offEvent() {} };
  const noop = new Proxy(function () {}, { get: () => noop, apply: () => undefined });
  window.Telegram = { WebApp: new Proxy(base, { get: (t, k) => (k in t ? t[k] : noop) }) }; })();"""


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.mark.parametrize("view,screen,saved,want", [
    (420, 1280, None, 0),       # Telegram на компьютере или iPad, не выбирали — обычный режим (P0 18.12)
    (420, 1280, "1", 1),        # выбрали «Во весь экран» — плавающее окно разворачивается
    (390, 390, "1", 0),         # iPhone: окно и так во весь экран — не трогаем
    (420, 1280, "0", 0),        # выключено в настройках
])
def test_fullscreen_only_by_choice(view, screen, saved, want):
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": view, "height": 800}, screen={"width": screen, "height": 900})
            pg.add_init_script(STUB + (f"localStorage.setItem('tgFull', '{saved}');" if saved else ""))
            pg.route("**/telegram-web-app.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
            pg.wait_for_timeout(1500)
            assert pg.evaluate("window.__fs") == want
            br.close()
    finally:
        srv.shutdown()


def test_exit_from_fullscreen_is_remembered():
    """Человек вышел из полного экрана кнопкой Telegram — при следующем открытии панель его не включает."""
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 420, "height": 800}, screen={"width": 1280, "height": 900})
            pg.add_init_script(STUB + "if (!sessionStorage.getItem('once')) { sessionStorage.setItem('once', '1');"
                               " localStorage.setItem('tgFull', '1'); }")
            pg.route("**/telegram-web-app.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
            url = f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev"
            pg.goto(url)
            pg.wait_for_timeout(1500)
            assert pg.evaluate("window.__fs") == 1
            pg.evaluate("Telegram.WebApp.isFullscreen = false;"
                        " (window.__ev.fullscreenChanged || []).forEach((f) => f())")
            assert pg.evaluate("localStorage.getItem('tgFull')") == "0"
            pg.goto(url)
            pg.wait_for_timeout(1500)
            assert pg.evaluate("window.__fs") == 0
            br.close()
    finally:
        srv.shutdown()
