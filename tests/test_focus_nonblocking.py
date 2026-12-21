"""Фокус-ссылка не блокирует вход и не показывает гостю владельческое (штаб 21.12, T357).
1) согласие («Перед началом») читают дольше 4 секунд — экран «Нужна полная ссылка» не встаёт, после «Продолжить» ссылка
работает; 2) по фокус-ссылке адреса владельца отвечают отказом, а кнопок этих пунктов у гостя нет."""

import os
import re
from pathlib import Path

import pytest
from test_focus_auth import FX, call, open_link, server  # noqa: F401 — server: фикстура

WEB = Path(__file__).resolve().parent.parent / "src" / "gas_pult" / "web"


def test_owner_endpoints_refused_by_focus_cookie(server):  # noqa: F811
    s, base = server, server["base"]
    _, dev = open_link(s)
    for method_path in ("/api/space/connect", "/api/steps", "/api/notices", "/api/people", "/api/tasks"):
        code, _, _ = call(base, method_path, {} if method_path == "/api/space/connect" else None, dev, FX)
        assert code in (401, 403, 404, 405), (method_path, code)            # не 200: адреса владельца гостю закрыты


def test_no_owner_items_or_notices_for_focus_guest_in_source():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "if (!FOCUS) setTimeout(() => part(\"notices\")" in html           # по ссылке напоминаний не спрашиваем
    assert re.search(r'const dev = .*FOCUS && !\["owner", "admin"\]\.includes\(meta\?\.own_role\)', html)
    sheets = (WEB / "js" / "sheets.js").read_text(encoding="utf-8")
    assert 'meta?.role === "owner" && !FOCUS ? [{ label: "Подключиться"' in sheets
    assert "!meta" in (WEB / "js" / "notices.js").read_text(encoding="utf-8")   # страница ещё не вошла — не опрашиваем


def test_consent_longer_than_5s_then_continue_works(server):  # noqa: F811
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    s = server
    _code, d, _ = call(s["base"], "/api/focus/new", {"w": "@1", "base": s["base"]}, f"gp_session={s['tok']}")
    token = d["url"].split("#focus=")[1]
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
        pg = b.new_page(viewport={"width": 390, "height": 800})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{s['base']}/#focus={token}")
        pg.wait_for_function("document.body.innerText.includes('Перед началом')", timeout=15000)
        pg.wait_for_timeout(6000)                                              # читают согласие дольше 4 с
        text = pg.inner_text("body")
        assert "Нужна полная ссылка" not in text and "Войти по Face ID" not in text, text[:400]
        pg.locator("#pvBox input[type=checkbox], .pv-box input[type=checkbox]").first.check()   # галочка ПДн
        pg.get_by_role("button", name=re.compile("Продолжить")).click()
        pg.wait_for_function("typeof meta !== 'undefined' && meta && meta.focus", timeout=15000)
        assert "Нужна полная ссылка" not in pg.inner_text("body") and not errs, errs
        b.close()
