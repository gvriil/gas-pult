"""Терминал v2, часть 2 (владелец 30.11): вкладки терминала — каждая своё окно tmux «ubuntu-shell[-N]»; скрыть —
только флаг (окно работает), «Завершить» — только окна терминала, не сессии. Права — владелец и код подтверждения."""

from pathlib import Path

import pytest

from gas_pult import access, desktop

TTY = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "tty.js").read_text(encoding="utf-8")


class FakeTmux:
    session = "main"

    def __init__(self, wins):
        self.wins, self.calls = wins, []

    def windows(self):
        return [dict(w) for w in self.wins]

    def run(self, *a):
        self.calls.append(a)
        if a[0] == "new-window":
            wid = f"@{len(self.wins) + 10}"
            self.wins.append({"id": wid, "name": a[a.index("-n") + 1], "cmd": "bash"})
            return wid + "\n"
        return ""


def wins():
    return [{"id": "@1", "name": "gas-pult", "cmd": "claude"},
            {"id": "@2", "name": "ubuntu-shell", "cmd": "bash"},
            {"id": "@3", "name": "ubuntu-shell-3", "cmd": "codex"},
            {"id": "@4", "name": "ubuntu-shell-x", "cmd": "bash"}]


def test_list_only_shell_windows_in_order():
    tabs = desktop.shell_list(FakeTmux(wins()), hidden=["@3"])
    assert [(t["id"], t["n"], t["busy"], t["hidden"]) for t in tabs] == [("@2", 1, False, False), ("@3", 3, True, True)]


def test_new_takes_first_free_number():
    t = FakeTmux(wins())
    desktop.shell_new(t)
    assert t.wins[-1]["name"] == "ubuntu-shell-2"                     # 1 и 3 заняты — берём 2
    assert ("-c", str(Path.home()), "bash -l") == t.calls[-1][-3:]


def test_end_only_terminal_windows():
    t = FakeTmux(wins())
    assert desktop.shell_end(t, "@3") is True and t.calls[-1] == ("kill-window", "-t", "@3")
    for wid in ("@1", "@4", "@nope"):                                   # сессию и чужое окно так не закрыть
        with pytest.raises(LookupError):
            desktop.shell_end(t, wid)


def test_rights_and_ui():
    assert {"/api/shell/list", "/api/shell/new", "/api/shell/hide", "/api/shell/end"} <= access.OWNER_ONLY
    assert {"/api/shell/new", "/api/shell/end"} <= access.CONFIRM
    assert 'api("/api/shell/hide", { id, on })' in TTY and 'confirmDanger("Завершить вкладку?' in TTY
    assert "SHELL_RE.test(d.name" in TTY                                # вкладки — только у окон терминала сервера
