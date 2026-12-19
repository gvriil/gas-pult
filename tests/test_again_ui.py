"""«Ответить ещё раз» (web/js/again.js; GAS-122 PR3c): без внешних действий — сразу в чат; с ними — окно подтверждения
с перечнем и честной фразой «гарантировать пульт пока не может»; агент без разбора журнала — отказ. Под Node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/again.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")

DRIVER = """
import { again, warning, ASK } from %(url)s;
const calls = [], asks = [], toasts = [];
let CHECK;
globalThis.api = async (p, b) => {
  calls.push([p.split("?")[0], b || null]); return p.startsWith("/api/retry/check") ? CHECK : { ok: 1 };
};
globalThis.confirmDanger = (text, go, opt) => { asks.push([text, opt]); globalThis.GO = go; };
globalThis.toast = (t) => toasts.push(t);
globalThis.refresh = async () => {};
const s = { id: "@7" };
const out = {};
CHECK = { supported: true, prompt: "Разошли отчёт", external: [], files: [] };
await again(s);
out.cleanCalls = calls.map((c) => c[0]); out.cleanAsks = asks.length; out.cleanText = calls.at(-1)[1].text;
calls.length = 0;
CHECK = { supported: true, prompt: "Разошли отчёт", external: ["Выполняет команду: git push"],
  files: ["Правит файл a.md"] };
await again(s);
out.askText = asks[0][0]; out.askOpt = asks[0][1]; out.sentBeforeYes = calls.filter((c) => c[0] === "/api/send").length;
await globalThis.GO();
out.sentAfterYes = calls.filter((c) => c[0] === "/api/send").length;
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
    assert o["cleanCalls"] == ["/api/retry/check", "/api/send"] and o["cleanAsks"] == 0
    text = o["cleanText"]
    assert "Разошли отчёт" in text and "НЕ повторяй" in text and "только ответ текстом" in text


def test_external_actions_need_confirmation_and_say_honestly_what_is_not_guaranteed():
    o = run()
    assert "git push" in o["askText"] and "Правит файл a.md" in o["askText"]
    assert "гарантировать это пульт пока не может" in o["askText"]
    assert o["askOpt"]["yes"] == "Повторить только ответ" and o["sentBeforeYes"] == 0 and o["sentAfterYes"] == 1


def test_unsupported_agent_and_helpers():
    o = run()
    assert "недоступно" in o["unsupported"] and o["warn"] == "Уже сделано вовне:\n• А" and o["warnEmpty"] == ""
    assert o["ask"].startswith("Ответь ещё раз на моё последнее сообщение: «Привет»")
