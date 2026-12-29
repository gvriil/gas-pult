"""19.12, владелец: «не должно быть отличие в меню выбора моделей — унифицировано у всех». Один лист для владельца и
пространства: те же группы («Подписки», затем «OpenRouter и другие ключи»), логотипы, модель и усилие в одном листе и
одна кнопка «Выбрать» — применение только по ней."""
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
SPACE = {"profile": "claude", "model": "opus", "profiles": [
    {"id": "claude", "title": "Claude", "group": "subscription", "efforts": ["auto", "low", "high"],
     "models": [{"alias": "opus", "name": "Opus", "sub": ""}, {"alias": "haiku", "name": "Haiku", "sub": ""}]},
    {"id": "openrouter", "title": "OpenRouter", "group": "api", "efforts": [],
     "models": [{"alias": "", "name": "Авто", "sub": ""}, {"alias": "x/y", "name": "x/y", "sub": ""}]}]}


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def shape(pg):
    return pg.evaluate("""() => { const q = (s) => document.querySelectorAll('.mpick ' + s).length;
      const heads = [...document.querySelectorAll('.mpick .mp-h')].map((x) => x.textContent);
      return { groups: heads.filter((t) => /Подписки|OpenRouter/i.test(t)), provs: q('.mp-prov'), models: q('[data-m]'),
               efforts: q('.mp-eff'), ok: /^Выбрать: /.test(document.querySelector('#spOk').textContent) } }""")


def test_e2e_same_sheet_for_owner_and_space():
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 390, "height": 844})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@1&noscroll")
            pg.wait_for_selector("#content .msg")
            mock = ("window.__calls = []; const __api = api; window.api = async (u, b) =>"
                    " ['/api/model', '/api/restart', '/api/space/model'].includes(u)"
                    " ? (__calls.push([u, b]), { id: b.w })"
                    " : u.startsWith('/api/space/models') ? " + json.dumps(SPACE) +
                    " : __api(u, b); cur().profile = 'claude'; 0")
            pg.evaluate(mock)
            pg.evaluate("ACTIONS.models()")                                       # владелец
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            owner = shape(pg)
            assert owner["groups"] and owner["groups"][0] == "Подписки" and owner["ok"] and owner["provs"] >= 1
            assert owner["efforts"] >= 1 and not pg.evaluate("__calls.length")        # по касанию ничего не применяется
            pg.locator("#spBody [data-p='zai'][data-m]").first.click()            # другой поставщик — тот же «Выбрать»
            pg.locator("#spOk").click()
            pg.wait_for_function("__calls.length === 1", timeout=5000)
            url, body = pg.evaluate("__calls[0]")
            assert url == "/api/restart" and body["profile"] == "zai" and body["keep"] is True and "handoff" not in body
            pg.evaluate("ACTIONS.models()")
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            pg.locator(".mpick [data-close]").click()
            pg.evaluate("meta.space = { level: 'ambassador' }; cur().space = 'demo'; ACTIONS.models()")   # пространство
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            space = shape(pg)
            assert space["groups"] == ["Подписки", "OpenRouter и другие ключи"]
            assert space["ok"] and space["efforts"] >= 1
            assert owner["groups"][0] == space["groups"][0] and owner["ok"] == space["ok"]    # тот же лист
            assert not errs, errs
            br.close()
    finally:
        srv.shutdown()


def test_e2e_participant_sees_what_can_be_connected():
    """Штаб 19.12: у участника нет «Другой поставщик…» — показать то, что ему доступно («Подключить ключ OpenRouter»);
    нечего подключать — пункта нет. Пространство (амбассадор) и владелец."""
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 390, "height": 844})
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@1&noscroll")
            pg.wait_for_selector("#content .msg")
            mock = ("const __api = api; window.api = async (u, b) => u.startsWith('/api/space/models') ? "
                    + json.dumps(SPACE) + " : __api(u, b); meta.space = { level: 'ambassador' }; cur().space = 'demo';"
                    " meta.profiles = (meta.profiles || []).filter((x) => x.id !== 'openrouter')"
                    ".concat([{ id: 'openrouter', title: 'OpenRouter', needs_key: true, key: null }]); 0")
            pg.evaluate(mock)
            pg.evaluate("ACTIONS.models()")
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            assert pg.locator("#mpConnect").count() == 0                # OpenRouter уже в листе — подключать нечего
            pg.locator(".mpick [data-close]").click()
            pg.evaluate("meta.profiles.find((x) => x.id === 'openrouter').id = 'deepseek';"
                        " meta.profiles.find((x) => x.id === 'deepseek').title = 'DeepSeek'; ACTIONS.models()")
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            assert "Подключить ключ" in pg.inner_text("#mpConnect")     # доступное — видно
            pg.locator(".mpick [data-close]").click()
            pg.evaluate("meta.profiles.forEach((x) => { x.key = 'sk-…xyz'; }); ACTIONS.models()")
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            assert pg.locator("#mpConnect").count() == 0                # всё подключено — пункта нет
            br.close()
    finally:
        srv.shutdown()


def test_e2e_chip_says_switching_until_the_window_is_back():
    """После «Выбрать» чип у поля не показывает прежнюю модель, пока окно перезапускается (штаб 19.12)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 1440, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@1&noscroll")
            pg.wait_for_selector("#content .msg")
            pg.evaluate("const __api = api; window.api = (u, b) =>"
                        " u === '/api/model' ? new Promise(() => {}) : __api(u, b); cur().profile = 'claude'; 0")
            pg.evaluate("ACTIONS.models()")
            pg.wait_for_selector(".mpick #spBody [data-m='sonnet']", timeout=5000)
            pg.locator("#spBody [data-p='claude'][data-m='sonnet']").click()
            pg.locator("#spOk").click()
            pg.wait_for_function("document.querySelector('#modeChip').textContent.includes('Переключаю')", timeout=5000)
            assert "Sonnet" in pg.inner_text("#modeChip")
            assert not errs, errs
            br.close()
    finally:
        srv.shutdown()


def test_e2e_connect_comes_from_the_space_answer_not_from_meta():
    """Участнику пространства ``meta.profiles`` пуст: подключаемое — из ответа ``/api/space/models`` (штаб 19.12)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    answer = {**SPACE, "connect": [{"id": "zai", "title": "Z.ai", "needs_key": True, "key": None, "key_url": ""}]}
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 390, "height": 844})
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@1&noscroll")
            pg.wait_for_selector("#content .msg")
            pg.evaluate("const __api = api; window.api = async (u, b) => u.startsWith('/api/space/models') ? "
                        + json.dumps(answer) + " : __api(u, b); 0")
            pg.evaluate("meta.profiles = []; meta.space = { level: 'ambassador' }; cur().space = 'demo';")
            pg.evaluate("ACTIONS.models()")
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            assert "Подключить ключ Z.ai" in pg.inner_text("#mpConnect")
            br.close()
    finally:
        srv.shutdown()


GEM = {"profile": "antigravity", "model": "google/gemini-4-neon-medium", "effort": "medium", "profiles": [
    {"id": "antigravity", "title": "Gemini", "group": "subscription", "efforts": ["low", "medium", "high"],
     "models": [{"alias": "gemini-4-neon-high", "name": "Gemini Neon", "sub": "", "effort": "high",
                 "efforts": ["low", "medium", "high"],
                 "variants": {"low": "gemini-4-neon-low", "medium": "gemini-4-neon-medium",
                              "high": "gemini-4-neon-high"}},
                {"alias": "gemini-4-carbon-high", "name": "Gemini Carbon", "sub": "", "effort": "high",
                 "efforts": ["medium", "high"], "variants": {"medium": "gemini-4-carbon-medium",
                                                              "high": "gemini-4-carbon-high"}}]}]}


def test_e2e_sheet_opens_with_the_current_model_and_effort_in_both_modes():
    """Штаб 19.12: лист показывал «Высокое», а чат работал на medium — «Выбрать» молча сменил бы усилие. Теперь лист
    открывается с моделью и усилием окна: пространство (Gemini) и владелец (Claude)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            pg = br.new_page(viewport={"width": 1440, "height": 900})
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@1&noscroll")
            pg.wait_for_selector("#content .msg")
            pg.evaluate("cur().effort = 'medium'; cur().profile = 'claude'; 0")
            pg.evaluate("ACTIONS.models()")                                              # владелец, Claude
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            assert pg.inner_text("#spOk").strip() == "Выбрать: Claude · Opus · обычное"
            pg.locator(".mpick [data-close]").click()
            pg.evaluate("const __api = api; window.api = async (u, b) => u.startsWith('/api/space/models') ? "
                        + json.dumps(GEM) + " : __api(u, b); 0")
            pg.evaluate("meta.space = { level: 'ambassador' }; cur().space = 'demo';")
            pg.evaluate("ACTIONS.models()")                                              # пространство, Gemini
            pg.wait_for_selector(".mpick #spBody [data-m]", timeout=5000)
            assert pg.inner_text("#spOk").strip() == "Выбрать: Gemini · Gemini Neon · обычное"
            assert pg.get_attribute("#spBody [data-e='medium']", "aria-checked") == "true"
            br.close()
    finally:
        srv.shutdown()


def test_e2e_chip_is_short_on_a_phone():
    """На 390 px чип был 107 px, видно «Gem…»: короткое имя без поставщика и скобок, усилие сокращённо."""
    sync_api = pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            br = p.chromium.launch()
            for width, want in ((390, "Neon · обыч."), (1440, "Gemini · Gemini Neon (Medium) · обычное")):
                pg = br.new_page(viewport={"width": width, "height": 844})
                pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&open=@1&noscroll")
                pg.wait_for_selector("#content .msg")
                pg.evaluate("const s = cur(); s.harness = 'antigravity'; s.profile = 'antigravity';"
                            " s.model = 'Gemini Neon (Medium)'; s.effort = 'medium'; paintTools(s); 0")
                assert pg.inner_text("#modeChip").strip() == want, (width, pg.inner_text("#modeChip"))
                fit = pg.evaluate("(() => { const e = document.querySelector('#modeChip span');"
                                  " return [e.scrollWidth, e.clientWidth]; })()")
                assert fit[0] <= fit[1], (width, fit)                         # видно целиком, не «Neo…»
                pg.close()
            br.close()
    finally:
        srv.shutdown()
