"""Единая карточка подключения (владелец 19.12: «в один-два шага, понятно, со ссылками где взять»): js/connectcard.js —
ошибка по-человечески, шаги с настоящей ссылкой, статус, согласие одной строкой с галочкой над главной кнопкой.
Проверяем в node на заглушке DOM; поставщика по ключу и OpenRouter (js/profile.js) — по тексту страницы."""
# ruff: noqa: E501  (в HARNESS и проверках — JavaScript)
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="нужен node")

HARNESS = """
const els = {};
const el = (id) => (els[id] ||= { id, hidden: false, disabled: false, checked: false, textContent: "", _l: {},
  addEventListener(t, f) { (this._l[t] ||= []).push(f); } });
globalThis.document = { head: { insertAdjacentHTML() {} }, getElementById: el };
globalThis.ic = () => ""; globalThis.esc = (x) => String(x);
let given = %s;
globalThis.part = async () => ({ consentLine: async () => ({ check: "Принимаю: аккаунт и правила сервиса — на мне", points: [], given }) });
const C = await import(%s);
"""


def run(body: str, given: list | None = None):
    code = HARNESS % (json.dumps(given or []), json.dumps((WEB / "js/connectcard.js").as_uri())) + body
    r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_errors_are_human():
    got = run("""console.log(JSON.stringify([
  C.human("HTTP 401 Unauthorized: invalid api key"), C.human("402 insufficient balance"), C.human("429 rate limit"),
  C.human("Connection timed out"), C.human("Ключ неверной длины — проверьте"),
  C.human("Traceback (most recent call last): File \\"/home/x/y.py\\", line 3"), C.human(""), C.human("OSError: [Errno 2] /usr/bin/claude")]));""")
    assert got[0].startswith("Ключ не подошёл") and got[1].startswith("На счёте") and got[2].startswith("Поставщик просит подождать")
    assert got[3].startswith("Не получилось связаться")
    assert got[4] == "Ключ неверной длины — проверьте"                         # понятный русский текст сервера — как есть
    for bad in (got[5], got[6], got[7]):                                        # строки программ — общей фразой
        assert bad.startswith("Не получилось подключить") and "/home" not in bad and "Errno" not in bad


@needs_node
def test_steps_have_a_real_link_and_status_chips():
    got = run("""console.log(JSON.stringify({ s: C.steps([{ text: "Создайте ключ", link: { url: "https://example.test/keys", label: "Где взять ключ" } }, "Вставьте ключ"]),
  on: C.status("on"), off: C.status("off"), err: C.status("err"), none: C.status("x") }));""")
    assert '<a class="btn ghost sm" href="https://example.test/keys" target="_blank" rel="noopener">' in got["s"]
    assert got["s"].count("<li>") == 2 and "Где взять ключ" in got["s"]
    assert "подключено" in got["on"] and "не подключено" in got["off"] and "ошибка" in got["err"] and got["none"] == ""


@needs_node
def test_consent_line_blocks_the_main_button_until_checked():
    got = run("""const btn = el("btn"); el("agRow").hidden = true; let filled = false;     // в разметке строка скрыта сразу
const a = await C.wireAgree("key:zai", btn, { id: "ag", ready: () => filled });
const out = { row: el("agRow").hidden, text: el("agT").textContent, start: btn.disabled };
filled = true; a.sync(); out.filled_no_check = btn.disabled;
el("ag").checked = true; a.sync(); out.checked = btn.disabled; out.ok = a.ok();
console.log(JSON.stringify(out));""")
    assert got == {"row": False, "text": "Принимаю: аккаунт и правила сервиса — на мне", "start": True,
                   "filled_no_check": True, "checked": False, "ok": True}     # поле заполнено, но без галочки — нельзя


@needs_node
def test_already_agreed_means_no_line_and_active_button():
    got = run("""const btn = el("btn"); el("agRow").hidden = true; const a = await C.wireAgree("key:zai", btn, { id: "ag", ready: () => true });
console.log(JSON.stringify({ hidden: el("agRow").hidden, disabled: btn.disabled, ok: a.ok(), given: a.given }));""", given=["key:zai"])
    assert got == {"hidden": True, "disabled": False, "ok": True, "given": True}


def test_provider_form_uses_the_card_one_main_button():
    js = (WEB / "js/profile.js").read_text(encoding="utf-8")
    assert 'import * as connectCard from "./connectcard.js"' in js
    assert "connectCard.steps(how)" in js and "connectCard.human(" in js and "connectCard.agreeRow(" in js
    assert 'link: p.key_url ? { url: p.key_url, label: "Где взять ключ" }' in js        # ссылка на страницу поставщика
    assert 'await (await part("connections")).agree(item)' in js                         # согласие записывается как у листа
    assert js.count('<button class="btn cc-main"') == 2 and 'class="btn" id="profStart0"' not in js   # одна главная на вариант
    cn = (WEB / "js/connections.js").read_text(encoding="utf-8")
    assert "export async function agree(it)" in cn and "export async function consentLine()" in cn
