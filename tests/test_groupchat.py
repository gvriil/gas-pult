"""Бот в группе (groupchat.py): окна владельца недоступны, отвечает только включённой, чужой текст — не команда."""

import base64
import json
import re
import subprocess
from types import SimpleNamespace

import pytest

from gas_pult import bot, groupchat, tenants

GID, OWNER, ME = -100500, 1, {"id": 99, "username": "pult_bot"}


def msg(text, uid=2, **kw):
    return {"message": {"message_id": 7, "chat": {"id": GID, "type": "supergroup", "title": "Партнёры"},
                        "from": {"id": uid, "first_name": "Анна"}, "text": text, **kw}}


@pytest.fixture
def pult(tmp_path, monkeypatch):
    p = bot.Pult.__new__(bot.Pult)
    p.cfg = SimpleNamespace(owners=[OWNER], data=tmp_path)
    p.sent, p.calls = [], []
    p.send = lambda chat, text, wid=None, **kw: p.sent.append((chat, text, kw)) or {}

    class A:
        def __call__(self, method, **kw):
            p.calls.append((method, kw))
            return ME if method == "getMe" else {}

        redact = staticmethod(str)
    p.api = A()
    p.on_message = p.on_callback = lambda *a: pytest.fail("сообщение из группы дошло до окон владельца")
    monkeypatch.setattr(tenants, "enabled", lambda: True)
    monkeypatch.setattr(tenants, "slugs", lambda: ["infra"])
    monkeypatch.setattr(tenants, "ready", lambda s: True)
    p.asked = []
    monkeypatch.setattr(groupchat, "ask", lambda slug, text, sid="": p.asked.append((slug, text, sid)) or
                        ("ответ", "11111111-2222-3333-4444-555555555555"))
    return p


def test_owner_in_group_never_reaches_his_windows(pult):
    for u in (msg("перезапусти сервер", OWNER), msg("/menu", OWNER), msg("🆕 Новая", OWNER),
              {"callback_query": {"id": "1", "data": "off:5", "from": {"id": OWNER}, "message": msg("x")["message"]}}):
        assert pult.admitted(u)
        pult.handle(u)
    assert pult.sent == [] and pult.asked == []                    # группа не включена — полная тишина


def test_enable_by_owner_then_ask_and_follow_up(pult):
    chat = msg("")["message"]["chat"]
    pult.handle({"my_chat_member": {"chat": chat, "from": {"id": 2, "first_name": "Анна"},
                                    "new_chat_member": {"status": "member"}}})
    assert [c for c, _, _ in pult.sent] == [OWNER]                  # вопрос — владельцу лично, в группе тихо
    data = pult.sent[0][2]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    assert len(data.encode()) <= 64
    pult.handle(msg("@pult_bot что в бою?"))
    assert pult.asked == []
    pult.group_button(OWNER, data.removeprefix("gr:"))
    pult.handle(msg("просто болтаем"))
    assert pult.asked == []
    pult.handle(msg("@Pult_Bot что в бою?"))
    slug, text, sid = pult.asked[-1]
    assert slug == "infra" and "что в бою?" in text and "Анна" in text and sid == ""
    assert pult.sent[-1][0] == GID and pult.sent[-1][2]["reply_parameters"]["message_id"] == 7
    pult.handle(msg("а память?", reply_to_message={"from": {"id": 99}, "text": "ответ"}))
    assert "«ответ»" in pult.asked[-1][1] and pult.asked[-1][2].startswith("1111")      # тот же разговор
    pult.handle({"my_chat_member": {"chat": chat, "from": {"id": 1}, "new_chat_member": {"status": "kicked"}}})
    pult.handle(msg("@pult_bot ещё?"))
    assert len(pult.asked) == 2


def test_only_owner_enables(pult):
    del pult.on_callback
    q = {"id": "1", "data": f"gr:on:{GID}:infra", "from": {"id": 2}, "message": {"chat": {"id": 2, "type": "private"}}}
    bot.Pult.on_callback(pult, q)
    assert not pult.groups.get(GID).get("on")
    bot.Pult.on_callback(pult, {**q, "from": {"id": OWNER}})
    assert pult.groups.get(GID)["on"]


def test_question_forms():
    ask = lambda t, **kw: groupchat.question({"text": t, **kw}, "pult_bot", 99)  # noqa: E731
    assert ask("/ask где база") == "где база" and ask("/ask@pult_bot где") == "где"
    assert ask("/ask@other_bot где") is None and ask("/menu@pult_bot") is None
    assert ask("почта a@pult_botox.ru") is None and ask("привет") is None
    assert ask("да", reply_to_message={"from": {"id": 5}}) is None


def test_limits(tmp_path):
    g = groupchat.Groups(tmp_path / "g.json")
    assert not any(g.spend(1, 1000 + i) for i in range(groupchat.PER_HOUR))
    assert "за час" in g.spend(1, 1100)
    assert g.spend(1, 1000 + 3700) == ""


def test_text_never_becomes_a_command(tmp_path, monkeypatch):
    """``tmux run-shell`` раскрывает #(…), оболочка — $(…): вопрос доходит до агента буквально и ничего не выполняет."""
    home = tmp_path / "home"
    (home / "projects" / groupchat.FOLDER).mkdir(parents=True)
    fake = tmp_path / "claude"
    fake.write_text('#!/bin/sh\nq=$(cat); python3 -c \'import json,sys; print(json.dumps({"result": sys.argv[1], '
                    '"session_id": "11111111-2222-3333-4444-555555555555"}))\' "$q"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(tenants, "load", lambda s: {"slug": s})
    monkeypatch.setattr(tenants, "ready", lambda s: True)
    monkeypatch.setattr(tenants, "paths", lambda s: {"home": home})
    monkeypatch.setattr(tenants, "command", lambda t: f"export X=1; {fake}")
    bad = f"#(touch {tmp_path}/pwn) $(touch {tmp_path}/pwn) `touch {tmp_path}/pwn` '; touch {tmp_path}/pwn; \" %s"
    seen = []

    def sh(slug, script, timeout):
        seen.append(script)
        return subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=30).stdout
    text, sid = groupchat.ask("infra", bad, sh=sh)
    assert text == bad and groupchat.SID.match(sid) and not (tmp_path / "pwn").exists()
    assert "#" not in seen[0] and "%" not in seen[0]
    assert "--tools Read,Grep,Glob" in seen[0] and "--strict-mcp-config" in seen[0] and "--allowedTools" not in seen[0]
    full = groupchat.script({"slug": "infra"}, groupchat.prompt("я" * 9999, "я" * 60, "я" * 9999, "я" * 200), sid)
    assert len(full.encode()) < 16000                               # предел одной команды tmux


def test_bad_session_id_is_not_passed_and_lost_one_restarts(monkeypatch):
    monkeypatch.setattr(tenants, "load", lambda s: {"slug": s})
    monkeypatch.setattr(tenants, "ready", lambda s: True)
    monkeypatch.setattr(tenants, "command", lambda t: "claude")
    assert "--resume" not in groupchat.script({"slug": "infra"}, "x", "a; rm -rf /")
    ok, calls = "11111111-2222-3333-4444-555555555555", []

    def sh(slug, script, timeout):
        calls.append("--resume" in script)
        d = {"is_error": True} if calls[-1] else {"result": "да", "session_id": ok}
        return base64.b64encode(json.dumps(d).encode()).decode()
    assert groupchat.ask("infra", "x", ok, sh=sh) == ("да", ok) and calls == [True, False]
    with pytest.raises(RuntimeError):
        groupchat.ask("infra", "x", sh=lambda *a: "")


def test_facts_have_no_addresses():
    f = groupchat.facts("1.0")
    assert "диск" in f and not re.search(r"\d+\.\d+\.\d+\.\d+|/home/", f)
