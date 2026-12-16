"""Подписки владельца в группе (groupagents.py): только его вопросы, программы заперты в папке знаний."""

import base64
import io
import json
import tarfile
from types import SimpleNamespace

import pytest

from gas_pult import bot, groupagents, groupchat, harness, tenants

GID, OWNER, PARTNER = -100500, 1, 2


@pytest.fixture
def pult(tmp_path, monkeypatch):
    p = bot.Pult.__new__(bot.Pult)
    p.cfg = SimpleNamespace(owners=[OWNER], data=tmp_path, claude="claude")
    p.sent, p.used = [], []
    p.send = lambda chat, text, wid=None, **kw: p.sent.append((chat, text, kw)) or {}
    p.api = SimpleNamespace(redact=str)
    p.groups.put(GID, on=True, space="infra", title="Партнёры")
    monkeypatch.setattr(groupagents, "knowledge", lambda slug, data: tmp_path)

    def sub(kind, text, root, data, base):
        p.used.append((kind, text))
        if kind == "agy":
            raise RuntimeError("квота")
        return "по подписке"
    monkeypatch.setattr(groupagents, "ask", sub)
    monkeypatch.setattr(groupchat, "ask", lambda slug, text, sid="": p.used.append(("api", text)) or ("общая", ""))
    return p


def say(p, uid, q):
    return p.group_answer(GID, {"from": {"id": uid, "first_name": "Анна"}}, q, "")


def test_partner_never_uses_owner_subscriptions(pult):
    for q in ("что в бою?", "gpt: что в бою?", "claude: ты тут?", "gemini, привет"):
        assert say(pult, PARTNER, q).endswith("— общая модель")
    assert {k for k, _ in pult.used} == {"api"}


def test_owner_picks_engine_and_shares_the_conversation(pult):
    assert say(pult, PARTNER, "где база?").endswith("общая модель")
    assert say(pult, OWNER, "а копии?").endswith("— Claude")
    assert "где база?" in pult.used[-1][1]                          # знает вопрос партнёра
    assert say(pult, OWNER, "GPT: а копии?").endswith("— ChatGPT") and "GPT:" not in pult.used[-1][1].split("\n")[-1]
    pult.group_button(OWNER, f"eng:{GID}:codex")
    assert say(pult, OWNER, "ещё").endswith("— ChatGPT")
    assert say(pult, OWNER, "gemini: ещё").endswith("общая модель (Gemini сейчас недоступен)")
    pult.group_button(OWNER, f"eng:{GID}:common")
    assert say(pult, OWNER, "ещё").endswith("— общая модель")
    assert say(pult, OWNER, "claude: ещё").endswith("— Claude")
    assert len(pult.groups.get(GID)["log"]) == 5


def test_commands_are_confined(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(groupagents, "run", lambda cmd, text, cwd, env=None: seen.append((cmd, text, env)) or
                        json.dumps({"result": "да"}))
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "x")
    assert groupagents.claude("q", tmp_path) == "да"
    cmd, _, env = seen[-1]
    assert cmd[cmd.index("--tools") + 1] == "Read,Grep,Glob" and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--setting-sources") + 1] == "project" and "--allowedTools" not in cmd
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    monkeypatch.setattr(harness.HARNESSES["codex"], "binary", lambda: "/opt/codex/bin/codex.js")
    groupagents.codex("q", tmp_path)
    line = " ".join(seen[-1][0])
    assert 'default_permissions="grp"' in line and '":workspace_roots"={"."="read"}' in line and "write" not in line
    j = groupagents.jail(tmp_path / "h", tmp_path / "k", tmp_path / "agy")
    assert "--clearenv" in j and not any(x in ("/home", "/", "/etc", "/srv") for x in j)


def test_login_never_leaves_in_the_answer():
    token = json.dumps({"refresh_token": "1//0gAbCdEfGhIjKlMnOpQrStUvWx"})
    assert groupagents.leaks("вот: 1//0gAbCdEfG hIjKlMnOp", token)
    assert not groupagents.leaks("изоляция в tenants.py", token)


def test_knowledge_takes_only_plain_descriptions(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name in ("00.md", "../evil.md", "sub/x.md"):
            i = tarfile.TarInfo(name)
            i.size = 2
            t.addfile(i, io.BytesIO(b"ok"))
        link = tarfile.TarInfo("link.md")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    monkeypatch.setattr(tenants, "paths", lambda s: {"home": tmp_path / "space"})
    calls = []
    urls = "https://github.com/a/repo.git\nfile:///etc\nhttps://github.com/a/--upload-pack=x\n"
    sh = lambda slug, script: urls if "remote" in script else base64.b64encode(buf.getvalue()).decode()  # noqa: E731
    d = groupagents.knowledge("infra", tmp_path / "data", sh=sh, git=lambda *a: calls.append(a))
    assert [p.name for p in d.iterdir()] == ["00.md"] and not (tmp_path / "data/group-knowledge/evil.md").exists()
    assert [c[0] for c in calls] == ["clone"] and calls[0][-1].endswith("/infra/repo")
