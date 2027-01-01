"""T680 (UX-обзор 1.88.5): при сбое сети блок «Подключения», «Задачи», «Мессенджер» не исчезают молча и не выдают
сырой текст ошибки — человеческая фраза и «Повторить»."""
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


def test_failures_have_retry_and_no_raw_text():
    core = (WEB / "index.html").read_text(encoding="utf-8")
    hub = (WEB / "js" / "hub.js").read_text(encoding="utf-8")
    health = (WEB / "js" / "connhealth.js").read_text(encoding="utf-8")
    assert "function toast(text, ms = 2600, act)" in core
    assert '"Задачи не загрузились: " + er.message' not in core and "openTasks" in core
    assert "data-ch-retry" in health and '() => { box.innerHTML = ""; }' not in health
    assert 'toast(tr("hub.title", "Мессенджер") + ": " + e.message' not in hub
    assert hub.count("feedFail(err)") == 2 and "data-feedretry" in hub
    assert "run: open" in hub


def test_hub_action_then_failed_reload_tells_why_and_retries_only_the_list():
    hub = (WEB / "js" / "hub.js").read_text(encoding="utf-8")
    post = hub[hub.index("async function post("):hub.index("function close()")]
    assert post.index("if (loadErr) return listFail();") < post.index("paint();")        # старый список не рисуем молча
    reload = hub[hub.index("async function reloadList()"):hub.index("async function post(")]
    assert "api(" not in reload and "post(" not in reload                                # действие второй раз не уходит
    assert "run: reloadList" in reload and "errText(loadErr" in reload
    for f in ("connhealth.js", "tasks.js"):
        assert "нет связи с пультом" not in (WEB / "js" / f).read_text(encoding="utf-8"), f


@pytest.mark.skipif(not shutil.which("chromium") and not os.environ.get("GAS_PULT_CHROME")
                    and not Path.home().joinpath(".cache/ms-playwright").exists(), reason="нет браузера")
def test_e2e_toast_retry_and_health_block_on_network_failure():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=os.environ.get("GAS_PULT_CHROME") or None)
            pg = b.new_page(viewport={"width": 390, "height": 800})
            pg.goto(base + "?demo&dev")
            pg.wait_for_function("typeof meta !== 'undefined' && meta && sessions.length > 0")
            pg.evaluate("() => { window.__n = 0; toast('Не открылось', 9000, { run: () => { window.__n++; } }); }")
            pg.click(".toast .toast-undo")
            assert pg.evaluate("window.__n") == 1 and pg.locator(".toast").count() == 0
            pg.evaluate("""async () => {
                const box = document.createElement("div"); box.id = "hbx"; document.body.append(box);
                const real = window.api; window.__real = real;
                window.api = () => Promise.reject(Object.assign(new Error("x"), { net: true }));
                const m = await part("connhealth"); await m.section(box);
            }""")
            assert "Повторить" in pg.inner_text("#hbx"), pg.inner_text("#hbx")
            assert "Нет связи" in pg.inner_text("#hbx")                       # обрыв сети
            pg.evaluate("""async () => {
                window.api = () => Promise.reject(new Error("HTTP 500"));
                await (await part("connhealth")).section(document.getElementById("hbx"));
            }""")
            txt = pg.inner_text("#hbx")
            assert "Повторить" in txt and "Нет связи" not in txt and "HTTP" not in txt, txt
            pg.evaluate("() => { window.api = window.__real; }")
            pg.evaluate("part('hub').then((m) => m.open())")
            pg.wait_for_selector(".hub-list")
            pg.evaluate("""() => {      // действие проходит, а перечитать список не выходит
                const bg = document.querySelector(".hub-list").closest(".hub-bg");
                bg.insertAdjacentHTML("beforeend",
                    '<input id="hubName" value="Тест"><button id="mk" data-create="human">+</button>');
                window.api = (path, body) => body ? Promise.resolve({ id: "x" })
                    : Promise.reject(Object.assign(new Error("x"), { net: true }));
            }""")
            pg.click("#mk")
            pg.wait_for_selector(".toast .toast-undo")
            note = pg.inner_text(".toast")
            assert note.startswith("Действие выполнено, но список не обновился. Нет связи"), note
            b.close()
    finally:
        srv.shutdown()
