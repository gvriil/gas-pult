"""Смена модели амбассадором в пространстве (panel/spaces.py): журнал Claude переводится в формат нового поставщика,
чтобы шлюз не ответил 422/400 (как в test_provider_switch_matrix). Пульт в папку журналов пространства не пишет —
журнал кладёт пользователь пространства (space_login.write_journal)."""

import json
import subprocess

import pytest

from gas_pult import space_login, tenants, transcripts
from gas_pult.panel.spaces import SpacesPart

SID = "11111111-2222-3333-4444-555555555555"
PATH = "/srv/x/proj"


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "config/claude"
    d = transcripts.project_dir(PATH, h)
    d.mkdir(parents=True)
    rows = [{"type": "user", "sessionId": SID, "message": {"role": "user", "content": "привет"}},
            {"type": "assistant", "sessionId": SID, "message": {"role": "assistant", "model": "m", "content": [
                {"type": "tool_use", "id": "toolu_01abc", "name": "Read", "input": {}},
                {"type": "tool_addition", "tools": []}]}}]
    (d / f"{SID}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return h


def test_claude_journal_converted_for_gateway_and_written_as_tenant(home, monkeypatch, capsys):
    got = []
    monkeypatch.setattr(space_login, "write_journal",
                        lambda slug, tm, dst, text: (got.append((slug, dst, text)), dst.write_text(text)))
    monkeypatch.setattr(tenants, "tmux_of", lambda slug: object())
    new = SpacesPart._space_handoff(object(), "demo", {"path": PATH}, SID, home, "openrouter")
    (slug, dst, text), = got
    assert slug == "demo" and new == dst.stem and new != SID and "tool_addition" not in text
    assert "tool_addition" in (dst.parent / f"{SID}.jsonl").read_text()          # оригинал цел


def test_nothing_to_change_or_write_failure_keeps_old_conversation(home, monkeypatch):
    monkeypatch.setattr(tenants, "tmux_of", lambda slug: object())
    monkeypatch.setattr(space_login, "write_journal", lambda *a, **k: pytest.fail("писать нечего"))
    one = SpacesPart._space_handoff(object(), "demo", {"path": PATH}, SID, home, "claude")
    assert one == SID   # подписке журнал понятен

    def boom(*a, **k):
        raise subprocess.SubprocessError("tmux")
    monkeypatch.setattr(space_login, "write_journal", boom)
    kept = SpacesPart._space_handoff(object(), "demo", {"path": PATH}, SID, home, "zai")
    assert kept == SID                                  # не вышло — прежний журнал
