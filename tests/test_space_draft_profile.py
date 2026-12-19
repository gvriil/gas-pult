"""Новый чат в пространстве (Н2, 19.12): выбор поставщика и агента из реестра пространства не сбрасывается в «по
умолчанию», чип показывает выбранное, /api/new уходит с ``profile`` и ``model``; по умолчанию — первый разрешённый
профиль реестра, а не пустой (пустой — Claude, его отклонит проверка платных моделей).

Браузер: Playwright на статических файлах панели (демо), в страницу подставлен ответ ``/api/executors`` пространства."""

import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gas_pult import executors

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
FOUND = [{"id": "openrouter", "title": "OpenRouter",
          "models": [{"alias": "", "name": "Авто", "sub": ""},
                     {"alias": "deepseek/x", "name": "deepseek/x", "sub": ""}]},
         {"id": "antigravity", "title": "Gemini", "models": [{"alias": "", "name": "Авто", "sub": ""}]}]


def test_registry_of_space_lists_only_what_is_given():
    reg = executors.space_registry(FOUND)
    assert [x["id"] for x in reg["providers"]] == ["openrouter"]
    assert [x["id"] for x in reg["executors"]] == ["claude", "antigravity"]
    assert all(x["usable"] for x in reg["executors"])


def test_e2e_space_draft_picks_agent_and_sends_it():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    reg = json.dumps(executors.space_registry(FOUND))
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 1440, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.wait_for_timeout(500)
            pg.evaluate("""(reg) => { meta.space = { slug: 's', ready: true }; const old = api; window.__sent = [];
                api = (path, body, ...r) => path === '/api/executors' ? Promise.resolve(JSON.parse(reg))
                  : path === '/api/new' || path === '/api/project/session'
                    ? (window.__sent.push({ ...body, path }), Promise.resolve({ id: sessions[0].id, name: 'x' }))
                  : old(path, body, ...r); }""", reg)
            pg.evaluate("newChat()")
            pg.wait_for_function("DRAFT && DRAFT.profile === 'openrouter'")               # по умолчанию — не пустой
            pg.evaluate("pickProfile((pid, model) => { DRAFT.profile = pid; DRAFT.model = model || ''; "
                        "paintDraft(); }, undefined, { all: true })")
            pg.wait_for_selector(".xpick")
            pg.locator(".xpick .xp-it", has_text="Antigravity").first.click()
            pg.click(".xpick [data-ok]")
            pg.wait_for_timeout(300)
            assert pg.evaluate("DRAFT.profile") == "antigravity"                           # выбор не сбросило
            chip = pg.inner_text("#draftBar")
            assert "Antigravity" in chip or "Gemini" in chip         # чип показывает выбранное
            pg.evaluate("DRAFT.place = false")                       # демо-владелец: без «куда отправить»
            pg.fill("#input", "привет")
            pg.evaluate("import('/js/newchat.js').then((m) => m.send())")
            pg.wait_for_function("window.__sent.length > 0")
            sent = pg.evaluate("window.__sent[0]")                                  # новый чат — в проект или без
            assert sent["profile"] == "antigravity" and "model" in sent and not errs, (sent, errs)
            b.close()
    finally:
        srv.shutdown()
