"""Режимы чата и память (GAS-122, §10): обычный / временный / только контекст проекта / изолированный. Режим живёт у
чата (``projects.json``), исполняет его запуск окна — переменные окружения и подключения, а не подсказка модели; один
код для владельца, участника и пространства (0015). Режимы хранения: ``GAS_PULT_TEST_STORAGE=json|dual|sqlite``."""

import shlex
import uuid

import pytest

from gas_pult import access, chatmcp, chatmode, projects, tenants, webapp
from gas_pult.config import Config
from gas_pult.continuation import Continuation

SID_A, SID_B = str(uuid.uuid4()), str(uuid.uuid4())


def store(tmp_path):
    return projects.Store(tmp_path / projects.FILE, str(tmp_path))


def test_modes_and_their_levers():
    assert chatmode.env("normal") == "" and chatmode.env("") == "" and chatmode.env("нет-такого") == ""
    assert chatmode.env("temporary") == "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 "
    assert chatmode.env("project_only") == "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 "
    assert chatmode.env("isolated") == "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 CLAUDE_CODE_DISABLE_CLAUDE_MDS=1 "
    assert [chatmode.no_integrations(m) for m in chatmode.MODES] == [False, False, True, True, True]
    assert [chatmode.memory_off(m) for m in chatmode.MODES] == [False, True, True, True, False]
    assert all(chatmode.LABEL[m] and chatmode.ABOUT[m] for m in chatmode.MODES)
    with pytest.raises(ValueError, match="такого режима"):
        chatmode.check("secret")
    assert chatmode.check(" Temporary ") == "temporary"


def test_mode_is_stored_with_the_chat_and_follows_it_to_the_new_session(tmp_path):
    s = store(tmp_path)
    assert chatmode.of(s.read(), SID_A) == "normal"
    s.set_mode(SID_A, "isolated")
    assert chatmode.of(s.read(), SID_A) == "isolated" and chatmode.of(s.read(), SID_B) == "normal"
    s.supersede(SID_A, SID_B)                                           # смена поставщика — новая сессия того же чата
    assert chatmode.of(s.read(), SID_B) == "isolated"
    s.set_mode(SID_B, "normal")                                         # «обычный» — поле убирается, не копится
    assert "mode" not in s.read()["sessions"][SID_B]
    with pytest.raises(ValueError, match="такого режима"):
        s.set_mode(SID_B, "x")


@pytest.mark.parametrize("mode,env,strict", [("normal", "", False), ("temporary", "AUTO_MEMORY", False),
                                              ("project_only", "AUTO_MEMORY", True), ("isolated", "CLAUDE_MDS", True)])
def test_launch_of_owner_window_follows_the_mode(tmp_path, mode, env, strict):
    c = Continuation(tmp_path)
    store(tmp_path).set_mode(SID_A, mode)
    assert (env in c.env(SID_A)) if env else c.env(SID_A) == ""
    assert ("--strict-mcp-config" in c.rights(SID_A, chat=SID_A)) is strict
    assert c.env(SID_B) == "" and "--strict-mcp-config" not in c.rights(SID_B, chat=SID_B)   # у другого чата — как было
    assert c.mode_of("", SID_A) == mode                                  # новая сессия чата идёт за старой


def test_mode_keeps_integrations_chosen_by_hand(tmp_path):
    c = Continuation(tmp_path)
    chatmcp.put(tmp_path / "chat-mcp.json", SID_A, ["claude.ai Gmail"])
    store(tmp_path).set_mode(SID_A, "project_only")
    flags = c.rights(SID_A, chat=SID_A)
    assert "--disallowedTools" in flags and "--strict-mcp-config" in flags
    store(tmp_path).set_mode(SID_A, "normal")
    flags = c.rights(SID_A, chat=SID_A)
    assert "--strict-mcp-config" not in flags and "--disallowedTools" in flags


@pytest.mark.parametrize("mode,env,empty_mcp", [("normal", False, False), ("temporary", True, False),
                                                 ("project_only", True, True), ("isolated", True, True)])
def test_launch_of_space_window_follows_the_same_mode(tmp_path, monkeypatch, mode, env, empty_mcp):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    projects.Store(tmp_path / "data" / projects.FILE, "").set_mode(SID_A, mode)
    root = tmp_path / "tenants"
    root.mkdir()
    t = {"slug": "demo-1", "jurisdiction": "", "profile": "openrouter"}
    cmd = tenants.with_mode(tenants.command(t, base_root=root), SID_A)
    assert ("CLAUDE_CODE_DISABLE_AUTO_MEMORY=1" in cmd) is env
    assert ('--strict-mcp-config --mcp-config \'{"mcpServers":{}}\'' in cmd) is empty_mcp
    assert ("CLAUDE_CODE_DISABLE_CLAUDE_MDS=1" in cmd) is (mode == "isolated")
    assert cmd.startswith("export PATH=")                                 # env — после export, перед claude
    plain = tenants.with_mode(tenants.command(t, base_root=root), "")     # без sid (старые пути) — как было
    assert "DISABLE_AUTO_MEMORY" not in plain and "--strict-mcp-config" not in plain


def panel(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    p.restart = lambda w, profile, keep, uid=None: {"id": w["id"], "restarted": keep}
    return p


def test_panel_sets_mode_restarts_with_resume_and_lists_it(tmp_path, monkeypatch):
    p = panel(tmp_path, monkeypatch)
    w = {"id": "@1", "sid": SID_A, "mark": "claude", "path": str(tmp_path)}
    out = p.chat_mode(w, "temporary", 1)
    assert out["mode"] == "temporary" and out["restarted"] is True and out["label"] == "Временный"
    assert chatmode.of(projects.Store(tmp_path / projects.FILE, "").read(), SID_A) == "temporary"
    with pytest.raises(ValueError, match="такого режима"):
        p.chat_mode(w, "secret", 1)
    with pytest.raises(ValueError, match="ещё нет разговора"):
        p.chat_mode({**w, "sid": ""}, "temporary", 1)
    with pytest.raises(ValueError, match="не поддерживает режим"):
        p.chat_mode({**w, "mark": "codex", "harness": "codex"}, "temporary", 1)


def test_route_is_open_to_everyone_with_a_chat_including_spaces():
    assert "/api/chat/mode" in access.SPACE_OK and "/api/chat/mode" not in access.OWNER_ONLY
    assert "/api/chat/mode" not in access.SPACE_CLOSED


def test_new_chat_window_is_launched_with_the_chosen_mode(tmp_path, monkeypatch):
    """Новый чат с режимом: команда окна начинается с переменных режима, подключений нет; режим записан у чата."""
    p = panel(tmp_path, monkeypatch)
    from gas_pult import claude_trust, tmux
    seen = {}
    monkeypatch.setattr(claude_trust, "ensure", lambda *a, **k: None)          # не трогаем ~/.claude.json
    monkeypatch.setattr(tmux, "free_mb", lambda: None)
    monkeypatch.setattr(p.tmux, "new_window", lambda name, path, cmd, **kw: seen.update(cmd=cmd, kw=kw) or "@9")
    monkeypatch.setattr(p.tmux, "windows", lambda: [])
    monkeypatch.setattr(p, "mark_by", lambda *a: None)
    monkeypatch.setattr(p, "focus_adopt_new", lambda *a: None)
    monkeypatch.setattr(p, "_verify_paid_launch", lambda *a, **k: None)
    monkeypatch.setattr(p, "_verify_account", lambda *a, **k: None)
    monkeypatch.setattr(p, "need_claude", lambda: None)                        # программы Claude Code в CI нет
    d = tmp_path / "proj"
    d.mkdir()
    out = p.open_in(str(d), "claude", None, 1, mode="isolated")
    cmd = seen["cmd"]
    assert cmd.startswith("CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 CLAUDE_CODE_DISABLE_CLAUDE_MDS=1 ")
    assert "--strict-mcp-config" in cmd and f"--session-id {out['sid']}" in cmd
    assert chatmode.of(projects.Store(tmp_path / projects.FILE, "").read(), out["sid"]) == "isolated"
    out2 = p.open_in(str(d), "claude", None, 1)                                 # без режима — как всегда
    assert not seen["cmd"].startswith("CLAUDE_CODE_DISABLE") and "--strict-mcp-config" not in seen["cmd"]
    assert chatmode.of(projects.Store(tmp_path / projects.FILE, "").read(), out2["sid"]) == "normal"


@pytest.mark.parametrize("agent", ["antigravity", "codex", "pi", "opencode", "hermes"])
def test_agent_without_modes_says_so_instead_of_ignoring(tmp_path, monkeypatch, agent):
    """Агент, у которого пульт режим исполнить не может, получает отказ с понятным текстом — на запуске нового чата
    и при смене режима; «обычный» работает как раньше."""
    p = panel(tmp_path, monkeypatch)
    for mode in ("temporary", "project_only", "isolated"):
        with pytest.raises(ValueError, match="не поддерживает режим чата"):
            p.open_in(str(tmp_path), agent, None, 1, mode=mode)
    assert chatmode.require(agent, "normal") == "normal" and chatmode.require(agent, "") == "normal"
    assert chatmode.require("zai", "isolated") == "isolated"                   # через Claude Code — поддерживается
    assert chatmode.options(agent)["supported"] is False
    assert chatmode.UNSUPPORTED in chatmode.options(agent)["note"]
    o = chatmode.options("claude")
    assert o["supported"] is True and o["note"] == "" and [m["id"] for m in o["modes"]] == list(chatmode.MODES)


def test_modes_list_route_is_open_to_everyone():
    assert "/api/chat/modes" in access.SPACE_OK and "/api/chat/modes" not in access.OWNER_ONLY


def test_text_only_mode_switches_tools_off_but_keeps_memory(tmp_path, monkeypatch):
    """«Только текст» (жёсткий повтор ответа, GAS-122 PR3d): инструменты, меняющие мир, выключены одним
    --disallowedTools вместе с подключениями (у Claude Code побеждает последний такой ключ); память — как задано."""
    assert chatmode.check("text_only") == "text_only" and chatmode.LABEL["text_only"] and chatmode.ABOUT["text_only"]
    assert chatmode.env("text_only") == "" and chatmode.memory_off("text_only") is False
    assert chatmode.no_integrations("text_only") and chatmode.denied_tools("normal") == ()
    c = Continuation(tmp_path)
    chatmcp.put(tmp_path / "chat-mcp.json", SID_A, ["claude.ai Gmail"])               # выключено руками — остаётся
    store(tmp_path).set_mode(SID_A, "text_only")
    flags = c.rights(SID_A, chat=SID_A)
    assert flags.count("--disallowedTools") == 1 and "--strict-mcp-config" in flags
    denied = shlex.split(flags[flags.index("--disallowedTools"):])[1].split()
    assert {"Bash", "Write", "Edit", "Task", "NotebookEdit"} <= set(denied)
    assert any(x.startswith("mcp__") for x in denied)
    assert "Read" not in denied and "Grep" not in denied                                # чтение остаётся
    store(tmp_path).set_mode(SID_A, "normal")
    assert "Bash" not in c.rights(SID_A, chat=SID_A)                      # вернули обычный — инструменты на месте
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    projects.Store(tmp_path / "data" / projects.FILE, "").set_mode(SID_B, "text_only")
    root = tmp_path / "tenants"
    root.mkdir()
    cmd = tenants.with_mode(tenants.command({"slug": "demo-1", "jurisdiction": "", "profile": "openrouter"},
                                            base_root=root), SID_B)
    assert "--disallowedTools" in cmd and "'Bash PowerShell Write" in cmd and "DISABLE_AUTO_MEMORY" not in cmd
