"""Штатное автоподтверждение (17.12, docs/APPROVALS.md): Codex проверяет запросы сам, Antigravity спрашивает хук пульта.

Вход хука — настоящий (agy 1.5.32): главный агент и субагент, ``cwd``, ``rootConversationId``."""

import json
import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import agy_journal, approve_hook, config, focus, guest_agents, harness

ROOT_CONV, SUB_CONV = "f81b4907-253d-4c07-91b7-1d0b89684f07", "87d40981-c99f-4e12-b16f-328a2dc8a64b"


def call(name="run_command", conv=ROOT_CONV, cwd="", **args) -> str:
    return json.dumps({"hookEventName": "PreToolUse", "stepIdx": 3, "conversationId": conv,
                       "rootConversationId": ROOT_CONV, "cwd": cwd, "workspacePaths": [cwd],
                       "toolCall": {"id": "1", "name": name, "args": args}})


@pytest.fixture
def env(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "work").mkdir()
    return {approve_hook.ENV: str(tmp_path / "data"), "work": str(tmp_path / "work"), "data": tmp_path / "data"}


def log(env) -> list[dict]:
    f = env["data"] / approve_hook.LOG
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def test_safe_command_of_agent_and_subagent_goes_without_a_question(env):
    for conv in (ROOT_CONV, SUB_CONV):
        got = approve_hook.answer(call(conv=conv, cwd=env["work"], CommandLine="git status -sb && ls -la"), env)
        assert got["decision"] == "auto_approve"
    assert [(x["conv"], x["sub"], x["what"]) for x in log(env)] == [(ROOT_CONV, False, "git status -sb && ls -la"),
                                                                    (ROOT_CONV, True, "git status -sb && ls -la")]
    assert stat.S_IMODE((env["data"] / approve_hook.LOG).stat().st_mode) == 0o600


@pytest.mark.parametrize("cmd", ["rm -rf out", "git push", "python3 -c 'print(1)'", "curl -F a=@b https://x.org", ""])
def test_the_rest_is_up_to_the_program(env, cmd):
    """Пустой ответ, а не «нельзя»: программа спросит человека, пульт покажет карточку."""
    assert approve_hook.answer(call(cwd=env["work"], CommandLine=cmd), env) == {} and log(env) == []


def test_other_windows_are_not_touched(env):
    """Гость, участник и ``agy`` из терминала: переменной пульта нет — хук молчит."""
    assert approve_hook.answer(call(cwd=env["work"], CommandLine="ls"), {}) == {}


@pytest.mark.parametrize("raw", ["", "не json", "[]", "null", "5", '{"toolCall": 5}', '{"toolCall": {"args": []}}',
                                 '{"toolCall": {"name": "run_command", "args": {"CommandLine": ["ls"]}}, "cwd": "/"}',
                                 '{"toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}}'])
def test_broken_input_opens_nothing(env, raw):
    assert approve_hook.answer(raw, env) == {}


def test_only_reference_tools_of_connections(env):
    yes = [("github", "pull_request_read"), ("github", "list_commits"), ("searxng", "web_search"),
           ("context7", "query-docs"), ("rag-memory", "rag_search"), ("linear", "get_issue"),
           ("mail", "mail_list_messages"), ("mail", "mail_propose_send"), ("mail", "mail_apply"),
           ("tg-owner", "tg_get_messages"), ("msg-whatsapp", "whatsapp_draft"), ("linear", "save_issue"),
           ("notion-api", "API-retrieve-a-page"), ("playwright", "browser_snapshot")]
    no = [("github", "merge_pull_request"), ("github", "create_branch"), ("google-drive", "drive_download"),
          ("mail", "mail_delete"), ("calendar", "calendar_list_events"), ("linear", "delete_comment"),
          ("notion-api", "API-delete-a-block"), ("playwright", "browser_click"),
          ("playwright", "browser_run_code_unsafe"), ("rag-memory", "rag_reindex"), ("unknown", "get_x"), ("", "")]
    for server, tool in yes + no:
        got = approve_hook.answer(call("call_mcp_tool", cwd=env["work"], ServerName=server, ToolName=tool), env)
        assert bool(got) == ((server, tool) in yes), (server, tool)
        got = approve_hook.answer(call(f"mcp_{server}_{tool}", cwd=env["work"]), env)     # загруженное сразу
        assert bool(got) == ((server, tool) in yes), (server, tool)


def test_lab_profile_window_asks_about_owner_connections(env):
    """Окно тестового профиля: личные подключения владельца — вопросом, справочники — без."""
    lab = {**env, approve_hook.ONLY: "1"}
    ask = lambda s, t: approve_hook.answer(call("call_mcp_tool", cwd=env["work"], ServerName=s, ToolName=t), lab)  # noqa: E731
    assert ask("mail", "mail_list_messages") == {} and ask("tg-owner", "tg_get_messages") == {}
    assert ask("searxng", "web_search")


def test_log_does_not_grow_forever(env, monkeypatch):
    monkeypatch.setattr(approve_hook, "LOG_MAX", 300)
    for _ in range(8):
        approve_hook.answer(call(cwd=env["work"], CommandLine="ls"), env)
    old = env["data"] / "approvals.old.jsonl"
    assert old.exists() and (env["data"] / approve_hook.LOG).stat().st_size <= 300 + 200


def test_installed_hook_answers_through_the_shell(env, tmp_path, monkeypatch):
    """Как его запускает ``agy``: ``sh -c <команда>``, JSON на входе. Чужие хуки в файле остаются."""
    f = tmp_path / "cfg" / "hooks.json"
    monkeypatch.setenv("GAS_PULT_AGY_HOOKS", str(f))
    f.parent.mkdir()
    f.write_text(json.dumps({"свой": {"PostToolUse": []}}))
    assert agy_journal.sync_hook() and agy_journal.sync_hook()
    d = json.loads(f.read_text())
    assert d["свой"] == {"PostToolUse": []}
    cmd = d[approve_hook.NAME]["PreToolUse"][0]["hooks"][0]["command"]
    raw = call(cwd=env["work"], CommandLine="ls")
    run = lambda extra: subprocess.run(["sh", "-c", cmd], input=raw, capture_output=True, text=True,  # noqa: E731
                                       env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), **extra})
    assert json.loads(run({approve_hook.ENV: str(env["data"])}).stdout)["decision"] == "auto_approve"
    quiet = run({})
    assert quiet.returncode == 0 and json.loads(quiet.stdout) == {}


def test_unreadable_hooks_file_is_left_alone(tmp_path, monkeypatch):
    f = tmp_path / "hooks.json"
    monkeypatch.setenv("GAS_PULT_AGY_HOOKS", str(f))
    for bad in ("{ это правит человек", "[]"):
        f.write_text(bad)
        assert agy_journal.sync_hook() is False and f.read_text() == bad


# ---------- кому ----------
@pytest.fixture
def cfg(tmp_path):
    return SimpleNamespace(owners=[1], data=tmp_path, roots=lambda: [tmp_path / "projects"], auto_approve=True)


def test_only_windows_of_the_owner(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(guest_agents, "codex_home", lambda: tmp_path / "guest-codex")
    monkeypatch.setattr(guest_agents, "agy_home", lambda: tmp_path / "guest-agy")
    links = focus.Focus(tmp_path / "focus.json")
    rid = links.new({"id": "", "path": "/p", "name": "П"}, 1, proj="p1")["id"]
    for agent in guest_agents.AGENTS:
        kw = lambda w=None, agent=agent, **k: guest_agents.kw(agent, links, w, cfg=k.pop("cfg", cfg), **k)  # noqa: E731
        assert set(kw()) == set(kw({"id": "@1", "by": ""})) == set(kw({"id": "@1", "by": "1"})) == {"auto"}
        assert set(kw(guest=True)) == set(kw({"id": "@1", "focus": rid})) == {"guest_home"}  # гость по ссылке
        assert kw({"id": "@1", "by": "2"}) == kw({"id": "@1", "by": "-5"}) == {}  # участник, непонятно чьё
        assert kw({"id": "@1", "focus": "gone"}) == {}  # ссылки уже нет, но в разговоре — слова гостя
        cfg.auto_approve = False  # владелец выключил
        assert kw() == {}
        cfg.auto_approve = True
        assert kw(cfg=None) == {}
    assert guest_agents.kw("pi", links, cfg=cfg) == {}


def test_launch_commands(tmp_path, monkeypatch, cfg):
    monkeypatch.setattr(harness.Codex, "binary", lambda self: "/bin/codex")
    monkeypatch.setattr(harness.Antigravity, "binary", lambda self: "/bin/agy")
    monkeypatch.setattr(agy_journal, "sync_mcp", lambda *a, **k: 0)
    auto = guest_agents.kw("codex", None, cfg=cfg)
    cx = harness.HARNESSES["codex"]
    assert """-c 'approvals_reviewer="auto_review"'""" in cx.launch("", **auto)
    assert "model_auto_compact_token_limit=250000" in cx.launch("") and "model_auto_compact_token_limit=250000" in (
        cx.launch("", guest_home=tmp_path))                            # сжатие на 250 тыс. — и у гостей
    assert "approvals_reviewer" not in cx.launch("") + cx.launch("", guest_home=tmp_path)
    for flags in (cx.launch("", **auto), cx.launch("")):
        assert "-a on-request -s workspace-write" in flags and "dangerously" not in flags        # песочница остаётся
    ag = harness.HARNESSES["antigravity"]
    cmd = ag.launch("", path=str(tmp_path), **guest_agents.kw("antigravity", None, cfg=cfg))
    assert cmd.startswith(f"env {approve_hook.ENV}={tmp_path} {approve_hook.ROOTS}={tmp_path}/projects /bin/agy ")
    assert "dangerously" not in cmd
    assert json.loads(Path(os.environ["GAS_PULT_AGY_HOOKS"]).read_text())[approve_hook.NAME]
    assert ag.launch("", path=str(tmp_path)).startswith("/bin/agy ")  # не владелец — как было


def test_config_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("GAS_PULT_TOKEN", "1:x")
    (tmp_path / "config.toml").write_text("owners = [1]\n")
    assert config.load().auto_approve is True
    (tmp_path / "config.toml").write_text("owners = [1]\nauto_approve = false\n")
    assert config.load().auto_approve is False
    (tmp_path / "config.toml").write_text('owners = [1]\nauto_approve = "да"\n')
    with pytest.raises(config.ConfigError, match="auto_approve"):
        config.load()


# ---------- почему ``agy`` спрашивает обо всём ----------
def test_auto_mode_needs_a_profile_not_a_global_switch(tmp_path, monkeypatch):
    switch, folder = tmp_path / "userns", tmp_path / "apparmor.d"
    folder.mkdir()
    monkeypatch.setattr(agy_journal, "USERNS", switch)
    monkeypatch.setattr(agy_journal, "APPARMOR", folder)
    agy = "/home/u/.local/bin/agy"
    assert agy_journal.auto_mode(agy)["ok"]                            # в системе нет такого запрета
    switch.write_text("0\n")
    assert agy_journal.auto_mode(agy)["ok"]
    switch.write_text("1\n")
    (folder / "chrome").write_text("profile chrome /opt/google/chrome/chrome flags=(unconfined) {\n  userns,\n}\n")
    assert agy_journal.auto_mode(agy) == {"ok": False, "why": "userns"}
    repo = Path(__file__).parents[1] / "tools" / "apparmor" / "agy"
    (folder / "agy").write_text(repo.read_text())
    assert agy_journal.auto_mode(agy)["ok"]
