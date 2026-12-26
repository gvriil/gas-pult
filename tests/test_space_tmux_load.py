"""Нагрузка sudo tmux по пространствам (26.12: ≈440 вызовов в минуту): список окон пространства держится втрое дольше
обычного, «сессия есть» помнится 10 с; у владельца (без sudo) всё по-прежнему."""
import subprocess
import time

from gas_pult.tmux import Tmux


class Spy:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(" ".join(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")


def space_tmux(slug="x"):
    return Tmux("main", socket=f"/tmp/{slug}-{time.monotonic()}.sock", user="pult_t_x", home="/h", tmux="/usr/bin/tmux")


def test_space_windows_cached_three_times_longer(monkeypatch):
    spy = Spy()
    monkeypatch.setattr(subprocess, "run", spy)
    monkeypatch.setattr(Tmux, "ttl", 2.0)
    tm = space_tmux()
    tm.windows()
    key = tm._key()
    Tmux._WINS[key] = (time.monotonic() - 4.0, [])          # 4 с назад: у владельца устарело бы, у пространства — нет
    n = len(spy.calls)
    tm.windows()
    assert len(spy.calls) == n
    Tmux._WINS[key] = (time.monotonic() - 7.0, [])
    tm.windows()
    assert len(spy.calls) == n + 1


def test_owner_windows_ttl_unchanged(monkeypatch):
    spy = Spy()
    monkeypatch.setattr(subprocess, "run", spy)
    monkeypatch.setattr(Tmux, "ttl", 2.0)
    tm = Tmux("main")
    tm.windows()
    Tmux._WINS[tm._key()] = (time.monotonic() - 4.0, [])
    n = len(spy.calls)
    tm.windows()
    assert len(spy.calls) == n + 1


def test_has_session_not_repeated_within_10s(monkeypatch):
    spy = Spy()
    monkeypatch.setattr(subprocess, "run", spy)
    tm = space_tmux()
    tm.ensure_session()
    tm.ensure_session()
    tm.ensure_session()
    assert sum(1 for c in spy.calls if "has-session" in c) == 1
