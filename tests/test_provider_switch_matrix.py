"""Смена поставщика в любую сторону (14.12): журнал приводится к формату того, кто продолжит разговор.
Образцы — по настоящим журналам: Kimi через OpenRouter пишет id «functions.Read:0», Anthropic отвечает 400."""

import json
import uuid

import pytest

from gas_pult import transcripts

KIMI_ID = "functions.Read:0"


def journal(tmp_path, monkeypatch, *, kimi=False, service=False):
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    path, sid = str(tmp_path / "shop"), str(uuid.uuid4())
    d = transcripts.project_dir(path)
    d.mkdir(parents=True)
    tid = KIMI_ID if kimi else "toolu_01abc"
    content = [{"type": "tool_use", "id": tid, "name": "Read", "input": {}}]
    if service:
        content.append({"type": "tool_addition", "tools": []})
    rows = [{"type": "user", "sessionId": sid, "message": {"role": "user", "content": "привет"}},
            {"type": "assistant", "sessionId": sid, "message": {"role": "assistant", "model": "m", "content": content}},
            {"type": "user", "sessionId": sid, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tid, "content": "ок"}]}}]
    (d / f"{sid}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path, sid


def blocks(path, sid):
    f = transcripts.current(path, None, sid)
    return [b for line in f.read_text().splitlines() for b in (json.loads(line)["message"].get("content") or [])
            if isinstance(b, dict)]


@pytest.mark.parametrize("target", ["claude", "openrouter", "zai", "deepseek", "fcc"])
def test_foreign_tool_ids_are_fixed_for_every_target(tmp_path, monkeypatch, target):
    path, sid = journal(tmp_path, monkeypatch, kimi=True)
    new = transcripts.handoff_copy(path, sid, None, target)
    assert new and new != sid
    use, res = [b for b in blocks(path, new) if b["type"] in ("tool_use", "tool_result")]
    assert transcripts.TOOL_ID.match(use["id"]) and use["id"] == res["tool_use_id"]   # пара осталась связанной
    assert KIMI_ID in transcripts.current(path, None, sid).read_text()                # оригинал не тронут


def test_service_blocks_dropped_only_for_gateways(tmp_path, monkeypatch):
    path, sid = journal(tmp_path, monkeypatch, service=True)
    assert transcripts.handoff_copy(path, sid, None, "claude") == ""     # подписке они понятны — копия не нужна
    new = transcripts.handoff_copy(path, sid, None, "openrouter")
    assert new and not any(b["type"] == "tool_addition" for b in blocks(path, new))


def test_clean_journal_is_not_copied(tmp_path, monkeypatch):
    path, sid = journal(tmp_path, monkeypatch)
    assert all(transcripts.handoff_copy(path, sid, None, t) == "" for t in ("claude", "openrouter", "zai"))


def test_safe_tool_id_is_stable():
    assert transcripts.safe_tool_id("toolu_01X-y_z") == "toolu_01X-y_z"
    a, b = transcripts.safe_tool_id("functions.Read:0"), transcripts.safe_tool_id("functions.Read:1")
    assert a == transcripts.safe_tool_id("functions.Read:0") and a != b
