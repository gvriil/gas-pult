"""Единый выбор модели в пространстве (владелец 19.12): логотипы, группы «Подписки» → «OpenRouter и другие ключи», у
поставщика — модель и усилие (где оно есть); открытый чат — перезапуск с выбранным, новый — в черновик."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
CLAUDE_E = ["auto", "low", "medium", "high", "xhigh", "max"]
DATA = {"profile": "claude", "model": "", "effort": "", "profiles": [
    {"id": "claude", "title": "Claude", "group": "subscription", "efforts": CLAUDE_E,
     "models": [{"alias": m, "name": m.capitalize(), "sub": ""} for m in ("opus", "sonnet", "haiku")]},
    {"id": "antigravity", "title": "Gemini", "group": "subscription", "efforts": ["low", "medium", "high"],
     "models": [{"alias": "", "name": "Авто", "sub": "модель по умолчанию Antigravity"}]},
    {"id": "openrouter", "title": "OpenRouter", "group": "api", "efforts": [],
     "models": [{"alias": "", "name": "Авто", "sub": ""}, {"alias": "deepseek/x", "name": "deepseek/x", "sub": ""}]}]}
PATCH = """(data) => { meta.space = { slug: 's', ready: true, level: 'ambassador' };
  window.__calls = []; const old = api;
  api = (path, body, ...r) => path.startsWith('/api/space/models') ? Promise.resolve(data)
    : path === '/api/space/model' ? (window.__calls.push(body), Promise.resolve({ id: sessions[0].id }))
    : old(path, body, ...r); }"""


def page(pw, base, w, h, theme=""):
    br = pw.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
    pg = br.new_page(viewport={"width": w, "height": h})
    pg.goto(f"{base}/index.html?demo&dev{theme}")
    pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
    pg.wait_for_timeout(500)
    pg.evaluate(PATCH, DATA)
    return br, pg


@pytest.mark.parametrize(("w", "h"), [(390, 844), (1440, 900)])
def test_e2e_groups_logos_efforts_and_apply(w, h):
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            br, pg = page(pw, f"http://127.0.0.1:{srv.server_address[1]}", w, h)
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.evaluate("part('picker').then((m) => m.open({ id: sessions[0].id, space: 's', profile: 'claude', "
                        "model: 'Opus 5.5' }))")
            pg.wait_for_selector(".mpick .mp-prov")
            heads = [x.lower() for x in pg.locator(".mpick .mp-body > .mp-h").all_inner_texts()]
            assert heads == ["подписки", "openrouter и другие ключи"], heads                # сначала подписки
            titles = [t.strip().split("\n")[0] for t in pg.locator(".mpick .mp-ph").all_inner_texts()]
            assert titles == ["Claude", "Gemini", "OpenRouter"], titles
            assert pg.locator(".mpick .mp-ph .brand-ic").count() == 3                   # у каждого поставщика логотип
            assert pg.locator(".mpick .mp-eff").count() == len(CLAUDE_E)                # усилие — у выбранного Claude
            pg.locator(".mpick .mp-it[data-p=openrouter][data-m='deepseek/x']").click()
            assert pg.locator(".mpick .mp-eff").count() == 0                            # у OpenRouter усилия нет
            pg.locator(".mpick .mp-it[data-p=antigravity]").click()
            assert pg.locator(".mpick .mp-eff").count() == 3                            # у Gemini — свои
            pg.locator(".mpick .mp-it[data-p=claude][data-m=opus]").click()
            pg.locator(".mpick .mp-eff[data-e=high]").click()
            assert "Claude · Opus · высокое" in pg.inner_text("#spOk")
            pg.click("#spOk")
            pg.wait_for_function("window.__calls.length === 1")
            assert pg.evaluate("window.__calls[0]") == {"w": pg.evaluate("sessions[0].id"), "profile": "claude",
                                                        "model": "opus", "effort": "high"}
            # новый чат: выбор уходит в черновик вместе с усилием
            pg.evaluate("newChat()")
            pg.wait_for_function("DRAFT")
            pg.evaluate("part('picker').then((m) => m.open(null))")
            pg.wait_for_selector(".mpick .mp-prov")
            pg.locator(".mpick .mp-it[data-p=claude][data-m=sonnet]").click()
            pg.locator(".mpick .mp-eff[data-e=low]").click()
            pg.click("#spOk")
            pg.wait_for_function("DRAFT.profile === 'claude' && DRAFT.model === 'sonnet' && DRAFT.effort === 'low'")
            assert not errs, errs
            br.close()
    finally:
        srv.shutdown()
