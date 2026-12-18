"""Сменили модель посреди ответа: новая заканчивает его сама — и после Codex с Antigravity (приёмка 17.12: Claude после
Codex получал всю историю и молчал, пока человек не написал)."""

from pathlib import Path

import pytest
from test_chatstats import put as put_rows
from test_gate import house as _house  # noqa: F401 — фикстура
from test_project_chats import call, server  # noqa: F401 — фикстура

from gas_pult import handoff
from gas_pult.conversation import Ref

SID = "019b2d1c-0000-7000-8000-000000000009"


@pytest.fixture
def chat(_house, monkeypatch):                                                    # noqa: F811
    """Чат Codex с перепиской; ``said`` — что пульт сказал новому агенту, ``busy`` — прежний отвечал."""
    p, base, wins, _, shop, _ = _house
    said, now = [], {"busy": True}
    monkeypatch.setattr(p, "_deliver_handoff", lambda wid, text, src="handoff": said.append((src, text)))
    monkeypatch.setattr(p.pult, "left_open", lambda w, keep=True: (now["busy"] and keep, ""))
    wins.wins[0].update(mark="codex", cmd="codex", harness="codex", profile="codex", sid=SID, path=str(shop))
    talks = p.pult.carry.talks.store
    put_rows(talks, talks.link(SID, [Ref(SID, "codex", str(shop))])[0][1], [
        {"role": "user", "text": "Сделай пять шагов", "ts": "2026-12-17 04:00", "model": ""}])
    tok = p.auth.issue(1)
    return lambda to: call(base, "/api/restart", {"w": "@1", "profile": to, "handoff": True}, tok), said, now


@pytest.mark.parametrize(("to", "src", "words"), [
    ("claude", "switch", "Закончи ответ"), ("antigravity", "handoff", "осталось без ответа — ответь на него сейчас")])
def test_next_model_finishes_the_reply(chat, to, src, words):
    switch, said, _ = chat
    code, d = switch(to)
    assert code == 200 and d["continued"] is True, d
    assert len(said) == 1 and said[0][0] == src and words in said[0][1]
    assert "не повтор" in said[0][1] and "готов продолжать" not in said[0][1]            # сделанное сначала проверит


def test_nothing_to_finish(chat):
    switch, said, now = chat
    now["busy"] = False
    code, d = switch("claude")
    assert code == 200 and "continued" not in d and said == []                      # ответ был — Claude ждёт человека


def test_new_model_does_not_mention_the_file():
    """Ответ новой модели человек видит: путь к файлу контекста и смену модели она в нём не упоминает."""
    for answer in (False, True):
        ask = handoff.prompt(Path("/srv/data/contexts/agent-1.md"), "Codex", answer=answer)
        assert ask.startswith(handoff.MARK) and "/srv/data/contexts/agent-1.md" in ask and handoff.QUIET in ask
