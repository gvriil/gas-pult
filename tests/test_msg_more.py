"""Меню «⋯» у сообщения (web/js/msgact.js: more, docOf, toDoc; GAS-122 PR3g): на виду «Копировать», остальное в
одном меню; пункты по ролям те же, что были значками; «В документ» — файл Markdown без записи на сервер, где
скачивание не работает — копия текста с честным уведомлением. Под Node, разбор страницы и Playwright (390 и 1366)."""

import json
import os
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
JS = WEB / "js/msgact.js"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")

DRIVER = """
import { moreItems, docOf, toDoc, slug } from %(url)s;
const toasts = [], copied = [], clicks = [];
globalThis.toast = (t) => toasts.push(t);
globalThis.copyText = async (t, msg) => { copied.push([t, msg]); return true; };
globalThis.part = async () => ({ remember() {}, again() {} });
Object.defineProperty(globalThis, "navigator", { value: { userAgent: "Mozilla" }, configurable: true });
globalThis.URL.createObjectURL = () => "blob:x";
globalThis.URL.revokeObjectURL = () => {};
globalThis.document = { body: { append() {} },
  createElement: () => ({ click() { clicks.push(this.download); }, remove() {} }) };
const labels = (ctx, meta) => { globalThis.meta = meta; return moreItems(ctx).map((x) => (x.sep ? "—" : x.label)); };
const base = { text: "Позвонить поставщику", role: "assistant", ts: "2026-12-20 10:00", i: 5, w: "@1",
  s: { id: "@1", title: "Магазин" }, last: false, viewer: false, field: {} };
const out = {};
out.owner = labels(base, { role: "owner", space: "" });
out.ownerLast = labels({ ...base, last: true }, { role: "owner", space: "" });
out.ownerMine = labels({ ...base, role: "user" }, { role: "owner", space: "" });
out.space = labels({ ...base, role: "user" }, { role: "member", space: "demo-1" });
out.member = labels(base, { role: "member", space: "" });
out.viewer = labels({ ...base, viewer: true }, { role: "viewer", space: "" });
out.chatv = labels({ ...base, chatv: true, i: undefined, w: undefined }, { role: "owner", space: "" });
out.empty = labels({ ...base, text: "  " }, { role: "owner", space: "" });
const d = docOf("## Итог дня\\n\\nПродали **12** штук", { role: "assistant", ts: "2026-12-20 10:00", chat: "Магазин" });
out.doc = d; out.slug = [slug("Привет, мир!"), slug("???"), slug("a".repeat(80)).length];
await toDoc({ ...base, text: "Итог" }, { copyOnly: false });
out.download = [clicks.at(-1), toasts.at(-1)];
await toDoc({ ...base, text: "Итог" }, { copyOnly: true });
out.copy = [copied.at(-1)[0].startsWith("# Итог"), copied.at(-1)[1]];
await toDoc({ ...base, text: "" }, {});
out.emptyDoc = toasts.at(-1);
console.log(JSON.stringify(out));
"""


def run():
    code = DRIVER % {"url": json.dumps(JS.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@needs_node
def test_menu_items_by_role_and_place():
    o = run()
    reply, pin, doc = "Ответить на это", "Закрепить или открепить", "В документ"
    assert o["owner"] == [reply, pin, "—", "В задачу", "В напоминание…", "—", doc]
    assert o["ownerLast"][-1] == "Ответить ещё раз" and o["owner"].count("Ответить ещё раз") == 0
    assert "Запомнить это" in o["ownerMine"] and "Запомнить это" not in o["owner"]   # «запомнить» — своё сообщение
    assert o["space"] == [reply, pin, "—", "В напоминание…", "Запомнить это", "—", doc]
    assert o["member"] == [reply, pin, "—", doc]                                    # ни доски, ни napomni
    assert o["viewer"] == [doc]                                                     # наблюдателю — только читать
    assert o["chatv"] == ["В задачу", "В напоминание…", "—", doc]                   # завершённый чат: без поля ввода
    assert o["empty"] == []                                                         # нет текста — нет пунктов


@needs_node
def test_document_text_name_and_fallbacks():
    o = run()
    assert o["doc"]["body"] == ("# Итог дня\n\n> ответ агента · 2026-12-20 10:00 · чат «Магазин»\n\n"
                                "## Итог дня\n\nПродали **12** штук\n")
    assert o["doc"]["name"] == "итог-дня-2026-12-20.md"
    assert o["slug"] == ["привет-мир", "сообщение", 40]
    assert o["download"][0].endswith("-2026-12-20.md") and o["download"][1].startswith("Документ сохранён")
    assert o["copy"] == [True, "Скачивание здесь не работает — документ скопирован: вставьте его в заметки или файл"]
    assert o["emptyDoc"] == "В сообщении нет текста"


def test_page_has_one_more_button_and_no_row_of_icons():
    html = (WEB / "index.html").read_text(encoding="utf-8") + _SIMPLE
    assert 'class="icon-btn sm mmore" data-mmore="1" aria-haspopup="menu"' in html
    assert ".icon-btn.sm.mmore { width: 44px; height: 44px; min-width: 44px;" in html      # зона нажатия 44 px
    for old in ("data-mpin", "data-mquote", "data-magain", "data-mtask", "data-mrem"):
        assert old not in html, old                                                      # значки ушли в меню
    assert html.count("${mMoreBtn()}") >= 6
    assert 'popMenu(anchor, items, { key: "msg" })' in (WEB / "js/msgact.js").read_text(encoding="utf-8")


def run_browser(width):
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
            pg.wait_for_function("current && view === 'session' && document.querySelectorAll('.msg .mmore').length > 0")
            out = {"icons": pg.evaluate("[...document.querySelectorAll('.msg.ai .acts button, .msg.ai .macts button')]"
                                        ".map((x) => x.className.replace('icon-btn sm ', '').trim())")}
            box = pg.evaluate("(() => { const r = document.querySelector('.msg .mmore').getBoundingClientRect();"
                              " return [Math.round(r.width), Math.round(r.height)]; })()")
            out["box"] = box
            pg.evaluate("document.querySelector('.msg .mmore').click()")
            pg.wait_for_selector(".pop [role=menuitem]")
            out["menu"] = pg.evaluate("[...document.querySelectorAll('.pop [role=menuitem]')]"
                                      ".map((x) => x.textContent.trim())")
            out["errs"] = errs
            b.close()
            return out
    finally:
        srv.shutdown()


@pytest.mark.parametrize("width", [390, 1366])
def test_demo_shows_copy_and_one_more_button_and_menu_opens(width):
    pytest.importorskip("playwright.sync_api")
    o = run_browser(width)
    assert "mmore" in o["icons"] and "mcopy" in o["icons"]
    assert not (set(o["icons"]) & {"mquote", "mpin", "mtask", "mrem", "magain"})
    assert o["box"] == [44, 44] and o["errs"] == []
    assert any("Ответить на это" in x for x in o["menu"]) and any("В документ" in x for x in o["menu"])
