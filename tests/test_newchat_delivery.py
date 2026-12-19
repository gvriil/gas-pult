"""Execute delivery regressions against the browser module with deterministic fake windows."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/newchat.js"


@pytest.mark.parametrize("case", ["appears_later", "user_navigated", "timeout_and_retry"])
def test_draft_pins_first_message_to_created_window(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is needed to exercise the JavaScript draft orchestration")
    text = MODULE.read_text()
    start = text.index("export async function waitForDraftWindow")
    end = text.index("// Интеграции открытого чата", start)
    functions = text[start:end].replace("export async function", "async function")
    script = """
import assert from "node:assert/strict";
let DRAFT = {proj:"sandbox"};
const original = DRAFT, input = {value:"42"}, sendButton = {};
const $ = id => id === "input" ? input : sendButton;
const projOf = () => ({name:"Sandbox"});
const isClaude = () => true;
const store = () => {};
const renderFiles = () => {};
const grow = () => {};
const notes = [];
const toast = t => notes.push(t);
const sendError = e => notes.push(e.message);       // строка ошибки у поля — как прежняя плашка для этой проверки
const clearSendError = () => {};
let files = [], sessions = [], current, calls = 0, polls = 0;
const sent = [];
const api = async path => {
  assert.equal(path, "/api/project/session");
  calls++;
  return {id:"@new"};
};
const refresh = async () => {
  polls++;
  if (which === "user_navigated") DRAFT = {};
  if (which === "appears_later" && polls === 3) sessions = [{id:"@new"}];
};
const openSession = async id => { current = id; DRAFT = null; };
const sendText = async () => sent.push([current, input.value]);
const setTimeout = fn => fn();
""" + functions + """
await send();
assert.equal(calls, 1);
if (which === "appears_later") assert.deepEqual(sent, [["@new","42"]]);
if (which === "user_navigated") assert.deepEqual(sent, []);
if (which === "timeout_and_retry") {
  assert.deepEqual(sent, []);
  assert.equal(DRAFT, original);
  assert.equal(input.value,"42");
  assert(notes.some(n => n.includes("ещё не готово")));
  sessions = [{id:"@new"}];
  await send();
  assert.equal(calls, 1);
  assert.deepEqual(sent, [["@new","42"]]);
}
"""
    result = subprocess.run(
        [node, "--input-type=module"], input=f"const which = {json.dumps(case)};\n{script}",
        capture_output=True, text=True, timeout=6, check=False,
    )
    assert result.returncode == 0, result.stderr
