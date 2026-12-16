"""Настройки пульта (``state.json``) пишут бот и панель одновременно (16.12): ничего не теряется."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import gas_pult
from gas_pult.botparts.windows import WindowsPart

KEEP = {"window_models": {f"@{i}": "opus" for i in range(60)}, "fallback_chain": ["openrouter", "zai"],
        "pad": "я" * 4000}


def pult(f: Path) -> WindowsPart:
    p = WindowsPart.__new__(WindowsPart)
    p.cfg, p.state_file, p.lock = SimpleNamespace(voice=""), f, threading.Lock()
    return p


def test_two_processes_lose_nothing(tmp_path):
    f = tmp_path / "state.json"
    f.write_text(json.dumps(KEEP), encoding="utf-8")
    code = ("import sys, threading; from pathlib import Path; from types import SimpleNamespace\n"
            "from gas_pult.botparts.windows import WindowsPart\n"
            "p = WindowsPart.__new__(WindowsPart)\n"
            "p.cfg, p.state_file, p.lock = SimpleNamespace(voice=''), Path(sys.argv[1]), threading.Lock()\n"
            "for i in range(150): p.set_state(**{sys.argv[2]: i})")
    env = {**os.environ, "PYTHONPATH": str(Path(gas_pult.__file__).parents[1])}
    ps = [subprocess.Popen([sys.executable, "-c", code, str(f), who], env=env) for who in ("bot", "panel")]
    me, torn = pult(f), 0
    while any(p.poll() is None for p in ps):
        torn += me.state().get("fallback_chain") != KEEP["fallback_chain"]
    assert [p.returncode for p in ps] == [0, 0] and torn == 0
    end = me.state()
    assert {k: end[k] for k in KEEP} == KEEP and end["bot"] == end["panel"] == 149
    assert f.stat().st_mode & 0o777 == 0o600


def test_broken_file_is_kept_aside(tmp_path, capsys):
    f = tmp_path / "state.json"
    f.write_text('{"fallback_chain": ["zai"', encoding="utf-8")
    p = pult(f)
    p.set_state(active="@1")
    assert p.state()["active"] == "@1" and "не читается" in capsys.readouterr().out
    assert [x.read_text(encoding="utf-8") for x in tmp_path.glob("state.json.bad-*")] == ['{"fallback_chain": ["zai"']


def test_first_write_creates_private_file(tmp_path):
    p = pult(tmp_path / "data" / "state.json")
    p.set_state(active="@2")
    assert p.state()["active"] == "@2" and not list((tmp_path / "data").glob("*.bad-*"))
