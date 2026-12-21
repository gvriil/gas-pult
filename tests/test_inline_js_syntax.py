"""Встроенный скрипт index.html и части js/ разбираются без ошибок (узел `node --check`): опечатка в правке не должна
доходить до «страница вечно „загружаю…“» — такое случилось 21.12 при правке входа по коду."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "src" / "gas_pult" / "web"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")


def _check(tmp_path, name, code):
    f = tmp_path / name
    f.write_text(code, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, f"{name}: {r.stderr[:400]}"


def test_inline_scripts_of_index_parse(tmp_path):
    html = (WEB / "index.html").read_text(encoding="utf-8")
    n = 0
    for m in re.finditer(r"<script(?![^>]*\bsrc=)([^>]*)>(.*?)</script>", html, re.S):
        if "application/json" in m.group(1):
            continue
        _check(tmp_path, f"inline{n}.mjs", m.group(2))
        n += 1
    assert n >= 1


def test_js_parts_parse(tmp_path):
    for p in sorted((WEB / "js").glob("*.js")):
        _check(tmp_path, p.name.replace(".js", ".mjs"), p.read_text(encoding="utf-8"))
