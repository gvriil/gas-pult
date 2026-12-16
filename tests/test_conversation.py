"""Своя история чата (conversation.py, talks.py; P0 16.12): чат не зависит от журнала поставщика.

Журналы — синтетические, в формате Claude Code 2.1. Сверка на настоящих журналах сервера (169 журналов, 19 001 реплика,
0 расхождений с прежней лентой) — docs/adr/0003-chat-independent-of-provider.md."""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import conversation, harness, projects, talks, transcripts, webapp
from gas_pult.config import Config
from gas_pult.conversation import Ref, Store

PATH = "/work/shop"


def u() -> str:
    return str(uuid.uuid4())


def user(text, ts="2026-12-16T10:00:00.000Z", **kw):
    return {"type": "user", "uuid": u(), "timestamp": ts, "message": {"role": "user", "content": text}, **kw}


def bot(text, model="claude-opus-5-5", ts="2026-12-16T10:00:05.000Z", mid="", **kw):
    return {"type": "assistant", "uuid": u(), "timestamp": ts,
            "message": {"id": mid or u(), "role": "assistant", "model": model, "usage": {"input_tokens": 10,
                        "output_tokens": 5}, "content": [{"type": "text", "text": text}]}, **kw}


def call(tid, name="Bash", **arg):
    return {"type": "assistant", "uuid": u(), "timestamp": "2026-12-16T10:00:06.000Z",
            "message": {"id": u(), "role": "assistant", "model": "claude-opus-5-5",
                        "content": [{"type": "thinking", "thinking": "тайные рассуждения"},
                                    {"type": "tool_use", "id": tid, "name": name, "input": arg}]}}


def result(tid, text, error=False):
    block = {"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": error}
    return {"type": "user", "uuid": u(), "timestamp": "2026-12-16T10:00:07.000Z",
            "message": {"role": "user", "content": [block]}}


def queue(op, text="", ts="2026-12-16T10:01:00.000Z"):
    return {"type": "queue-operation", "operation": op, "timestamp": ts, **({"content": text} if text else {})}


def queued(text, ts="2026-12-16T10:01:02.000Z"):
    return {"type": "attachment", "uuid": u(), "timestamp": ts,
            "attachment": {"type": "queued_command", "prompt": text, "commandMode": "prompt"}}


def lines(*rows) -> str:
    return "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv(conversation.ENV, raising=False)
    (tmp_path / "data").mkdir()
    return tmp_path


def journal(sid, *rows) -> Path:
    d = transcripts.project_dir(PATH)
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{sid}.jsonl"
    f.write_text(lines(*rows), encoding="utf-8")
    return f


def win(sid, **kw):
    return {"id": "@1", "path": PATH, "harness": "claude", "sid": sid, **kw}


def texts(items):
    return [(x["role"], x["text"]) for x in items]


def say(t, d, w):
    return texts(t.history(d, w)[0])


# ---------- импорт ----------
def test_feed_equals_the_journal_feed(home):
    """Лента из базы — та же, что из журнала: инструменты не рвут ответ, служебные вставки рвут."""
    sid = u()
    f = journal(sid, user("привет"), bot("сейчас"), call("t1", command="ls"), result("t1", "a.txt"), bot("готово"),
                user("<task-notification>x</task-notification>"), bot("фон закончил"), user("спасибо"))
    t = talks.Talks(home / "data")
    items, more = t.history({}, win(sid))
    old = transcripts.history("", file=f)[0]
    assert items == old and not more
    assert texts(items) == [("user", "привет"), ("assistant", "сейчас\n\nготово"), ("assistant", "фон закончил"),
                            ("user", "спасибо")]


def test_queue_is_not_lost(home):
    """Сообщение, отправленное во время ответа, у старых версий есть только в «очереди» — в истории оно есть."""
    sid = u()
    f = journal(sid, user("сделай"), bot("делаю"), queue("enqueue", "и ещё вот это"), bot("ага"),
                queue("remove", "и ещё вот это"), bot("учёл"), queue("enqueue", "потом"), queue("dequeue"),
                user("потом"), bot("сделал"), queue("enqueue", "жду"))
    t = talks.Talks(home / "data")
    items = t.history({}, win(sid))[0]
    assert items == transcripts.history("", file=f)[0]
    assert [(x["text"], x.get("queued")) for x in items if x["role"] == "user"] == [
        ("сделай", None), ("и ещё вот это", "read"), ("потом", None), ("жду", "wait")]


@pytest.mark.parametrize("copy_first", [False, True])
def test_queued_message_once_in_any_import_order(home, copy_first):
    """В копии журнала очереди нет, есть только запись «прочитано по ходу»: порядок импорта не должен её задвоить."""
    old, new, q = u(), u(), queued("по ходу")
    a = journal(old, user("старт"), bot("иду"), queue("enqueue", "по ходу"), queue("remove", "по ходу"), q, bot("ок"))
    b = journal(new, q, bot("дальше"))
    st = Store(home / "data")
    ids = [i for _, i in st.link(old, [Ref(old), Ref(new)])]
    for i, f in sorted(zip(ids, (a, b), strict=True), reverse=copy_first):
        st.sync_claude(i, f)
    assert [x["text"] for x in st.feed(ids)].count("по ходу") == 1


def test_secrets_and_thinking_do_not_get_in(home):
    sid, key = u(), "sk-ant-" + "api03-" + "A1b2C3d4" * 6
    journal(sid, user(f"ключ {key}"), call("t1", command=f"curl -H 'x-api-key: {key}'"), result("t1", key), bot("ок"))
    t = talks.Talks(home / "data")
    t.history({}, win(sid))
    t.store.db().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    raw = t.store.file.read_bytes()
    assert key.encode() not in raw and "тайные рассуждения".encode() not in raw
    assert t.store.file.stat().st_mode & 0o777 == 0o600


def test_tool_calls_keep_their_outcome(home):
    """Вызов инструмента с итогом и без: без итога — результат действия неизвестен."""
    sid = u()
    journal(sid, user("пуш"), call("t1", command="git push"), result("t1", "rejected", error=True),
            call("t2", command="x"))
    t = talks.Talks(home / "data")
    ids = t.open({}, win(sid))
    done, unknown = t.store.rows(ids, ("tool",))
    assert done.meta["name"] == "Bash" and done.meta["arg"] == "git push" and done.text == "rejected"
    assert done.meta["error"] == 1 and done.meta["done"] and "done" not in unknown.meta


def test_usage_counted_once_per_answer(home):
    sid, mid = u(), "msg_1"
    journal(sid, user("а"), bot("1", mid=mid), bot("2", mid=mid), bot("3", mid="msg_2"))
    t = talks.Talks(home / "data")
    rows = t.store.rows(t.open({}, win(sid)), ("assistant",))
    assert [r.meta.get("usage") for r in rows] == [{"in": 10, "out": 5}, None, {"in": 10, "out": 5}]


def test_increment_partial_line_and_repeat(home):
    """Дочитываем только новое; недописанная строка ждёт; повтор ничего не меняет."""
    sid = u()
    f = journal(sid, user("раз"), bot("два"))
    t = talks.Talks(home / "data")
    assert len(say(t, {}, win(sid))) == 2
    tail = lines(user("три"))
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(tail[:30])
    assert len(say(t, {}, win(sid))) == 2
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(tail[30:])
    assert say(t, {}, win(sid))[-1] == ("user", "три")
    n = t.store.check()["messages"]
    assert len(say(t, {}, win(sid))) == 3 and t.store.check()["messages"] == n == 3


def test_import_is_exactly_once_across_processes(home):
    """Бот и панель читают один журнал: второй видит, что отметка ушла, и не пишет повторно."""
    sid = u()
    f = journal(sid, *[x for k in range(50) for x in (user(f"в{k}"), bot(f"о{k}"))])
    a, b = Store(home / "data"), Store(home / "data")
    ses = a.link(sid, [Ref(sid)])[0][1]
    rows, owner, _ = b._parse(f.read_bytes(), "")                    # второй процесс разобрал журнал раньше записи
    assert a.sync_claude(ses, f) == 100
    st = f.stat()
    assert b._write(ses, rows, (0, 0), (st.st_ino, st.st_size, b""), owner, True) == -1
    assert a.check()["messages"] == 100 and a.check()["mismatch"] == 0


def test_parallel_import_processes(home):
    """Четыре процесса сразу — записи ровно по одному разу."""
    sid = u()
    f = journal(sid, *[x for k in range(300) for x in (user(f"в{k}"), bot("о" * 2000))])
    Store(home / "data").link(sid, [Ref(sid)])
    code = ("import sys; from pathlib import Path; from gas_pult.conversation import Store; "
            f"Store(Path({str(home / 'data')!r})).sync_claude(1, Path({str(f)!r}))")
    env = {**os.environ, "PYTHONPATH": str(Path(conversation.__file__).parents[1])}
    ps = [subprocess.Popen([sys.executable, "-c", code], env=env) for _ in range(4)]
    assert [p.wait(60) for p in ps] == [0] * 4
    c = Store(home / "data").check()
    assert c["messages"] == 600 and c["mismatch"] == c["orphans"] == c["broken"] == 0 and c["integrity"] == "ok"


# ---------- чат по всем сессиям ----------
def chat(home, *pairs):
    """Цепочка журналов одного чата через настоящий ``projects.Store``."""
    st = projects.Store(home / "data" / "projects.json", str(home))
    for a, b in pairs:
        st.supersede(a, b)
    return st.read()


def test_history_survives_account_copy(home):
    """Штатная копия Claude Code переносит только конец разговора; в чате видно всё, повторов нет."""
    old, new = u(), u()
    early = [user("начало"), bot("давно"), user("середина"), bot("и это")]
    late = [user("конец"), bot("последнее")]
    journal(old, *early, *late)
    journal(new, *late, user("после копии"), bot("продолжаю"))
    t, d = talks.Talks(home / "data"), chat(home, (old, new))
    assert [x[1] for x in say(t, d, win(new))] == ["начало", "давно", "середина", "и это", "конец", "последнее",
                                                   "после копии", "продолжаю"]
    assert projects.chat_id_of(d, new) == old


def test_history_survives_lost_journal(home):
    """T04: журнал поставщика удалён — история чата на месте, потеря отмечена."""
    old, new = u(), u()
    f = journal(old, user("важное"), bot("решение: вариант Б"))
    g = journal(new, user("дальше"), bot("ок"))
    t, d = talks.Talks(home / "data"), chat(home, (old, new))
    before = say(t, d, win(new))
    f.unlink()
    g.unlink()
    again = talks.Talks(home / "data")                                # и после перезапуска
    assert say(again, d, win(new)) == before and len(before) == 4
    assert again.store.check()["lost"] == 2


def test_rewritten_journal_never_shrinks_history(home):
    """Журнал переписан или укорочен программой поставщика — наши записи остаются, новые добавляются."""
    sid, keep = u(), user("второе")
    f = journal(sid, user("первое"), bot("ответ"), keep)
    t = talks.Talks(home / "data")
    assert len(say(t, {}, win(sid))) == 3
    tmp = f.with_suffix(".new")
    tmp.write_text(lines(keep, bot("новое")), encoding="utf-8")
    os.replace(tmp, f)
    assert [x[1] for x in say(t, {}, win(sid))] == ["первое", "ответ", "второе", "новое"]


def test_agent_change_keeps_one_chat(home, monkeypatch):
    """T02: Claude → Codex → Claude. Разные программы и журналы — одна лента и один номер чата."""
    a, b, c = u(), u(), u()
    items = [{"role": "user", "text": "теперь ты", "ts": "2026-12-16 11:00"},
             {"role": "assistant", "text": "принял", "ts": "2026-12-16 11:01"}]
    fake = SimpleNamespace(name="codex", title="Codex", revision=lambda *a, **k: f"r{len(items)}{items[-1]['text']}",
                           history=lambda *a, **k: (list(items), False), last_model=lambda *a, **k: "gpt-5.5")
    monkeypatch.setitem(harness.HARNESSES, "codex", fake)
    journal(a, user("старт"), bot("веду"))
    journal(c, user("снова ты"), bot("вернулся"))
    t, d = talks.Talks(home / "data"), chat(home, (a, b), (b, c))
    codex = {**win(b), "harness": "codex"}
    assert [x[1] for x in say(t, d, codex)] == ["старт", "веду", "теперь ты", "принял"]
    items[-1]["text"] = "принял, делаю"                              # ответ растёт — не дублируется
    assert say(t, d, codex)[-1] == ("assistant", "принял, делаю") and len(say(t, d, codex)) == 4
    assert [x[1] for x in say(t, d, win(c))] == ["старт", "веду", "теперь ты", "принял, делаю", "снова ты", "вернулся"]
    models = [r.model for r in t.store.rows(t.open(d, win(c)), ("assistant",))]
    assert models == ["claude-opus-5-5", "gpt-5.5", "claude-opus-5-5"]
    assert {projects.chat_id_of(d, s) for s in (a, b, c)} == {a}


def test_pages_go_back_through_all_sessions(home):
    old, new = u(), u()
    journal(old, *[x for k in range(30) for x in (user(f"в{k}"), bot(f"о{k}"))])
    journal(new, user("новое"), bot("ответ"))
    t, d = talks.Talks(home / "data"), chat(home, (old, new))
    items, more = t.history(d, win(new), limit=10)
    assert more and [x["i"] for x in items] == list(range(52, 62)) and items[-1]["text"] == "ответ"
    items, more = t.history(d, win(new), limit=100, before=52)
    assert not more and items[0]["text"] == "в0" and len(items) == 52


def test_chain_order_and_side_copies():
    d = {"sessions": {"a": {"chat_id": "a", "replaced_by": "c"}, "b": {"chat_id": "a", "replaced_by": "c"},
                      "c": {"chat_id": "a", "replaced_from": "b", "replaced_by": "d"},
                      "d": {"chat_id": "a", "replaced_from": "c"}, "x": {"chat_id": "x"}}}
    assert projects.chain(d, "a") == projects.chain(d, "d") == ["b", "a", "c", "d"]
    assert projects.chain(d, "x") == ["x"] and projects.chain({}, "n") == ["n"] and projects.chain({}, "") == []
    ring = {"a": {"replaced_by": "b", "replaced_from": "b"}, "b": {"replaced_by": "a", "replaced_from": "a"}}
    assert set(projects.chain({"sessions": ring}, "a")) == {"a", "b"}


def test_late_link_moves_sessions_into_the_chat(home):
    """Копию узнали позже: её записи переезжают в чат, а не теряются и не двоятся."""
    old, new = u(), u()
    tail = user("общее")
    journal(old, user("раньше"), tail)
    journal(new, tail, bot("новое"))
    t = talks.Talks(home / "data")
    say(t, {}, win(old))
    say(t, {}, win(new))
    assert t.store.check()["conversations"] == 2
    assert [x[1] for x in say(t, chat(home, (old, new)), win(new))] == ["раньше", "общее", "новое"]


def test_chat_is_one_while_the_list_lags(home):
    """T20: модель сменил бот, список чатов у панели ещё прежний — лента целая, чат не раздваивается."""
    old, new = u(), u()
    journal(old, user("раньше"))
    journal(new, user("теперь"))
    t = talks.Talks(home / "data")
    t.open(chat(home, (old, new)), win(new))
    assert say(t, {}, win(new)) == [("user", "раньше"), ("user", "теперь")]
    assert say(t, {}, win(old)) == [("user", "раньше")] and t.store.check()["conversations"] == 1


def test_panel_sees_what_another_process_wrote(tmp_path, monkeypatch):
    """Список чатов пишут панель, бот и скрипты: панель видит чужую запись сразу, а не через полминуты."""
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    monkeypatch.setattr(p.tmux, "windows", list)
    monkeypatch.setattr(p.pult, "projects", list)
    old, new = u(), u()
    p.projects.set_chat(old, "", title="Отчёт")
    assert p.project_data()["sessions"][old]["title"] == "Отчёт"
    projects.Store(p.projects.file, str(tmp_path)).supersede(old, new, "")
    assert projects.chat_id_of(p.project_data(), new) == old
    assert p.project_data() is p.project_data()                            # файл не менялся — не перечитываем


def test_spaces_stay_in_their_folder(home):
    """T25: переписка изолированного пространства в базу владельца не попадает."""
    t = talks.Talks(home / "data")
    assert t.history({}, win(u(), space="demo-1")) is None and not t.store.file.exists()


def test_members_are_marked(home):
    sid, mine = u(), home / "data" / "people" / "777" / "claude"
    d = transcripts.project_dir(PATH, mine)
    d.mkdir(parents=True)
    (d / f"{sid}.jsonl").write_text(lines(user("моё")), encoding="utf-8")
    t = talks.Talks(home / "data")
    assert say_home(t, sid, mine) == [("user", "моё")]
    assert t.store.db().execute("SELECT scope FROM conversation").fetchall() == [("member:777",)]
    assert talks.homes(home / "data") == [None, mine]


def say_home(t, sid, home_dir):
    return texts(t.history({}, win(sid), home_dir)[0])


# ---------- выключатель, сбой, удаление ----------
def test_switch_off_and_broken_base_fall_back(home, monkeypatch, capsys):
    sid = u()
    journal(sid, user("привет"))
    t = talks.Talks(home / "data")
    monkeypatch.setenv(conversation.ENV, "0")
    assert t.history({}, win(sid)) is None and not t.store.file.exists()
    monkeypatch.delenv(conversation.ENV)
    t.store.file.write_bytes(b"not a database, not a database" * 50)
    assert t.history({}, win(sid)) is None and "история чата" in capsys.readouterr().err


def test_forget_erases_and_does_not_come_back(home):
    """Корзина стёрла чат окончательно: записей нет, повторный импорт их не возвращает, соседний чат цел."""
    old, new, other = u(), u(), u()
    shared = user("общее с веткой")
    journal(old, user("секретный разговор"), shared)
    journal(new, shared, bot("конец"))
    journal(other, shared, user("ветка"))
    t, d = talks.Talks(home / "data"), chat(home, (old, new))
    t.import_all(d)
    assert t.store.forget(old) == 2
    t.import_all(d)
    t.store.db().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert t.store.sessions(old) == [] and t.open(d, win(new)) == []
    assert say(t, d, win(other)) == [("user", "общее с веткой"), ("user", "ветка")]
    assert t.store.check()["orphans"] == 0


def test_import_all_takes_recovered_and_skips_batch(home, tmp_path):
    """T23: чаты, начатые до появления своей истории, и журналы, восстановленные из архива."""
    live, lost, batch = u(), u(), u()
    journal(live, user("живой"), bot("да"))
    journal(batch, {**user("плановое"), "entrypoint": "sdk-cli"})
    extra = tmp_path / "archive" / "2026-12-12" / "-work-shop"
    extra.mkdir(parents=True)
    (extra / f"{lost}.jsonl").write_text(lines(user("стёртый"), bot("нашёлся")), encoding="utf-8")
    t = talks.Talks(home / "data")
    assert t.import_all({}, extra=tmp_path / "archive") == {"chats": 2, "sessions": 2, "new": 4}
    assert t.import_all({}, extra=tmp_path / "archive")["new"] == 0
    assert [x["text"] for x in t.page([s["id"] for s in t.store.sessions(lost)])[0]] == ["стёртый", "нашёлся"]


def test_keep_journals_sets_once_and_respects_choice(tmp_path):
    f = tmp_path / "settings.json"
    f.write_text('{"model": "opus"}', encoding="utf-8")
    assert talks.keep_journals(tmp_path) and json.loads(f.read_text()) == {"model": "opus", "cleanupPeriodDays": 3650}
    assert len(list(tmp_path.glob("settings.json.bak-*"))) == 1 and not talks.keep_journals(tmp_path)
    f.write_text('{"cleanupPeriodDays": 7}', encoding="utf-8")
    assert not talks.keep_journals(tmp_path) and json.loads(f.read_text()) == {"cleanupPeriodDays": 7}
    assert not talks.keep_journals(tmp_path / "нет такой папки")


def test_one_import_at_a_time(tmp_path):
    with talks.alone(tmp_path) as first, talks.alone(tmp_path) as second:
        assert first and not second


def test_newer_base_is_left_alone(home):
    """Откат версии: база с большим номером схемы открывается и не мигрирует назад."""
    st = Store(home / "data")
    st.db().execute("PRAGMA user_version = 99")
    again = Store(home / "data")
    assert again.db().execute("PRAGMA user_version").fetchone()[0] == 99 and again.check()["integrity"] == "ok"
