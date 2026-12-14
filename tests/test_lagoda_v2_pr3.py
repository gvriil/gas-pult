"""Тесты PR 3 («Лагода» v2): многооконный терминал с проектом/агентом, вкладки с agy и журналы агентов."""

import types
from pathlib import Path

from gas_pult import desktop, projects

TTY = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/tty.js").read_text(encoding="utf-8")


def test_shell_list_enriches_harness_project_and_chat_id():
    fake_tmux = types.SimpleNamespace(
        windows=lambda: [
            {"id": "@6", "name": "ubuntu-shell", "cmd": "agy", "harness": "antigravity", "path": "/tmp/p1"},
            {"id": "@9", "name": "ubuntu-shell-2", "cmd": "bash", "harness": "", "path": "/tmp/p2"},
            {"id": "@10", "name": "claude-1234", "cmd": "claude", "harness": "claude", "path": "/tmp/p1"},
        ],
    )
    tabs = desktop.shell_list(
        fake_tmux, hidden=["@9"], project_of=lambda w: "ГазПульт" if w["path"] == "/tmp/p1" else "",
    )
    assert len(tabs) == 2
    assert tabs[0]["id"] == "@6" and tabs[0]["harness"] == "antigravity"
    assert tabs[0]["project"] == "ГазПульт" and tabs[0]["chat_id"] == "@6" and tabs[0]["busy"] is True
    assert tabs[1]["id"] == "@9" and tabs[1]["hidden"] is True and "chat_id" not in tabs[1]


def test_tty_js_keeps_tabs_when_agent_runs_in_shell_and_offers_chat_switch():
    assert "d.is_shell_tab" in TTY and "SHELL_RE.test(d.name" in TTY
    assert 'id="ttyChat"' in TTY and "openSession(cid)" in TTY


def test_extra_agent_sessions_collects_non_claude_journals(tmp_path, monkeypatch):
    from gas_pult import harness

    f = tmp_path / "abc123.jsonl"
    f.write_text('{"type":"user","text":"hi"}\n', encoding="utf-8")

    class FakeH:
        title = "Codex"

        def latest(self, folder):
            return f if folder == str(tmp_path) else None

        def sid_of(self, journal):
            return journal.stem

        def preview(self, folder, sid=""):
            return "Разбор PR 3"

    monkeypatch.setitem(harness.HARNESSES, "codex", FakeH())
    items = projects.extra_agent_sessions([str(tmp_path)])
    assert any(x["harness"] == "codex" and x["id"] == "abc123" and x["title"] == "Разбор PR 3" for x in items)
