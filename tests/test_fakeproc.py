"""Сторож поддельного claude (tests/fakeproc.py): тест убит — не остаётся ни скрипта, ни bash, ни tmux (штаб 29.12)."""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("tmux"), reason="нужен tmux")
TESTS = Path(__file__).resolve().parent

CHILD = """
import subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from fakeproc import guard
d = tempfile.mkdtemp(prefix=sys.argv[2], dir=tempfile.gettempdir())
fake = Path(d) / "claude"
fake.write_text("#!/usr/bin/env bash\\nwhile true; do sleep 1; done\\n")
guard(fake)
fake.chmod(0o755)
sock = d + "/s"
subprocess.run(["tmux", "-S", sock, "new-session", "-d", "-s", "main", f"{fake}; exec /bin/bash"], check=True)
print(sock, flush=True)
time.sleep(600)
""".replace("import subprocess, sys, tempfile", "import subprocess, sys, tempfile, time")


def alive(sock):
    return subprocess.run(["tmux", "-S", sock, "list-sessions"], capture_output=True).returncode == 0


def run_child(prefix):
    p = subprocess.Popen([sys.executable, "-c", CHILD, str(TESTS), prefix], stdout=subprocess.PIPE, text=True)
    sock = p.stdout.readline().strip()
    assert sock and alive(sock)
    return p, sock


def wait_until(cond, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.5)
    return cond()


def test_killed_test_leaves_no_tmux_or_scripts():
    p, sock = run_child("gp-")
    try:
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
        assert wait_until(lambda: not alive(sock)), "сервер tmux жив после смерти теста"
        d = os.path.dirname(sock)
        assert wait_until(lambda: subprocess.run(["pgrep", "-f", d], capture_output=True).returncode != 0)
    finally:
        subprocess.run(["tmux", "-S", sock, "kill-server"], capture_output=True)
        shutil.rmtree(os.path.dirname(sock), ignore_errors=True)


def test_foreign_socket_is_not_touched():
    p, sock = run_child("other-")                  # сокет вне <tmp>/gp-* и <tmp>/pytest-of-* — как боевой tmux
    try:
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
        time.sleep(6)                              # сторож проверяет раз в 2 с — ему хватило бы времени
        assert alive(sock), "сторож закрыл чужой tmux"
    finally:
        subprocess.run(["tmux", "-S", sock, "kill-server"], capture_output=True)
        shutil.rmtree(os.path.dirname(sock), ignore_errors=True)


def test_guard_pattern_matches_only_test_dirs():
    from fakeproc import WATCHDOG
    tmp = tempfile.gettempdir()
    assert f"{tmp}/gp-*" in WATCHDOG and f"{tmp}/pytest-of-*" in WATCHDOG
    assert f"{tmp}/tmux-" not in WATCHDOG
