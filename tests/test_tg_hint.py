"""Подсказка «ответы в телефон» гостю (владелец 19.12: «без системных вопросов»). После первого ответа помощника лист
«Получать ответы помощника в телефон?» больше не всплывает: под ответом — тихая строка с крестиком; закрыли или нажали —
не возвращается; подключение — по нажатию и в «Уведомления чата». Логика — js/invite.js (проверяем в node на заглушке DOM)."""
# ruff: noqa: E501  (в строке HARNESS — JavaScript)
import json
import shutil
import subprocess
from pathlib import Path

import pytest

_JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js"
MOVED = "".join((_JS / f"{n}.js").read_text(encoding="utf-8")   # вынесено из ядра
                for n in ("spaceviews", "tourrun", "focusviews", "connviews", "voicecards", "accountviews",
                          "setupviews"))

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "src/gas_pult/web/js/invite.js"
HTML = (ROOT / "src/gas_pult/web/index.html").read_text(encoding="utf-8") + MOVED + (_JS / "simple.js").read_text(encoding="utf-8")
NODE = shutil.which("node")

HARNESS = """
const kv = new Map(), sheets = [], dock = { kids: [], insertBefore(el) { this.kids.push(el); el.remove = () => { this.kids = this.kids.filter((k) => k !== el); }; },
  firstChild: null };
const mk = () => { const parts = {}; return { className: "", set innerHTML(v) { this._h = v; }, get innerHTML() { return this._h; },
  querySelector(sel) { return (parts[sel] ||= {}); } }; };
globalThis.document = { head: { insertAdjacentHTML() {} }, createElement: mk,
  querySelector: (sel) => dock.kids.find((k) => (" " + k.className + " ").includes(" " + sel.slice(1) + " ")) || null };
globalThis.store = (k, v) => (v === undefined ? kv.get(k) ?? null : kv.set(k, v));
globalThis.ic = () => ""; globalThis.$ = (id) => (id === "dock" ? dock : null); globalThis.hv = (x) => x; globalThis.LL = (a, b) => b;
globalThis.esc = (x) => x; globalThis.sChip = () => ""; globalThis.linkTelegram = () => {};
globalThis.sSheet = (...a) => { sheets.push(a[1]); return {}; };
const m = await import(%s);
"""


def run(body: str):
    code = HARNESS % json.dumps(JS.as_uri()) + body
    r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


needs_node = pytest.mark.skipif(not NODE, reason="нужен node")


@needs_node
def test_no_sheet_after_first_answer_but_a_quiet_line():
    out = run("m.tgOffer(); console.log(JSON.stringify({ sheets: sheets.length, bars: dock.kids.length, "
              "cls: dock.kids[0]?.className, set: kv.get('tgOffer') ?? null }));")
    assert out == {"sheets": 0, "bars": 1, "cls": "gapbar tg-offer quiet sm", "set": None}     # листа нет, строка есть


@needs_node
def test_line_is_shown_once_and_stays_closed_after_the_cross():
    out = run("""m.tgOffer(); m.tgOffer();                                   // повторный вызов — не вторая строка
const twice = dock.kids.length;
dock.kids[0].querySelector("[data-tg-hide]").onclick();                         // крестик
m.tgOffer(); m.tgOffer();                                                       // следующие ответы — не возвращается
console.log(JSON.stringify({ twice, after: dock.kids.length, set: kv.get("tgOffer"), sheets: sheets.length }));""")
    assert out == {"twice": 1, "after": 0, "set": "1", "sheets": 0}


@needs_node
def test_tap_opens_connect_sheet_once_and_hides_the_line():
    out = run("""m.tgOffer(); dock.kids[0].querySelector("[data-tg-open]").onclick();
m.tgOffer();
console.log(JSON.stringify({ sheets, bars: dock.kids.length, set: kv.get("tgOffer") }));""")
    assert out["sheets"] == ["Получать ответы помощника в телефон?"] and out["bars"] == 0 and out["set"] == "1"


def test_core_and_notification_menu_wiring():
    assert 'part("invite").then((m) => m.tgOffer())' in HTML                       # ядро зовёт подсказку, не лист
    assert "export function tgConnect" in JS.read_text(encoding="utf-8")
    assert 'isGuest() ? [{ label: "Получать ответы в Telegram"' in HTML              # пункт в «Уведомления чата»
    assert "m.tgConnect()" in HTML
