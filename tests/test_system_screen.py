"""Экран «Система» (решение 0012, п. 5.4): статус агента по полям сессии; «работает» — только при свежих изменениях."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from webtext import read_page

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
JS = (WEB / "js" / "system.js").read_text(encoding="utf-8")
HTML = read_page(WEB / "index.html")

NOW = 1_000_000
CASES = [
    ({"status": "stopped"}, "off"),
    ({"status": "idle", "sleep": True}, "sleep"),
    ({"status": "dialog", "changed": NOW - 4000}, "ask"),
    ({"status": "busy", "no_balance": True, "changed": NOW}, "err"),
    ({"status": "idle", "retry_at": NOW + 600}, "ext"),
    ({"status": "busy", "changed": NOW - 30}, "run"),
    ({"status": "busy", "changed": NOW - 600}, "stall"),       # занят, но 10 минут без изменений — не «работает»
    ({"status": "busy"}, "stall"),                              # времени нет — «работает» не говорим
    ({"status": "idle", "changed": NOW - 60}, "free"),
]


@pytest.mark.skipif(not shutil.which("node"), reason="нет node")
def test_kind_of(tmp_path):
    mod = tmp_path / "system.mjs"
    mod.write_text(JS, encoding="utf-8")
    run = f"""globalThis.document = {{ createElement: () => ({{}}), head: {{ append() {{}} }} }};
const m = await import({json.dumps(mod.as_uri())});
console.log(JSON.stringify({json.dumps([c for c, _ in CASES])}.map((s) => m.kindOf(s, {NOW}))));"""
    out = subprocess.run(["node", "--input-type=module", "-e", run], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [k for _, k in CASES]


def test_honest_source_and_nav():
    assert "не по событиям агента" in JS                       # честная пометка: статус не из хуков
    assert 'id="navSys"' in HTML and 'part("system")' in HTML
    assert '$("navSys").hidden = meta?.role !== "owner" || FOCUS' in HTML   # только владельцу, не по фокус-ссылке
