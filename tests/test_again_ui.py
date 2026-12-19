"""«Ответить ещё раз» (web/js/again.js; GAS-122 PR3c/3d): без внешних действий — сразу в чат; с ними — выбор: жёстко
(режим «Только текст», инструментов нет) или мягко (запрет в тексте, гарантировать пульт не может); агент без разбора
журнала — отказ. Под Node с заглушками ядра панели."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/again.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")

DRIVER = """
import { again, warning, ASK } from %(url)s;
const calls = [], asks = [], toasts = [], sheets = [], inputs = [];
let CHECK;
globalThis.api = async (p, b) => {
  calls.push([p.split("?")[0], b || null]); return p.startsWith("/api/retry/check") ? CHECK : { ok: 1 };
};
globalThis.sheet = (title, items, close) => sheets.push({ title, items, close });
globalThis.openSession = async (id) => { inputs.push("open " + id); };
globalThis.$ = () => globalThis.BOX; globalThis.BOX = { value: "" };
globalThis.grow = () => {}; globalThis.sendText = async () => { inputs.push("sent " + BOX.value); };
globalThis.toast = (t) => toasts.push(t);
globalThis.refresh = async () => {};
const s = { id: "@7" };
const out = {};
CHECK = { supported: true, prompt: "Разошли отчёт", external: [], files: [] };
await again(s);
out.cleanCalls = calls.map((c) => c[0]); out.cleanText = calls.at(-1)[1].text;
calls.length = 0;
CHECK = { supported: true, prompt: "Разошли отчёт", external: ["Выполняет команду: git push"],
  files: ["Правит файл a.md"] };
await again(s);
const sh = sheets.at(-1);
out.sheetTitle = sh.title; out.sheetLabels = sh.items.map((x) => x.label || x.info); out.sheetInfo = sh.items[0].sub;
out.sentBefore = calls.filter((c) => c[0] === "/api/send").length;
await sh.items[2].run();                                    // мягко
out.soft = calls.filter((c) => c[0] === "/api/send").map((c) => c[1].text);
calls.length = 0;
await sh.items[1].run();                                    // жёстко
out.hardCalls = calls.map((c) => [c[0], c[1]]); out.hardInputs = inputs;
CHECK = { supported: false, external: [], files: [], prompt: "" };
await again(s); out.unsupported = toasts.at(-1);
out.warn = warning({ external: ["А"], files: [] }); out.warnEmpty = warning({});
out.ask = ASK("Привет");
console.log(JSON.stringify(out));
"""


def run():
    code = DRIVER % {"url": json.dumps(JS.as_uri())}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_clean_turn_repeats_at_once_with_the_guard_text():
    o = run()
    assert o["cleanCalls"] == ["/api/retry/check", "/api/send"]
    text = o["cleanText"]
    assert "Разошли отчёт" in text and "НЕ повторяй" in text and "только ответ текстом" in text


def test_external_actions_offer_hard_text_only_and_honest_soft_choice():
    o = run()
    assert o["sheetTitle"] == "Повторить ответ?" and o["sentBefore"] == 0                  # без выбора ничего не уходит
    assert "git push" in o["sheetInfo"] and "Правит файл a.md" in o["sheetInfo"]
    assert o["sheetLabels"][1].startswith("Только текстом") and o["sheetLabels"][2].startswith("Попросить не повторять")
    assert len(o["soft"]) == 1 and "НЕ повторяй" in o["soft"][0]                           # мягко: запрет в тексте


def test_hard_choice_switches_chat_to_text_only_then_asks_with_tools_off():
    o = run()
    assert o["hardCalls"][0] == ["/api/chat/mode", {"w": "@7", "mode": "text_only"}]
    assert any(x.startswith("open @7") for x in o["hardInputs"])
    sent = next(x for x in o["hardInputs"] if x.startswith("sent"))
    assert "Инструменты сейчас выключены" in sent and "НЕ повторяй" not in sent


def test_unsupported_agent_and_helpers():
    o = run()
    assert "недоступно" in o["unsupported"] and o["warn"] == "Уже сделано вовне:\n• А" and o["warnEmpty"] == ""
    assert o["ask"].startswith("Ответь ещё раз на моё последнее сообщение: «Привет»")
