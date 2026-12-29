"""T672 (UX-обзор 1.88.5): на телефоне (390 и 360 px) «Входящие» и «Задачи» на виду в шапке главной — путь до задачи
в одно нажатие; всё помещается на экран; ушедшие кнопки («Мессенджер», «Подсказать») — в «Настройках»."""
import os
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def test_header_css_keeps_inbox_and_tasks_on_home():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert "#hubBtn, body.in-chat :is(#inboxBtn, #themeTop, #tasksTop) { display: none !important; }" in page
    assert "body:not(.focus) #tasksTop { display: none" not in page


@pytest.mark.skipif(not shutil.which("chromium") and not os.environ.get("GAS_PULT_CHROME")
                    and not Path.home().joinpath(".cache/ms-playwright").exists(), reason="нет браузера")
def test_e2e_phone_header_fits_and_settings_hold_the_rest():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            for w in (390, 360):
                pg = b.new_page(viewport={"width": w, "height": 800})
                pg.goto(base + "?demo&dev")
                pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
                pg.evaluate("show('home'); setHome('sessions')")
                pg.wait_for_timeout(600)
                for i in ("tasksTop", "inboxBtn", "settingsBtn", "navBtn"):
                    box = pg.locator("#" + i).bounding_box()
                    assert box and box["width"] > 0 and box["x"] + box["width"] <= w, (w, i, box)
                assert not pg.is_visible("#hubBtn") and not pg.is_visible("#helpBtn"), w
                pg.click("#settingsBtn")
                pg.wait_for_selector(".sheet")
                txt = pg.inner_text(".sheet")
                assert "Мессенджер" in txt and "Подсказать" in txt, (w, txt[:200])
                pg.close()
            b.close()
    finally:
        srv.shutdown()


@pytest.mark.skipif(not Path.home().joinpath(".cache/ms-playwright").exists() and not os.environ.get("GAS_PULT_CHROME"),
                    reason="нет браузера")
def test_e2e_tour_on_phone_has_no_empty_step_and_focus_returns_to_visible_button():
    """Тур на 390 px: шаг «Подсказать» (кнопка скрыта) пропущен, после тура фокус — на «Настройках», а не в пустоте."""
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    fake = """() => { window.__steps = []; window.driver = { js: { driver: (cfg) => ({
        drive() { cfg.steps.forEach((st) => window.__steps.push([st.popover.title, !!st.element()]));
                  setTimeout(() => cfg.onDoneClick(), 50); },
        destroy() { cfg.onDestroyed(); } }) } }; }"""      # driver.js — с CDN; здесь подмена: ловим шаги
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 390, "height": 800})
            pg.goto(base + "?demo&dev&tour=0")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("show('home'); setHome('sessions')")
            pg.evaluate("const d = document.getElementById('demoBar'); if (d) d.hidden = true")
            pg.wait_for_timeout(600)
            pg.evaluate(fake)
            pg.evaluate("startTour(tourKind(), true)")
            pg.wait_for_function("window.__steps.length > 0", timeout=10000)
            pg.wait_for_timeout(800)
            steps = pg.evaluate("window.__steps")
            assert steps and all(ok for _, ok in steps), steps                     # у каждого шага есть видимая цель
            assert not any("Подсказ" in t for t, _ in steps), steps
            assert pg.evaluate("document.activeElement.id") == "settingsBtn"
            b.close()
    finally:
        srv.shutdown()
