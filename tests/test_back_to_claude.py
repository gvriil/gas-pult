"""Возврат на подписку Claude после другого поставщика (12.12): чужая модель из разговора, выбор человека после сна,
вопрос Claude Code про другой аккаунт. Ни сети, ни tmux, ни настоящего claude."""

import contextlib
import json
import uuid
from functools import partial
from pathlib import Path

import pytest

from gas_pult import fallback, humanize, models, transcripts

SCREEN = (Path(__file__).parent / "fixtures/cc_screens/account.txt").read_text(encoding="utf-8")


def journal(tmp_path, monkeypatch, *records) -> tuple[str, str]:
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    path, sid = str(tmp_path / "shop"), str(uuid.uuid4())
    d = transcripts.project_dir(path)
    d.mkdir(parents=True)
    (d / f"{sid}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path, sid


def answer(model):
    return {"type": "assistant", "message": {"role": "assistant", "model": model, "content": []}}


def request(model):
    return {"type": "api-request", "params": {"model": model}}


def identity(model):
    return {"type": "attachment", "attachment": {"identity": {"modelId": model}}}


@pytest.mark.parametrize("model", ["claude-opus-5-5", "claude-sonnet-5-5[1m]", "sonnet", "opus[1m]", "default"])
def test_claude_models(model):
    assert transcripts.is_claude_model(model)


@pytest.mark.parametrize("model", ["deepseek/deepseek-v4.1-flash", "glm-5.3", "deepseek-v4-pro[1m]",
                                   "anthropic/claude-sonnet-5.5", "moonshotai/kimi-k2.7-code"])
def test_foreign_models(model):
    assert not transcripts.is_claude_model(model)


def test_chat_after_other_provider_gets_explicit_claude_model(tmp_path, monkeypatch):
    path, sid = journal(tmp_path, monkeypatch, answer("claude-opus-5-5"), answer("deepseek/deepseek-v4.1-flash"),
                        answer("<synthetic>"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))          # settings.json нет — «sonnet»
    assert transcripts.foreign_model(path, sid) == "deepseek/deepseek-v4.1-flash"
    assert transcripts.subscription_flag("claude", path, sid) == " --model sonnet"
    assert transcripts.subscription_flag("openrouter", path, sid) == ""     # у поставщика модель задают настройки


@pytest.mark.parametrize("trace", [request("deepseek-v4-pro"), identity("glm-5.3[1m]")])
def test_failed_attempt_at_other_provider_counts(tmp_path, monkeypatch, trace):
    """Ответа у чужого поставщика не было — только запись о запросе, а Claude Code всё равно берёт его модель."""
    path, sid = journal(tmp_path, monkeypatch, identity("claude-opus-5-5"), answer("claude-opus-5-5"), trace,
                        answer("<synthetic>"))
    assert transcripts.foreign_model(path, sid)


def test_claude_chat_keeps_its_model(tmp_path, monkeypatch):
    path, sid = journal(tmp_path, monkeypatch, answer("glm-5.3"), identity("claude-opus-5-5"),
                        request("claude-opus-5-5"), answer("claude-opus-5-5"))
    assert transcripts.subscription_flag("claude", path, sid) == ""


def test_default_model_from_settings(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"model": "opus"}))
    assert transcripts.default_claude_model(tmp_path) == "opus"
    (tmp_path / "settings.json").write_text(json.dumps({"model": "glm-5.3"}))
    assert transcripts.default_claude_model(tmp_path) == "sonnet"


def test_foreign_saved_window_model_is_ignored_for_claude():
    assert models.safe_model("claude", "moonshotai/kimi-k2.7-code") == ""
    assert models.safe_model("claude", "opus") == "opus"
    assert models.safe_model("zai", "glm-5.3") == "glm-5.3"


def test_explicit_claude_choice_survives_chain_without_claude():
    state = {"fallback_chain": ["openrouter", "zai"]}
    sid = str(uuid.uuid4())
    assert fallback.moves_claude(state, sid)
    state["claude_pinned"] = fallback.pin(state, sid)
    assert not fallback.moves_claude(state, sid)
    assert fallback.moves_claude(state, str(uuid.uuid4()))
    assert not fallback.moves_claude({}, sid) and not fallback.moves_claude({"fallback_chain": ["claude"]}, "")


def test_pin_list_is_bounded(monkeypatch):
    monkeypatch.setattr(fallback, "PINNED_MAX", 2)
    state = {"claude_pinned": ["a", "b"]}
    assert fallback.pin(state, "a") == ["b", "a"] and fallback.pin(state, "c") == ["b", "c"]


def test_account_question_has_safe_buttons():
    ask = humanize.parse(SCREEN)
    assert ask["kind"] == "account" and ask["known"]
    by_key = {o["key"]: o for o in ask["options"]}
    assert by_key["account-copy"]["send"] == {"text": "Copy to second@example.com and continue"}
    assert by_key["account-always"]["send"] == {"text": "Continue, and don't ask again"}
    assert not any(o["send"] in ({"key": "Enter"}, {"key": "Escape"}) for o in ask["options"])
    assert "example.com" not in ask["title_ru"] + ask["detail_ru"] + "".join(o["label_ru"] for o in ask["options"])
    assert humanize.DIALOG.search(SCREEN)


def carrying(panel, root, moved=None):
    """Настоящее решение «та же сессия или новая с контекстом» на заглушке панели (continuation.py)."""
    from types import SimpleNamespace
    panel.lab = SimpleNamespace(of_window=lambda *a: None, seal=lambda *a: None)      # не тестовый профиль (lab.py)
    panel.focus = getattr(panel, "focus", None)
    from gas_pult.continuation import Continuation
    from gas_pult.panel.sessions import SessionsPart

    panel.carry, panel.no_claude = Continuation(root), lambda: ""
    panel.chat_moved = lambda *a: (moved if moved is not None else []).append(a)
    panel._handoff_gateway = lambda path, sid, *a: sid
    if not hasattr(panel, "project_data"):
        panel.project_data = dict
    panel.go_on = lambda *a: SessionsPart.go_on(panel, *a)
    panel.pult.switching, panel.pult.as_chat = contextlib.nullcontext, lambda w: w
    panel.pult.left_open = lambda w, keep=True: (False, "")
    panel.pult.open_next = lambda draft, *a, **kw: panel.tmux.new_window(*a, **kw)
    for name in ("_restart", "_revive", "own_choice"):
        setattr(panel, name, partial(getattr(SessionsPart, name), panel))
    return panel


def started(cmd: str, root) -> str:
    """Новая сессия с контекстом чата: её id; прежний журнал команда не открывает."""
    sid = cmd.split("--session-id ")[1].split()[0]
    assert "--resume" not in cmd and f"--append-system-prompt-file {root / 'contexts' / sid}.md" in cmd
    assert (root / "contexts" / f"{sid}.md").stat().st_mode & 0o777 == 0o600
    return sid


def test_quoted_account_question_is_not_a_dialog():
    quoted = SCREEN + "\n● Это было раньше, сейчас всё в порядке.\n" + "\n".join(["строка"] * 15) + "\n❯ \n"
    ask = humanize.parse(quoted)
    assert ask is None or ask["kind"] != "account"


def test_restart_back_to_claude_starts_own_session_and_remembers_choice(tmp_path, monkeypatch):
    """«Сменить поставщика → Claude → продолжить»: чужой журнал Claude не получает — новая сессия того же чата с
    контекстом; выбор человека запомнен за ней (16.12: --resume чужого журнала останавливался на вопросе)."""
    from types import SimpleNamespace

    from gas_pult.panel.sessions import SessionsPart

    path, sid = journal(tmp_path, monkeypatch, answer("deepseek/deepseek-v4.1-flash"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    state, opened = {"fallback_chain": ["openrouter"]}, []
    tmux = SimpleNamespace(new_window=lambda name, p, cmd, **kw: opened.append(cmd) or "@9",
                           window=lambda wid: None, windows=list)
    pult = SimpleNamespace(state=lambda: state, set_state=lambda **kw: state.update(kw), home_of=lambda w: None,
                           edit_state=lambda change: state.update(change(state)),
                           routes=None)
    panel = SimpleNamespace(tmux=tmux, pult=pult, cfg=SimpleNamespace(claude="claude", data=tmp_path, owners=[1]),
                            focus=SimpleNamespace(move=lambda a, b: None), CHAT_MCP=tmp_path / "chat-mcp.json",
                            busy_sid=lambda *a: None, _verify_account=lambda *a, **k: None,
                            leave=lambda w, *a: "закрыто", mark_by=lambda *a: None, check=lambda *a: None,
                            _verify_paid_launch=lambda *a, **k: None)
    w = {"id": "@1", "name": "shop", "path": path, "sid": sid, "profile": "openrouter", "mark": "openrouter",
         "harness": "claude"}
    carrying(panel, tmp_path, moved := [])
    SessionsPart.restart(panel, w, "claude", uid=1)
    new = started(opened[0], tmp_path)
    assert moved == [(path, sid, new, [])] and state["claude_pinned"] == [new]


def test_bot_menu_gets_the_registry(tmp_path, monkeypatch):
    """Меню поставщика в боте: реестр собирается (раньше — TypeError), подписка не помечена «⛔»."""
    from types import SimpleNamespace

    from gas_pult import session_ops

    monkeypatch.setattr(session_ops.setup, "status",
                        lambda claude: {"claude": {"installed": True}, "auth": {"logged_in": True}})
    monkeypatch.setattr(session_ops.executors, "subscription", lambda now: None)
    pult = SimpleNamespace(cfg=SimpleNamespace(data=tmp_path, claude="claude", owners=[1], models=["opus", "sonnet"]),
                           state=dict, countries=lambda uid: {"DE"})
    reg = session_ops.registry_for_bot(pult, uid=1)
    claude = next(p for p in reg["providers"] if p["id"] == "claude")
    assert claude["usable"] and session_ops._dot(claude) != "⛔"
    menu = session_ops.BotModelMenu()
    tok, _text, rows = menu.start("@1", reg, ["opus", "sonnet"], "чат")
    assert rows and menu.step(tok, "e", "0")[1]


def test_revive_uses_project_profile_over_old_mark_and_chain(tmp_path, monkeypatch):
    """Оживление остановленного окна берёт поставщика из проекта, даже если старая метка openrouter и цепочка без
    Claude."""
    from types import SimpleNamespace

    from gas_pult.panel.sessions import SessionsPart

    path, sid = journal(tmp_path, monkeypatch, answer("moonshotai/kimi-k2.7-code"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    state = {"fallback_chain": ["openrouter", "zai"], "window_models": {"@11": "moonshotai/kimi-k2.7-code"}}
    w = {"id": "@11", "name": "proj-1", "path": path, "sid": sid, "stopped": True, "mark": "openrouter",
         "profile": "", "cmd": "bash"}
    respawned = []
    tmux = SimpleNamespace(window=lambda wid: w if wid == "@11" else None,
                           respawn=lambda wid, p, cmd, **kw: respawned.append((wid, cmd, kw)))
    pult = SimpleNamespace(state=lambda: state, home_of=lambda _w: None)
    panel = SimpleNamespace(
        tmux=tmux, pult=pult, cfg=SimpleNamespace(claude="claude", data=tmp_path),
        CHAT_MCP=tmp_path / "chat-mcp.json", need_claude=lambda: None, busy_sid=lambda *a: None,
        _verify_account=lambda *a, **k: None,
        check=lambda *a: None, _default_profile=lambda uid=None: "openrouter",
        _verify_paid_launch=lambda *a, **k: None,
        projects=SimpleNamespace(of_path=lambda pd, p: "p1"),
        project_data=lambda: {"projects": {"p1": {"id": "p1", "profile": "claude"}}},
    )
    panel._project_profile = lambda p: SessionsPart._project_profile(panel, p)
    carrying(panel, tmp_path, moved := [])
    SessionsPart.revive(panel, "@11", uid=1)
    assert len(respawned) == 1
    wid, cmd, kw = respawned[0]
    assert wid == "@11" and kw["mark"] == "claude"
    new = started(cmd, tmp_path)
    assert kw["sid"] == new and moved == [(path, sid, new, [])]


def test_restart_route_accepts_stopped_window(tmp_path, monkeypatch):
    """POST /api/restart на остановленном окне идёт через session_window и переключает поставщика с продолжением."""
    from types import SimpleNamespace

    from gas_pult.panel.sessions import SessionsPart
    from gas_pult.routes import sessions as ses_routes

    path, sid = journal(tmp_path, monkeypatch, answer("deepseek/deepseek-v4.1-flash"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    state, opened, killed = {"fallback_chain": ["openrouter"]}, [], []
    w = {"id": "@11", "name": "proj-1", "path": path, "sid": sid, "stopped": True, "mark": "openrouter",
         "profile": "", "cmd": "bash"}
    tmux = SimpleNamespace(
        window=lambda wid: w if wid == "@11" else None,
        windows=lambda: [w],
        kill=lambda wid: killed.append(wid),
        new_window=lambda name, p, cmd, **kw: opened.append((cmd, kw)) or "@19",
    )
    pult = SimpleNamespace(state=lambda: state, edit_state=lambda change: state.update(change(state)),
                           home_of=lambda _w: None, routes=None)
    panel = SimpleNamespace(
        tmux=tmux, pult=pult, cfg=SimpleNamespace(claude="claude", data=tmp_path),
        focus=SimpleNamespace(move=lambda a, b: None), CHAT_MCP=tmp_path / "chat-mcp.json",
        busy_sid=lambda *a: None,
        _verify_account=lambda *a, **k: None, mark_by=lambda *a: None, check=lambda *a: None,
        forget_window=lambda wid: None,
    )
    panel.window = lambda wid: None
    panel.session_window = lambda wid: w if wid == "@11" else (_ for _ in ()).throw(LookupError("окна уже нет"))
    panel.close = lambda win: SessionsPart.close_ex(panel, win)["result"]
    panel.leave = lambda win, *a: SessionsPart.leave(panel, win, *a)
    panel.restart = lambda *a, **kw: SessionsPart.restart(panel, *a, **kw)
    carrying(panel, tmp_path)
    handler = SimpleNamespace(panel=panel, who=lambda: ("browser", "owner", 1), terms_uid=lambda: 1,
                             active_focus=lambda: None, focused=None)
    panel._verify_paid_launch = lambda *a, **k: None
    res = ses_routes.restart(handler, {"w": "@11", "profile": "claude", "keep": True})
    assert res["id"] == "@19" and killed == ["@11"]
    new = started(opened[0][0], tmp_path)
    assert opened[0][1]["mark"] == "claude" and opened[0][1]["sid"] == new and state["claude_pinned"] == [new]

