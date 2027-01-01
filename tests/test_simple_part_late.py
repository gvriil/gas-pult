"""Часть страницы опоздала или не пришла (#1390): ответ агента, «Не отправилось» и листы всё равно на месте.

Части js/*.js грузятся отдельно от страницы: связь рвётся, панель перезапускается при выкладке. Ядро зовёт функцию
части только после ``part("имя")`` или там, где часть уже показана.
"""

import contextlib
import re
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
CORE = "\n".join(re.findall(r"<script>(.*?)</script>", (WEB / "index.html").read_text(encoding="utf-8"), re.S))
NAME = r"[A-Za-z_$][\w$]*"


def unguarded(core: str, parts: dict[str, str]) -> list[str]:
    """Строки ядра, где функция части вызвана без ожидания этой части."""
    own = set(re.findall(rf"(?:\b(?:function|const|let)\s+|\bwindow\.)({NAME})", core))
    bad = []
    for part, js in parts.items():
        given = ",".join(re.findall(r"Object\.assign\(window, \{([^}]*)\}", js)).split(",")  # что часть отдаёт странице
        names = {n.split(":")[0].strip() for n in given} - own - {""}
        if not names:
            continue
        call = re.compile(rf"(?<![\w$.\"'#`-])(?:{'|'.join(map(re.escape, sorted(names)))})(?=\s*[(),;])")
        block = ""                                             # функция или оператор верхнего уровня до этой строки
        for line in core.splitlines():
            block = (block if line[:1] in ("", " ", "}", ")", "]") else "") + line
            code = re.sub(r"(^|\s)//.*", "", line)
            shown = re.search(r"\bSIM\.on\b|\bMIC_SIMPLE\b|\bsimpleGo\(\)", code)  # простой вид открыт — часть здесь
            if call.search(code) and not shown and f'part("{part}")' not in block:
                bad.append(f"{part}.js: {code.strip()[:160]}")
    return bad


def test_core_waits_for_the_part_before_calling_it():
    parts = {f.stem: f.read_text(encoding="utf-8") for f in sorted((WEB / "js").glob("*.js"))}
    assert not unguarded(CORE, parts)
    js = {"x": "Object.assign(window, { xOpen, xRow });"}
    assert unguarded("function a() {\n  xOpen();\n}", js) and unguarded("const b = () => go().then(xOpen);", js)
    assert not unguarded('function a() {\n  part("x").then(() => xOpen());\n}', js)


@pytest.fixture
def web():
    """Страница демо и задержки частей: ``how["simple"] = 1.2`` — опоздала на 1,2 с, ``None`` — сервер не отдал."""
    how: dict[str, float | None] = {}

    class Slow(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            name = self.path.partition("/js/")[2].partition(".js")[0]
            with contextlib.suppress(ConnectionError):
                if name in how and how[name] is None:
                    return self.send_error(503)
                time.sleep(how.get(name) or 0)
                super().do_GET()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Slow, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield how, f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev&noscroll"
    srv.shutdown()


@pytest.fixture
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    errs = []
    with sync_api.sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 390, "height": 844})
        pg.on("pageerror", lambda e: errs.append(str(e)))
        yield pg
        br.close()
    assert not errs, errs


REFUSE = """() => { const f = window.demoApi, no = () => Promise.reject(new Error("отказ сервера"));
  window.__refuse = true; window.demoApi = (p, b) => (p === "/api/send" && __refuse ? no() : f(p, b)); }"""
ANSWER = """() => { hist.push({ i: 901, role: "assistant", text: "НОВЫЙ ОТВЕТ АГЕНТА", ts: "2026-12-31 10:00" });
  renderChat(true); }"""


def send(pg, text: str):
    pg.fill("#input", text)
    pg.click("#send")


def test_e2e_chat_works_without_the_simple_view(web, page):
    how, url = web
    how["simple"] = None
    page.goto(f"{url}&open=@3")
    page.wait_for_selector("#content .msg", timeout=10000)
    page.wait_for_function("() => !!window.demoApi")
    page.evaluate(ANSWER)
    assert "НОВЫЙ ОТВЕТ АГЕНТА" in page.inner_text("#content")
    page.evaluate(REFUSE)
    send(page, "проверка отправки")
    page.wait_for_selector(".send-err", timeout=5000)
    assert "Не отправилось: отказ сервера" in page.inner_text(".send-err")
    assert page.input_value("#input") == "проверка отправки"                     # текст вернулся в поле
    page.evaluate("() => { __refuse = false; sSheet('settings', 'Лист', '<p>тело листа</p>'); }")
    assert "тело листа" in page.inner_text(".s-sheet")
    page.click(".s-sheet [data-close]")
    page.click(".send-err .se-retry")
    page.wait_for_function("() => !document.querySelector('.send-err') && !document.getElementById('input').value")


def test_e2e_refused_message_is_told_even_without_its_card(web, page):
    how, url = web
    how["cards"] = None
    page.goto(f"{url}&open=@3")
    page.wait_for_selector("#content .msg", timeout=10000)
    page.wait_for_function("() => !!window.demoApi")
    page.evaluate(REFUSE)
    send(page, "проверка отправки")
    page.wait_for_selector(".toast .toast-undo", timeout=8000)                   # после трёх попыток загрузить карточку
    assert "Не отправилось: отказ сервера" in page.inner_text(".toast")
    page.evaluate("() => { __refuse = false; }")
    page.click(".toast .toast-undo")
    page.wait_for_function("() => !document.getElementById('input').value")


@pytest.mark.parametrize("late", ["simple", "demo"])
def test_e2e_simple_view_waits_for_its_part(web, page, late):
    how, url = web
    how[late] = 1.2
    page.goto(f"{url}&simple=1&open=@2&ask=command")
    page.wait_for_selector(".s-ask [data-askread]", timeout=10000)
    assert page.locator("#sFeed .msg").count() >= 3
