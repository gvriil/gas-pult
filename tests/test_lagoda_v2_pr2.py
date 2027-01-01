"""Тесты PR 2 («Лагода» v2): _deliver_handoff tmux.paste, session_ops 4-уровневое меню бота, бейдж проекта и Корзина."""

import contextlib
import json
import threading
import types
from pathlib import Path

import pytest
from webtext import read_page

from gas_pult import projects, session_ops
from gas_pult.botparts import windows
from gas_pult.panel.sessions import SessionsPart


@pytest.mark.parametrize("w,said,err", [
    ({"id": "@99", "harness": "codex", "cmd": "codex"}, [("@99", "продолжи задачу")], ""),
    ({"id": "@99", "harness": "", "cmd": "bash"}, [], "агент не запустился"),    # в оболочку текст не вставляем
    (None, [], "окна нет"),
])
def test_text_for_the_new_agent_goes_only_to_the_agent(monkeypatch, w, said, err):
    """Панель и бот — одним путём (``Pult.say_when_ready``): вставка через ``to_claude``, он ждёт поле ввода агента."""
    pasted, events = [], []
    pult = types.SimpleNamespace(tmux=types.SimpleNamespace(window=lambda wid: w),
                                 via=lambda src: contextlib.nullcontext(),
                                 to_claude=lambda win, text: pasted.append((win["id"], text)))
    monkeypatch.setattr(windows.time, "sleep", lambda s: None)
    pult.say_when_ready = lambda *a: windows.WindowsPart.say_when_ready(pult, *a)
    sp = object.__new__(SessionsPart)
    sp.pult = pult
    sp.events = types.SimpleNamespace(event=lambda *a, **kw: events.append(kw["err"]))
    sp._deliver_handoff("@99", "продолжи задачу")
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.name.endswith("(run)"):
            t.join(3)
    assert pasted == said and events == ([f"handoff: {err}"] if err else [])


def test_bot_model_menu_callback_data_under_64_bytes_and_4_levels():
    reg = {
        "executors": [
            {"id": "claude", "title": "Claude Code", "status": "available"},
            {"id": "antigravity", "title": "Antigravity", "status": "available"},
            {"id": "codex", "title": "Codex", "status": "available"},
        ],
        "providers": [
            {"id": "claude", "title": "Anthropic (подписка)", "status": "available"},
            {"id": "openrouter", "title": "OpenRouter", "status": "available"},
        ],
    }
    menu = session_ops.BotModelMenu()
    tok, txt, rows = menu.start("@5", reg, ["opus", "sonnet"], "📁 Проект / Чат")
    assert "Шаг 1" in txt and rows
    for r in rows:
        for _lbl, cb in r:
            assert len(cb.encode("utf-8")) <= 64

    # Claude → Anthropic → sonnet → xhigh → go:1
    txt, rows, ch = menu.step(tok, "e", "0")
    assert ch is None and "Шаг 2" in txt
    txt, rows, ch = menu.step(tok, "p", "0")
    assert ch is None and "Шаг 3" in txt
    txt, rows, ch = menu.step(tok, "m", "1")
    assert ch is None and "Шаг 4" in txt
    assert any(cb.endswith(":f:xhigh") for r in rows for _, cb in r)
    txt, rows, ch = menu.step(tok, "f", "xhigh")
    assert ch is None and "Как переключить чат" in txt
    for r in rows:
        for _lbl, cb in r:
            assert len(cb.encode("utf-8")) <= 64
    _, _, ch = menu.step(tok, "go", "1")
    assert ch == {
        "wid": "@5",
        "executor": "claude",
        "provider": "claude",
        "model": "sonnet",
        "effort": "xhigh",
        "keep": True,
        "force": False,
    }
    assert menu.step(tok, "go", "1f")[2] == {**ch, "force": True}          # «Остановить их и переключить»

    # Antigravity skips provider & model straight to effort (5 levels, no auto)
    tok2, _, _ = menu.start("@6", reg, ["opus"], "Чат")
    txt, rows, ch = menu.step(tok2, "e", "1")
    assert ch is None and "Шаг 4" in txt
    eff_cbs = [cb for r in rows for _, cb in r if ":f:" in cb]
    assert not any(cb.endswith(":f:auto") for cb in eff_cbs)
    assert any(cb.endswith(":f:xhigh") for cb in eff_cbs)


def test_project_name_resolution_and_soft_delete_keeps_disk(tmp_path):
    proj_dir = tmp_path / "my-proj"
    proj_dir.mkdir()
    store = projects.Store(tmp_path / projects.FILE, home=str(tmp_path))
    pid = store.create(str(proj_dir), "Мой проект")

    assert session_ops.project_name_of(tmp_path, str(proj_dir), str(tmp_path)) == "Мой проект"
    assert session_ops.format_chat_badge("Мой проект", "Обсуждение") == "📁 Мой проект / Обсуждение"
    assert session_ops.format_chat_badge("", "Обсуждение") == "Обсуждение"

    rec = store.set_project(pid, deleted=True)
    assert rec.get("deleted_at") and proj_dir.is_dir()
    assert session_ops.project_name_of(tmp_path, str(proj_dir), str(tmp_path)) == ""

    rec2 = store.set_project(pid, deleted=False, archived=False)
    assert "deleted_at" not in rec2 and not rec2.get("archived")
    assert session_ops.project_name_of(tmp_path, str(proj_dir), str(tmp_path)) == "Мой проект"


def test_apply_bot_choice_never_sends_slash_model(tmp_path, monkeypatch):
    created = []
    pasted = []
    left = []
    states = {}

    class FakeTmux:
        def keys(self, wid, *ks):
            pass

        def kill(self, wid):
            pass

        def new_window(self, name, path, cmd, **kw):
            created.append((name, path, cmd, kw))
            return "@42"

        def screen(self, wid, n):
            return ["❯ "]

        def paste(self, wid, text):
            pasted.append((wid, text))

    pult = types.SimpleNamespace(
        cfg=types.SimpleNamespace(data=tmp_path, claude="claude"),
        tmux=FakeTmux(),
        focus=types.SimpleNamespace(move=lambda a, b: None),
        routes=None,
        home_of=lambda w: None,
        state=lambda: dict(states),
        edit_state=lambda change: states.update(change(states)),
        countries=lambda uid: [],
        home=str(tmp_path),
        as_chat=lambda w: w,
        switching=contextlib.nullcontext,
        carry=types.SimpleNamespace(lead=lambda *a, own=None: states.update(lead=(*a, own))),
        left_open=lambda w, keep: (False, "набрано в терминале"),
        open_next=lambda draft, *a, **kw: pult.tmux.new_window(*a, **kw),
        leave=lambda w, force=False: left.append((w["id"], force)) or "closed",
        go_on=lambda w, home, prof, model="": types.SimpleNamespace(
            sid=w["sid"], tail=f" --resume {w['sid']}", carry=lambda **kw: {}, join=lambda: None),
    )
    monkeypatch.setattr(session_ops.models, "command", lambda base, prof, st, **kw: f"{base} --prof {prof}")
    res = session_ops.apply_bot_choice(
        pult,
        {"id": "@1", "name": "proj-1", "path": str(tmp_path), "sid": "11111111-1111-4111-8111-111111111111"},
        executor="claude",
        provider="claude",
        model="sonnet",
        effort="xhigh",
        keep=True,
    )
    assert res["id"] == "@42" and states["window_models"]["@42"] == "sonnet" and res["draft"] == "набрано в терминале"
    assert states["window_efforts"]["@42"] == "xhigh"
    assert states["lead"] == ("11111111-1111-4111-8111-111111111111", "claude", "sonnet", "xhigh", True)
    assert "--model sonnet" in created[0][2] and "--effort xhigh" in created[0][2]
    assert "/model" not in created[0][2] and left == [("@1", False)]


def test_web_has_project_badge_and_trash_ui():
    html = read_page(Path(__file__).resolve().parents[1] / "src/gas_pult/web/index.html")
    assert 'class="proj-badge"' in html and "data-open-proj" in html
    part = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/projdelete.js").read_text(encoding="utf-8")
    assert "projDelete = (p) =>" in html and 'part("projdelete")' in html and "export async function del(" in part
    assert "/api/project/delete" in part and "deleted: false" in html
    assert "Архив и корзина проектов" in html
    assert json.dumps({"deleted": True})  # sanity
