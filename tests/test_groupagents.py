"""Подписки владельца в группе (groupagents.py): только его вопросы, программы заперты в папке знаний."""

import base64
import io
import json
import tarfile
from types import SimpleNamespace

import pytest

from gas_pult import bot, groupagents, groupchat, harness, lab, tenants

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


# ---------- владелец пишет с другого своего аккаунта: тестовый профиль (lab.py, 17.12) ----------
MINE = 3


def profile(p, **kw):
    x = lab.Lab(p.cfg.data)
    x.switch(True, OWNER)
    return x, x.put({"name": "Мария", "role": "руководитель", "tg": [MINE], "open": ["claude", "codex", "groups"]} | kw)


def test_other_account_of_the_owner_gets_his_subscription(pult):
    assert say(pult, MINE, "что в бою?").endswith("— общая модель")          # пока не указан — как партнёр
    x, me = profile(pult)
    assert say(pult, MINE, "что в бою?").endswith("— Claude")
    assert "Спрашивает Анна (руководитель)" in pult.used[-1][1]
    assert say(pult, MINE, "gpt: а копии?").endswith("— ChatGPT")
    assert say(pult, MINE, "gemini: ещё").endswith("общая модель (Gemini сейчас недоступен)")  # профилю не открыт
    assert pult.used[-1][0] == "api" and [k for k, _ in pult.used].count("agy") == 0
    assert say(pult, PARTNER, "claude: и мне").endswith("— общая модель")      # остальным — как было
    for off in (lambda: x.put({"open": ["claude", "codex"]}, me["id"]), lambda: x.put({"off": True}, me["id"]),
                lambda: (x.put({"off": False, "open": ["claude", "groups"]}, me["id"]), x.switch(False, OWNER))):
        off()
        assert say(pult, MINE, "ещё").endswith("— общая модель")               # выключили — сразу


def test_next_subscription_before_the_paid_model(pult, monkeypatch):
    """Модель не назвали, а Claude недоступен — отвечает другая подписка; назвали — вместо неё не подставляем."""
    profile(pult)
    real = groupagents.ask

    def limited(kind, *a):
        if kind == "claude":
            raise RuntimeError("лимит")
        return real(kind, *a)
    monkeypatch.setattr(groupagents, "ask", limited)
    for uid in (OWNER, MINE):
        assert say(pult, uid, "что в бою?").endswith("— ChatGPT (Claude сейчас недоступен)")
        assert say(pult, uid, "claude: что в бою?").endswith("— общая модель (Claude сейчас недоступен)")


def test_limit_counts_only_the_paid_model(pult, monkeypatch):
    profile(pult)
    pult._me, pult.react, pult.group_typing = {"username": "bot", "id": 9}, lambda *a: None, lambda *a: None
    monkeypatch.setattr(groupchat, "PER_HOUR", 2)

    def write(uid, q):
        pult.sent.clear()
        pult.group_message({"chat": {"id": GID, "type": "supergroup"}, "message_id": 5, "text": f"@bot {q}",
                            "entities": [{"type": "mention", "offset": 0, "length": 4}],
                            "from": {"id": uid, "first_name": "Анна"}})
        return pult.sent[-1][1]
    for _ in range(4):
        assert write(MINE, "вопрос").endswith("— Claude") and write(OWNER, "вопрос").endswith("— Claude")
    assert write(PARTNER, "раз").endswith("общая модель") and write(PARTNER, "два").endswith("общая модель")
    assert "Больше 2 вопросов за час" in write(PARTNER, "три")
    assert "Больше 2 вопросов за час" in write(OWNER, "gemini: мне")             # подписки нет, общая — в пределе
    assert write(OWNER, "вопрос").endswith("— Claude")                          # своя подписка — без предела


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


def test_knowledge_drops_what_the_space_dropped(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz"):
        pass
    monkeypatch.setattr(tenants, "paths", lambda s: {"home": tmp_path / "space"})
    urls = ["https://github.com/a/one.git\nhttps://github.com/a/two.git\n", "https://github.com/a/two.git\n"]

    def git(*a):
        if a[0] == "clone":
            (tmp_path / "data/group-knowledge/infra" / a[-1].rsplit("/", 1)[-1]).mkdir()
    for now in urls:
        d = groupagents.knowledge("infra", tmp_path / "data", git=git, sh=lambda slug, script, now=now:
                                  now if "remote" in script else base64.b64encode(buf.getvalue()).decode())
    assert [x.name for x in d.iterdir()] == ["two"]


def test_two_groups_do_not_share_the_login_copy(tmp_path, monkeypatch):
    """Два вопроса сразу из двух групп: у каждого своя временная папка с входом, после ответа её нет."""
    home, seen = tmp_path / "home", []
    token = home / groupagents.AGY_TOKEN
    token.parent.mkdir(parents=True)
    token.write_text("x" * 30)
    monkeypatch.setattr(groupagents.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(harness.HARNESSES["antigravity"], "binary", lambda: "/bin/true")
    monkeypatch.setattr(groupagents.shutil, "which", lambda x: x)
    monkeypatch.setattr(groupagents, "run", lambda cmd, text, cwd, env=None: seen.append(
        cmd[cmd.index("/h") - 1]) or "ответ")
    for _ in range(2):
        assert groupagents.agy("q", tmp_path, tmp_path / "data") == "ответ"
    assert len(set(seen)) == 2 and not any((tmp_path / "data/group-agents").iterdir())
