"""Плашка напоминания видна и не стирается настоящим toast() (находка 20.12: toast() удалял все «.toast», плашка
исчезала в тот же миг, «Понятно» и «подключите канал» человек не видел). Демо-панель в браузере, не заглушка."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"


def run(width):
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
            pg.evaluate("""(async () => {
              const old = api;
              api = async (p, b) => (p.startsWith("/api/notices?") ? { items: [
                { id: "n1", text: "Напоминание: позвонить поставщику", external: false },
                { id: "n2", text: "Напоминание: оплатить счёт", external: true }] } : old(p, b));
              const m = await part("notices"); await m.poll();
            })(); 0""")
            pg.wait_for_selector(".notice-remind")
            out = {"before": pg.locator(".notice-remind").count()}
            pg.evaluate("toast('другое сообщение'); toast('и ещё одно'); 0")      # настоящий toast()
            pg.wait_for_timeout(400)
            out["after"] = pg.locator(".notice-remind").count()
            out["texts"] = pg.evaluate("[...document.querySelectorAll('.notice-remind')]"
                                       ".map((x) => x.textContent)")
            out["visible"] = pg.locator(".notice-remind").first.is_visible()
            out["buttons"] = pg.evaluate("[...document.querySelectorAll('.notice-remind button')]"
                                         ".map((x) => x.textContent)")
            pg.locator(".notice-remind button", has_text="Понятно").first.click()
            pg.wait_for_timeout(300)
            out["left"] = pg.locator(".notice-remind").count()
            out["errs"] = errs
            b.close()
            return out
    finally:
        srv.shutdown()


@pytest.mark.parametrize("width", [390, 1366])
def test_notice_card_survives_real_toast_and_has_actions(width):
    pytest.importorskip("playwright.sync_api")
    o = run(width)
    assert o["before"] == 2 and o["after"] == 2 and o["visible"] is True        # плашки на месте после настоящих тостов
    assert all(t.count("Напоминание") == 1 for t in o["texts"])               # без «Напоминание: Напоминание:»
    assert "Подключить связь" in o["buttons"] and o["buttons"].count("Понятно") == 2
    assert o["left"] == 1 and o["errs"] == []                                  # «Понятно» убирает одну плашку


def test_no_code_clears_every_toast_without_sparing_the_reminder_card():
    """Все места, что убирают прежние тосты, обходят плашку напоминания (иначе она исчезает в тот же миг)."""
    for f in [WEB / "index.html", *sorted((WEB / "js").glob("*.js"))]:
        text = f.read_text(encoding="utf-8")
        assert 'querySelectorAll(".toast")' not in text, f.name


def run_from_chat(width):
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
            pg.evaluate("openSession(sessions[0].id)")
            pg.wait_for_function("current && view === 'session'")
            out = {"from": pg.evaluate("view")}
            pg.evaluate("part('notices').then((m) => m.openLink()); 0")
            pg.wait_for_function("view === 'home' && homeView === 'integrations'")
            out["view"], out["home"] = pg.evaluate("[view, homeView]")
            out["shown"] = pg.locator("#integrationsView").is_visible()
            out["errs"] = errs
            b.close()
            return out
    finally:
        srv.shutdown()


@pytest.mark.parametrize("width", [390, 1366])
def test_connect_link_works_from_an_open_chat(width):
    """«Подключить связь» из открытого чата (не с «главной»): экран «Подключения» открывается."""
    pytest.importorskip("playwright.sync_api")
    o = run_from_chat(width)
    assert o["from"] == "session" and o["view"] == "home" and o["home"] == "integrations"
    assert o["shown"] is True and o["errs"] == []
