"""Новое окно агента не подхватывает чужой разговор (жучок 2026-12-14-211623-c1343c): 14.12 новый чат Antigravity в
проекте показал название и переписку соседнего окна, а пульт записал чужой id в метку окна. Настоящие agy, Codex,
OpenCode и tmux тесты не запускают."""

import json
import os
import sqlite3
import sys

import pytest

from gas_pult import agy_journal, deliveries, harness, tmux, webapp
from gas_pult.config import Config

OLD = "aaaaaaaa-1111-4111-8111-000000000001"
NEW = "bbbbbbbb-2222-4222-8222-000000000002"
SUB = "cccccccc-3333-4333-8333-000000000003"


def agy_data(root, work, rows):
    """Индекс и журналы agy: [(id, родитель, первое сообщение)] — новые позже в списке."""
    root.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(root / "conversation_summaries.db")
    c.execute("create table if not exists conversation_summaries (conversation_id text, workspace_uris text, "
              "status text, parent_conversation_id text, killed integer, last_modified_time text)")
    for i, (cid, parent, text) in enumerate(rows):
        c.execute("insert into conversation_summaries values (?,?,?,?,?,?)",
                  (cid, json.dumps([f"file://{work}"]), "CASCADE_RUN_STATUS_IDLE", parent, 0, f"2026-12-14 2{i}:00"))
        if text:
            f = root / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT",
                                     "content": f"<USER_REQUEST>{text}</USER_REQUEST>"}, ensure_ascii=False) + "\n")
    c.commit()
    c.close()


def fake_proc(tmp_path, pid, argv, locks=()):
    """``/proc/<pid>`` процесса agy: открытые замки presence — ссылками в fd."""
    base = tmp_path / "proc" / str(pid)
    (base / "fd").mkdir(parents=True, exist_ok=True)
    (base / "cmdline").write_bytes("\0".join(argv).encode())
    for n, lock in enumerate(locks):
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.touch()
        os.utime(lock, (1000 + n, 1000 + n))
        (base / "fd" / str(n)).symlink_to(lock)
    return str(tmp_path / "proc")


# ---------- разговор называет сам процесс agy ----------
def test_agy_live_sid_from_open_presence_lock(tmp_path):
    root = tmp_path / "antigravity-cli"
    proc = fake_proc(tmp_path, 7, ["agy"], [root / "presence" / f"{NEW}.lock"])
    assert agy_journal.live_sid(7, proc) == NEW
    # после /resume внутри agy аргументы устарели — верим замку
    proc = fake_proc(tmp_path, 8, ["agy", "--conversation", OLD], [root / "presence" / f"{NEW}.lock"])
    assert agy_journal.live_sid(8, proc) == NEW
    assert agy_journal.live_sid(9, fake_proc(tmp_path, 9, ["agy", "--conversation", OLD])) == OLD
    assert agy_journal.live_sid(10, fake_proc(tmp_path, 10, ["agy"])) == ""
    assert agy_journal.live_sid(99999999, proc) == ""


def test_agy_live_sid_skips_subagent_lock(tmp_path):
    root = tmp_path / "antigravity-cli"
    agy_data(root, "/w", [(NEW, "", ""), (SUB, NEW, "")])
    proc = fake_proc(tmp_path, 7, ["agy"], [root / "presence" / f"{NEW}.lock", root / "presence" / f"{SUB}.lock"])
    assert agy_journal.live_sid(7, proc) == NEW                       # замок помощника новее, но это не разговор окна


@pytest.mark.skipif(sys.platform != "linux", reason="время процесса читается из /proc (сервер пульта — Linux)")
def test_proc_started_reads_own_process():
    import time
    assert 0 < time.time() - tmux.proc_started(os.getpid()) < 3600
    assert tmux.proc_started(99999999) == 0


# ---------- панель: новое окно — «Новый чат», чужая метка лечится ----------
@pytest.fixture
def panel(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("ANTIGRAVITY_CLI_DATA_DIR", str(tmp_path / "agy"))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    p.sets = []
    monkeypatch.setattr(p.tmux, "set_sid", lambda wid, sid: p.sets.append((wid, sid)))
    return p


def win(wid, work, sid="", **kw):
    return {"id": wid, "name": wid, "path": str(work), "harness": "antigravity", "cmd": "antigravity",
            "mark": "antigravity", "sid": sid, "born": 2_000_000_000.0, **kw}


def test_new_window_does_not_adopt_neighbour_chat(panel, monkeypatch, tmp_path):
    monkeypatch.setattr(panel.tmux, "windows", lambda: [])              # без настоящего tmux: на macOS в CI его нет
    work = tmp_path / "shop"
    work.mkdir()
    agy_data(tmp_path / "agy", work, [(OLD, "", "Проверь расписание смен")])
    first, new = win("@132", work, OLD), win("@133", work)
    assert panel.follow_sid(new, [first, new], None) == "" and panel.sets == []
    h = harness.of(new)
    assert h.journal(new["path"], sid=new["sid"]) is None
    assert h.history(new["path"], sid=new["sid"]) == ([], False)
    assert panel.chat_title({}, new["path"], None, new["sid"], h) == ""          # в панели — «Новый чат»
    assert panel.window_journal(new) is None                                      # «Удалить» не унесёт чужой журнал


def test_live_process_replaces_wrong_label(panel, tmp_path):
    """Уже испорченное окно (метка — чужой разговор) лечится: процесс называет свой."""
    work = tmp_path / "shop"
    work.mkdir()
    agy_data(tmp_path / "agy", work, [(OLD, "", "Проверь расписание смен"), (NEW, "", "Новый вопрос")])
    w = win("@134", work, NEW, live=True, tag=OLD)
    assert panel.follow_sid(w, [win("@132", work, OLD), w], None) == NEW
    assert panel.sets == [("@134", NEW)]
    assert panel.chat_title({}, w["path"], None, NEW, harness.of(w)) == "Новый вопрос"


# ---------- OpenCode и Hermes: процесс разговор не называет ----------
def oc(tmp_path, work, rows):
    """База OpenCode: [(id, время создания с, первое сообщение)]."""
    db = tmp_path / "opencode.db"
    c = sqlite3.connect(db)
    c.execute("create table session (id text, directory text, parent_id text, time_created integer, "
              "time_updated integer)")
    c.execute("create table message (id text, session_id text, time_created integer, data text)")
    c.execute("create table part (id text, message_id text, session_id text, time_created integer, data text)")
    for i, (sid, at, text) in enumerate(rows):
        c.execute("insert into session values (?,?,?,?,?)", (sid, str(work), None, int(at * 1000), int(at * 1000)))
        c.execute("insert into message values (?,?,?,?)",
                  (f"m{i}", sid, int(at * 1000), json.dumps({"role": "user", "time": {"created": at * 1000}})))
        c.execute("insert into part values (?,?,?,?,?)",
                  (f"p{i}", f"m{i}", sid, int(at * 1000), json.dumps({"type": "text", "text": text})))
    c.commit()
    c.close()
    return harness.OpenCode(db)


def ow(wid, work, born, sid=""):
    return {"id": wid, "path": str(work), "harness": "opencode", "mark": "opencode", "sid": sid, "born": born}


def test_bind_takes_only_own_new_session(tmp_path, monkeypatch):
    work = tmp_path / "shop"
    work.mkdir()
    monkeypatch.setitem(harness.HARNESSES, "opencode",
                        oc(tmp_path, work, [("ses_old000001", 100, "старый"), ("ses_new000002", 300, "привет")]))
    new = ow("@2", work, 200)
    assert harness.bind(new, [new]) == "ses_new000002"
    assert harness.bind(ow("@2", work, 400), [new]) == ""                          # всё начато до запуска окна
    assert harness.bind(new, [new, ow("@1", work, 150, "ses_new000002")]) == ""    # занято другим окном
    assert harness.bind(ow("@2", work, 0), []) == ""                               # когда запущено — неизвестно


def test_bind_two_empty_windows_does_not_guess(tmp_path, monkeypatch):
    work = tmp_path / "shop"
    work.mkdir()
    monkeypatch.setitem(harness.HARNESSES, "opencode", oc(tmp_path, work, [("ses_new000002", 300, "привет мир")]))
    a, b = ow("@1", work, 100), ow("@2", work, 200)
    assert harness.bind(a, [a, b]) == "" and harness.bind(b, [a, b]) == ""
    sent = [{"w": "@2", "head": deliveries.head("привет мир"), "res": "sent"}]      # пульт отправил это во второе
    assert harness.bind(b, [a, b], lambda: sent) == "ses_new000002"
    assert harness.bind(a, [a, b], lambda: sent) == ""
