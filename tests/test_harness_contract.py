"""Обязательный контракт любого агента пульта (спецификация «На автопилоте», п. 2.5): новый адаптер в ``HARNESSES``
без этих свойств не проходит. Здесь — пункты, нужные, чтобы не терять сообщения и не путать чаты; остальные
(``timeline``, ``detect_pause``, «Завершённые», память) добавляются сюда же на следующих этапах."""

from pathlib import Path

import pytest

from gas_pult import agent_dbs, harness, humanize

SCREENS = Path(__file__).parent / "fixtures" / "ready_screens"
NAMES = sorted(harness.HARNESSES)
SID = "11111111-1111-4111-8111-111111111111"


def lines(name: str) -> list[str]:
    """Экран, как его отдаёт ``tmux.screen`` — без пустых строк."""
    return [x.rstrip() for x in (SCREENS / f"{name}.txt").read_text(encoding="utf-8").splitlines() if x.strip()]


@pytest.mark.parametrize("name", NAMES)
def test_ready_only_with_input_box(name):
    """1. Не принимает вставку, пока не готов к вводу."""
    h = harness.HARNESSES[name]
    assert h.input_box(lines(f"{name}_ready")) == "" and h.is_ready(lines(f"{name}_ready"))
    assert not h.is_ready([]) and h.READY_WAIT >= 40
    for f in SCREENS.glob(f"{name}_*.txt"):
        if f.stem.rsplit("_", 1)[1] in ("starting", "dialog", "login", "approval"):
            assert not h.is_ready(lines(f.stem)), f.stem


def test_ready_box_keeps_draft():
    rule = "─" * 40
    agy = harness.HARNESSES["antigravity"]
    draft = agy.input_box([rule, "> мой текст", "  вторая строка", rule, "? for shortcuts"])
    assert draft == "мой текст\n  вторая строка"
    assert agy.input_box(lines("antigravity_busy")) == ""                   # занят — ввод принимает (в очередь)
    assert harness.HARNESSES["codex"].input_box(["› Сделай отчёт", "  GPT · ~/p"]) == "Сделай отчёт"
    assert harness.HARNESSES["pi"].input_box([rule, "черновик", rule, "~/p", "0.0%/1.0M (auto)"]) == "черновик"


@pytest.mark.parametrize("name", NAMES)
def test_new_window_never_reads_foreign_journal(name, tmp_path, monkeypatch):
    """2. Новый пустой чат не подхватывает чужой журнал."""
    h = harness.HARNESSES[name]
    if name == "claude":
        return                                              # у Claude Code свой id с рождения (--session-id)
    monkeypatch.setattr(type(h), "latest", lambda *a, **kw: pytest.fail("journal() не берёт «свежий в папке»"))
    assert h.journal(str(tmp_path)) is None
    assert h.journal(str(tmp_path), sid="") is None
    assert h.history(str(tmp_path)) == ([], False) and h.preview(str(tmp_path)) == ""
    assert h.last_answer(str(tmp_path)) == "" and h.revision(str(tmp_path)) == ""
    assert h.status(None)["phase"] == "idle"
    assert h.resume_args("") == ""                          # «Продолжить» без id — новый разговор


# ---------- 3. timeline() отдаёт все шаги и мысли хода, а не только последний вызов ----------
T = "2026-12-14T10:00:0{}Z"


def journal_file(tmp_path, rows):
    import json
    f = tmp_path / "j.jsonl"
    f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return f


def claude_journal(tmp_path):
    def use(i, name, arg):
        return {"type": "assistant", "timestamp": T.format(i), "message": {"content": [
            {"type": "tool_use", "id": f"t{i}", "name": name, "input": arg}]}}

    def done(i):
        return {"type": "user", "timestamp": T.format(i), "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": "ок"}]}}
    return journal_file(tmp_path, [
        {"type": "user", "timestamp": T.format(0), "message": {"role": "user", "content": "проверь"}},
        use(1, "Read", {"file_path": "/p/a.py"}), done(1), use(2, "Bash", {"command": "pytest"}), done(2),
        use(3, "Edit", {"file_path": "/p/a.py"}), done(3),
        {"type": "assistant", "timestamp": T.format(4), "message": {"content": [{"type": "text", "text": "Готово"}]}}])


def antigravity_journal(tmp_path):
    calls = [{"name": "read_file", "args": {"Path": '"/p/a.py"'}}, {"name": "run_command", "args": {
        "CommandLine": '"pytest"'}}, {"name": "edit_file", "args": {"Path": '"/p/a.py"'}}]
    return journal_file(tmp_path, [
        {"type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": T.format(0),
         "content": "<USER_REQUEST>проверь</USER_REQUEST>"},
        {"type": "PLANNER_RESPONSE", "status": "DONE", "created_at": T.format(1), "tool_calls": calls},
        *({"type": "GENERIC", "status": "DONE", "created_at": T.format(i), "content": "ок"} for i in (2, 3, 4)),
        {"type": "PLANNER_RESPONSE", "status": "DONE", "created_at": T.format(5), "content": "Готово"}])


def codex_journal_file(tmp_path):
    def item(i, payload):
        return {"type": "response_item", "timestamp": T.format(i), "payload": payload}

    def msg(i, role, text):
        return item(i, {"type": "message", "role": role, "content": [{"type": "input_text", "text": text}]})
    rows = [msg(0, "user", "проверь")]
    for i, (name, arg) in enumerate((("read_file", '{"path": "/p/a.py"}'), ("shell", '{"command": "pytest"}'),
                                     ("apply_patch", '{"path": "/p/a.py"}')), 1):
        rows += [item(i, {"type": "function_call", "name": name, "call_id": f"c{i}", "arguments": arg}),
                 item(i, {"type": "function_call_output", "call_id": f"c{i}", "output": "ок"})]
    return journal_file(tmp_path, [*rows, msg(4, "assistant", "Готово")])


def pi_journal_file(tmp_path):
    def m(i, **msg):
        return {"type": "message", "timestamp": T.format(i), "message": msg}
    rows = [m(0, role="user", content="проверь")]
    for i, (name, arg) in enumerate((("read", {"path": "/p/a.py"}), ("bash", {"command": "pytest"}),
                                     ("edit", {"path": "/p/a.py"})), 1):
        rows += [m(i, role="assistant", content=[{"type": "toolCall", "id": f"c{i}", "name": name, "arguments": arg}]),
                 m(i, role="toolResult", toolCallId=f"c{i}", content="ок")]
    return journal_file(tmp_path, [*rows, m(4, role="assistant", content=[{"type": "text", "text": "Готово"}])])


def opencode_journal(tmp_path):
    import json
    import sqlite3
    db = tmp_path / "oc.db"
    c = sqlite3.connect(db)
    c.execute("create table message (id text, session_id text, time_created integer, data text)")
    c.execute("create table part (id text, message_id text, session_id text, time_created integer, data text)")

    def msg(n, role):
        c.execute("insert into message values (?,?,?,?)", (f"m{n}", "ses_contract1", n, json.dumps(
            {"role": role, "time": {"created": n * 1000}})))

    def part(n, mid, data):
        c.execute("insert into part values (?,?,?,?,?)", (f"p{n}", mid, "ses_contract1", n, json.dumps(data)))
    msg(1, "user")
    part(1, "m1", {"type": "text", "text": "проверь"})
    msg(2, "assistant")
    for i, (name, arg) in enumerate((("read", {"filePath": "/p/a.py"}), ("bash", {"command": "pytest"}),
                                     ("edit", {"filePath": "/p/a.py"})), 2):
        part(i, "m2", {"type": "tool", "tool": name, "callID": f"c{i}",
                       "state": {"status": "completed", "input": arg, "output": "ок"}})
    part(9, "m2", {"type": "text", "text": "Готово"})
    c.commit()
    c.close()
    return agent_dbs.Ref(db, "ses_contract1")


def hermes_journal(tmp_path):
    import json
    import sqlite3
    db = tmp_path / "state.db"
    c = sqlite3.connect(db)
    c.execute("create table messages (id integer primary key, session_id text, role text, content text, "
              "timestamp real, tool_calls text, tool_call_id text)")

    def row(role, content, calls=None, call_id=None):
        c.execute("insert into messages (session_id, role, content, timestamp, tool_calls, tool_call_id) "
                  "values ('local-contract', ?, ?, 1, ?, ?)", (role, content, calls, call_id))
    row("user", "проверь")
    for i, (name, arg) in enumerate((("read_file", {"path": "/p/a.py"}), ("terminal", {"command": "pytest"}),
                                     ("patch", {"path": "/p/a.py"})), 1):
        row("assistant", "", json.dumps([{"id": f"c{i}", "function": {"name": name, "arguments": json.dumps(arg)}}]))
        row("tool", '{"output": "ок", "exit_code": 0}', call_id=f"c{i}")
    row("assistant", "Готово")
    c.commit()
    c.close()
    return agent_dbs.Ref(db, "local-contract")


JOURNALS = {"claude": claude_journal, "antigravity": antigravity_journal, "codex": codex_journal_file,
            "pi": pi_journal_file, "opencode": opencode_journal, "hermes": hermes_journal}


@pytest.mark.parametrize("name", NAMES)
def test_timeline_has_every_step(name, tmp_path):
    turns = harness.HARNESSES[name].timeline(JOURNALS[name](tmp_path))
    assert len(turns) == 1 and turns[0]["prompt"] == "проверь" and turns[0]["answer"] == "Готово"
    steps = turns[0]["steps"]
    assert [s["tool"] for s in steps] == ["Read", "Bash", "Edit"] and all(s["ok"] is True for s in steps), steps
    assert steps[0]["what"] == "Читает файл a.py" and "pytest" in steps[1]["what"]
    assert harness.HARNESSES[name].timeline(None) == []


# ---------- 4. запрос разрешения в терминале становится карточкой в чате ----------
CODEX = Path(__file__).parent / "fixtures" / "codex_screens"
AGY = Path(__file__).parent / "fixtures" / "agy_screens"


def screen(folder: Path, name: str) -> list[str]:
    return [x.rstrip() for x in (folder / f"{name}.txt").read_text(encoding="utf-8").splitlines() if x.strip()]


@pytest.mark.parametrize("folder,name,kind", [
    (CODEX, "approval", "bash"), (CODEX, "trust", "trust"), (CODEX, "update", "question"),
    (AGY, "command", "bash"), (AGY, "create", "create"), (AGY, "edit", "edit")])
def test_pause_becomes_card(folder, name, kind):
    ask = humanize.parse(screen(folder, name), target=True)
    assert ask and ask["kind"] == kind and ask["known"] and ask["options"], ask
    assert humanize.waiting("\n".join(screen(folder, name)))


@pytest.mark.parametrize("folder,name", [(CODEX, "idle"), (CODEX, "interrupted"), (CODEX, "network"),
                                         (AGY, "busy"), (AGY, "done")])
def test_working_screen_is_not_a_question(folder, name):
    assert humanize.parse(screen(folder, name)) is None and not humanize.waiting("\n".join(screen(folder, name)))


def test_codex_card_answers_and_command():
    ask = humanize.parse(screen(CODEX, "approval"), target=True)
    assert "curl" in ask["target"]
    assert [(o["key"], o["send"]) for o in ask["options"] if not o["send"].get("show")] == [
        ("yes-proceed", {"n": "1"}), ("yes-always", {"n": "2"}), ("no", {"key": "Escape"})]
    skip = humanize.parse(screen(CODEX, "update"))["options"]
    assert [o["send"] for o in skip] == [{"n": "2"}]               # «обновить сейчас» из чата не предлагаем


# ---------- 5. разговор виден в «Завершённых» проекта и открывается заново ----------
@pytest.fixture
def project(tmp_path, monkeypatch):
    """Панель с одним проектом и одним разговором каждого не-Claude агента в его папке (журналы — подделки)."""
    from gas_pult import webapp
    from gas_pult.config import Config
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    folder = tmp_path / "shop"
    folder.mkdir()
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    said = [{"role": "user", "text": "проверь склад"}, {"role": "assistant", "text": "Готово"}]
    for at, name in enumerate(harness.JOURNAL_ONLY, 1000):
        h = harness.HARNESSES[name]
        sid = f"{name}-chat-1"
        monkeypatch.setattr(h, "sessions", lambda path, sid=sid, at=at: [(sid, at)] if path == str(folder) else [])
        monkeypatch.setattr(h, "history", lambda *a, **kw: (said, False))
    pr = {"id": "p1", "name": "shop", "path": str(folder), "paths": []}
    monkeypatch.setattr(p, "project", lambda pid: pr)
    monkeypatch.setattr(p, "project_data", lambda *a, **kw: {"sessions": {}, "projects": {"p1": pr}})
    monkeypatch.setattr(p, "project_files", lambda *a, **kw: [])
    monkeypatch.setattr(p.tmux, "windows", lambda: [])
    monkeypatch.setattr(p, "keep_days", lambda: 30)
    return p, folder


def test_closed_agent_chats_are_listed_and_resume(project, monkeypatch):
    p, folder = project
    chats = p.project_chats("p1")["chats"]
    assert {c["harness"] for c in chats} == set(harness.JOURNAL_ONLY)
    assert all(c["title"] == "проверь склад" and c["msgs"] == 1 for c in chats)
    assert [c["last"] for c in chats] == sorted((c["last"] for c in chats), reverse=True)
    opened = []
    monkeypatch.setattr(p, "open_in", lambda path, profile, person, uid, resume="", **kw:
                        opened.append((path, profile, resume)) or {"id": "@9"})
    for c in chats:
        assert p.project_history("p1", c["sid"])["items"][0]["text"] == "проверь склад"
        assert p.project_resume("p1", c["sid"])["id"] == "@9"
    assert opened == [(str(folder), c["harness"], c["sid"]) for c in chats]


def test_members_and_focus_links_do_not_see_them(project):
    p, _ = project
    assert p.project_chats("p1", person=5)["chats"] == []
    assert p.project_chats("p1", only=["codex-chat-1"])["chats"] == []
    for kw in ({"person": 5}, {"member_only": True}):
        with pytest.raises(LookupError):
            p.project_history("p1", "codex-chat-1", **kw)
