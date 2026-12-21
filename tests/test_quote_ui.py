"""«Ответить на это» (web/js/msgact.js; GAS-122 PR3e): цитата сообщения — в поле ввода, уже набранное остаётся выше;
длинное режется; пустое — понятный отказ. Под Node с заглушкой поля; кнопка и обработчик — разбором страницы."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
JS = WEB / "js/msgact.js"

DRIVER = """
import { quoteOf, withQuote, reply, QUOTE_MAX } from %(url)s;
const toasts = [];
globalThis.toast = (t) => toasts.push(t); globalThis.grow = () => { globalThis.grown = true; };
const field = (v) => ({ value: v, focused: false, sel: null, focus() { this.focused = true; },
  setSelectionRange(a, b) { this.sel = [a, b]; } });
const out = {};
out.q1 = quoteOf("Привет\\n\\nКак дела?"); out.empty = quoteOf("  \\n "); out.nul = quoteOf(null);
out.long = quoteOf("я".repeat(QUOTE_MAX + 50)); out.crlf = quoteOf("a\\r\\nb");
out.w1 = withQuote("", "Привет"); out.w2 = withQuote("Мой ответ   \\n", "Привет"); out.w3 = withQuote("текст", "");
const f = field("Сначала так"); reply(f, "Цитата");
out.value = f.value; out.focused = f.focused; out.sel = f.sel; out.grown = !!globalThis.grown;
const g = field("оставить"); reply(g, "  "); out.unchanged = g.value; out.toast = toasts.at(-1);
reply(null, "x");                                                   // нет поля — молча ничего
console.log(JSON.stringify(out));
"""


def run():
    code = DRIVER % {"url": json.dumps(JS.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_quote_text_rules():
    o = run()
    assert o["q1"] == "> Привет\n>\n> Как дела?" and o["empty"] == "" and o["nul"] == ""
    assert o["long"].endswith("…") and o["long"].startswith("> я") and len(o["long"]) <= 603 and o["crlf"] == "> a\n> b"
    assert o["w1"] == "> Привет\n\n" and o["w2"] == "Мой ответ\n\n> Привет\n\n" and o["w3"] == "текст"


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_reply_puts_quote_after_typed_text_and_focuses_field():
    o = run()
    assert o["value"] == "Сначала так\n\n> Цитата\n\n" and o["focused"] is True and o["grown"] is True
    assert o["sel"] == [len("Сначала так\n\n> Цитата\n\n")] * 2
    assert o["unchanged"] == "оставить" and o["toast"] == "В сообщении нет текста"


def test_button_exists_for_writers_and_not_for_viewer_or_link_and_click_replies():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'meta?.role === "viewer" || FOCUS ? "" : `<button type="button" class="icon-btn sm mquote"' in html
    assert 'data-mquote="1" aria-label="${esc(LT("msg.quote", "Ответить на это сообщение"))}"' in html
    assert 'm.reply(SIM.on ? $("sInput") : $("input"), t)' in html          # и в простом режиме, и в обычном
    assert html.count("${mQuoteBtn()}") >= 4                                 # свои и ответы агента, обычный и простой
