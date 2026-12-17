"""«Тестовые профили» в браузере (lab.py, 17.12): экран владельца и обычный чат профиля — телефон и компьютер, светлая и
тёмная тема. Снимки — в папку ``GAS_PULT_SHOTS``, если она задана."""

import os
from pathlib import Path

import pytest
from test_lab import _house, place, server  # noqa: F401 — фикстуры

from gas_pult import focus, webauth

BROWSERS = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache" / "ms-playwright")
LOOKS = [(390, 844, False), (390, 844, True), (1440, 900, False), (1440, 900, True)]
TECH = ("traceback", "stack", "tmux", "sandbox", "stderr", "exit code", "тестов", "лаборатор", "режим владельца",
        "http 4", "по политике", "запасные")


@pytest.fixture
def browser(monkeypatch):
    sync_api = pytest.importorskip("playwright.sync_api")
    if BROWSERS.is_dir():
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSERS))
    with sync_api.sync_playwright() as pw:
        br = pw.chromium.launch()
        yield br
        br.close()


def page(br, base, look, cookie, url="/"):
    w, h, dark = look
    ctx = br.new_context(viewport={"width": w, "height": h}, color_scheme="dark" if dark else "light")
    ctx.add_cookies([{"name": cookie[0], "value": cookie[1], "url": base}])
    ctx.route(lambda u: not u.startswith(base), lambda r: r.abort())
    pg = ctx.new_page()
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(base + url)
    pg.wait_for_function("typeof meta !== 'undefined' && !!meta")
    return pg


def shot(pg, name, look):
    if d := os.environ.get("GAS_PULT_SHOTS"):
        pg.wait_for_timeout(250)
        pg.screenshot(path=f"{d}/{name}-{look[0]}-{'dark' if look[2] else 'light'}.png")


def fits(pg):
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "страница шире экрана"


@pytest.mark.parametrize("look", LOOKS)
def test_owner_makes_a_profile_and_gets_a_link(place, browser, monkeypatch, look):     # noqa: F811
    monkeypatch.setattr(place.panel.auth, "needs_confirm", lambda tok, fresh=None: False)
    place.panel.lab.switch(False, 1)
    pg = page(browser, place.url, look, (webauth.COOKIE, place.owner))
    pg.evaluate("part('lab').then((m) => m.open())")
    sheet = pg.locator(".sheet-bg .sheet").last
    sheet.get_by_text("Профилей пока нет").wait_for()
    shot(pg, "lab-empty", look)
    sheet.get_by_text("Режим владельца").click()
    pg.get_by_text("включён: профили и ваши чаты — сначала на ваших подписках").wait_for()
    pg.get_by_text("Новый профиль").click()
    pg.fill("#labName", "Мария")
    pg.fill("#labRole", "руководитель отдела")
    shot(pg, "lab-form", look)
    pg.get_by_role("button", name="Создать профиль").click()
    pg.get_by_text("Что открыто").wait_for()
    shot(pg, "lab-card", look)
    fits(pg)
    me = place.panel.lab.profiles()[0]
    assert (me["name"], me["role"], "codex" in me["open"]) == ("Мария", "руководитель отдела", True)
    pg.locator(".sheet button", has_text="Codex на вашей подписке").click()            # закрыть Codex — одним касанием
    pg.wait_for_function("document.querySelectorAll('.sheet-bg').length === 1")
    pg.locator(".sheet button", has_text="Codex на вашей подписке").locator("[aria-checked=false]").wait_for()
    assert "codex" not in place.panel.lab.profiles()[0]["open"]
    pg.get_by_text("Аккаунты Telegram").click()
    pg.get_by_role("button", name="Иван").click()
    pg.fill("#labTg", "555")
    shot(pg, "lab-accounts", look)
    pg.get_by_role("button", name="Сохранить").click()
    pg.get_by_text("Иван, 555").wait_for()
    assert sorted(place.panel.lab.profiles()[0]["tg"]) == [2, 555]
    pg.get_by_text("Ссылка для входа").click()
    pg.locator(".sheet button", has_text="shop").last.click()
    pg.wait_for_selector("#labUrl")
    shot(pg, "lab-link", look)
    fits(pg)
    url = pg.inner_text("#labUrl")
    assert "/#focus=" in url and place.panel.focus.check_token(url.split("=")[1])["profile"] == me["id"]
    assert not pg.errs, pg.errs


@pytest.mark.parametrize("look", LOOKS)
def test_profile_sees_an_ordinary_chat(place, browser, look):                       # noqa: F811
    who = place.new("Мария", role="руководитель", open=["claude", "codex", "auto", "tools"])
    pg = page(browser, place.url, look, (focus.COOKIE, who.cookie), "/?focus")
    pg.wait_for_timeout(600)
    shot(pg, "chat-empty", look)
    w = who.start("claude")[1]["id"]
    pg.reload()
    pg.wait_for_function("typeof sessions !== 'undefined' && sessions.length === 1")
    pg.evaluate("(w) => openSession(w)", w)
    pg.wait_for_timeout(500)
    shot(pg, "chat", look)
    fits(pg)
    body = pg.inner_text("body").lower()
    assert not [x for x in (*TECH, "мария") if x in body], body
    assert not pg.is_visible('[data-act="repos"]')                              # репозитории владельца — не ему
    pg.evaluate("part('executors').then((m) => m.pick(() => {}, 'x'))")
    pg.wait_for_selector(".xpick")
    shot(pg, "chat-models", look)
    text = pg.inner_text(".xpick")
    assert not [x for x in TECH if x in text.lower()], text
    assert "Codex" in text and "Claude" in text and not [x for x in ("Antigravity", "OpenRouter", "Z.ai", "Pi") if x in
                                                          text.split()], text
    assert not pg.errs, pg.errs


@pytest.mark.parametrize("look", [LOOKS[0], LOOKS[3]])
def test_closed_model_offers_another_and_keeps_the_text(place, browser, look):      # noqa: F811
    """Модель чата закрыли посреди работы: текст человека на месте, сразу — выбор другой, после него чат идёт дальше."""
    who = place.new("Мария", open=["claude", "codex"])
    w = who.start("codex")[1]["id"]
    pg = page(browser, place.url, look, (focus.COOKIE, who.cookie), "/?focus")
    pg.wait_for_function("typeof sessions !== 'undefined' && sessions.length === 1")
    pg.evaluate("(w) => openSession(w)", w)
    pg.wait_for_timeout(400)
    place.panel.lab.put({"open": ["claude"]}, who.id)
    pg.fill("#input", "Сколько паллет на складе?")
    pg.press("#input", "Enter")
    pg.wait_for_selector(".xpick")
    shot(pg, "chat-closed", look)
    assert "Codex" not in pg.inner_text(".xpick") and "Claude" in pg.inner_text(".xpick")
    page_text = pg.inner_text("#content") + pg.input_value("#input")
    assert "Сколько паллет на складе?" in page_text and "Эта модель вам не открыта" in pg.inner_text("body")
    assert not pg.errs, pg.errs


def test_profile_without_claude_picks_what_is_open(place, browser):                 # noqa: F811
    """Профилю открыты только Codex и Antigravity: в выборе — они, первый уже отмечен, чат открывается в два касания."""
    who = place.new("Мария", open=["codex", "antigravity"])
    pg = page(browser, place.url, LOOKS[0], (focus.COOKIE, who.cookie), "/?focus")
    pg.get_by_role("button", name="Новый чат в проекте").click()
    pg.wait_for_selector(".xpick")
    assert "Codex" in pg.inner_text(".xpick [data-ok]") and "Claude" not in pg.inner_text(".xpick")
    pg.click(".xpick [data-ok]")
    pg.wait_for_function("sessions.length === 1")
    assert "/bin/codex" in place.cmd() and not pg.errs, pg.errs


def test_demo_shows_the_screen(place, browser):                                     # noqa: F811
    """Демо панели отвечает на те же запросы примером: экран открывается и переключатели живые."""
    pg = page(browser, place.url, LOOKS[0], (webauth.COOKIE, place.owner), "/?demo")
    pg.evaluate("part('lab').then((m) => m.open())")
    pg.locator(".sheet button", has_text="Мария").click()
    row = pg.locator(".sheet button", has_text="Другие модели")
    row.click()
    pg.locator(".sheet button", has_text="Другие модели").locator("[aria-checked=true]").wait_for()
    assert not pg.errs, pg.errs


@pytest.mark.parametrize("look", LOOKS)
def test_reserve_card_says_subscriptions_come_first(place, browser, look):           # noqa: F811
    place.panel.pult.set_state(fallback_chain=["openrouter", "zai"])
    pg = page(browser, place.url, look, (webauth.COOKIE, place.owner))
    pg.wait_for_timeout(800)                                                      # пульт открыл свой первый экран
    pg.evaluate("goHome('integrations')")
    pg.locator("#fbBox .fb-row").first.wait_for()
    note = pg.get_by_text("В ваших чатах сначала — подписки: Codex, Claude.")
    assert note.count() == 1
    note.scroll_into_view_if_needed()
    shot(pg, "reserve", look)
    fits(pg)
    place.panel.lab.switch(False, 1)
    pg.evaluate("loadFallback()")
    pg.wait_for_function("!document.querySelector('#fbBox').innerText.includes('сначала — подписки')")
    assert not pg.errs, pg.errs
