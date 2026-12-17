"""Своя история чатов: слабые места, которые нашла независимая рецензия 17.12 (каждое — сначала опыт, потом правка)."""

import sqlite3

import pytest
from test_conversation import (  # noqa: F401 — home: фикстура
    PATH,
    bot,
    call,
    home,
    journal,
    lines,
    queue,
    result,
    u,
    user,
    win,
)

from gas_pult import chat_trash, conversation, projects, transcripts, webapp
from gas_pult.config import Config
from gas_pult.conversation import Ref
from gas_pult.talks import Talks


def kimi(tid, path):
    row = call(tid, "Read", file_path=path)
    row["message"]["model"] = "moonshotai/kimi-k2.7-code"
    return row


def said(t, sid):
    return [x["text"] for x in t.history({}, win(sid))[0] if x["role"] == "user"]


def actions(t, sid):
    return [(r.meta["arg"], r.text) for r in t.store.rows(t.open({}, win(sid))) if r.role == "tool"]


# ---------- номера действий у поставщиков не уникальны ----------
def test_same_action_number_in_two_chats(home):                                    # noqa: F811
    """Kimi нумерует вызовы с нуля в каждом чате: «functions.Read:0». Записи двух чатов не смешиваются."""
    a, b, t = u(), u(), Talks(home / "data")
    journal(a, user("открой зарплаты"), kimi("functions.Read:0", "/a/зарплаты"), result("functions.Read:0", "ТАЙНА-А"))
    journal(b, user("открой погоду"), kimi("functions.Read:0", "/b/погода"), result("functions.Read:0", "солнце"))
    assert actions(t, a) == [("/a/зарплаты", "ТАЙНА-А")] and actions(t, b) == [("/b/погода", "солнце")]
    assert actions(t, a) == [("/a/зарплаты", "ТАЙНА-А")]


def test_same_action_number_twice_in_one_chat(home):                               # noqa: F811
    sid, t = u(), Talks(home / "data")
    first = (user("раз"), kimi("functions.Read:0", "/1"), result("functions.Read:0", "первый"), bot("ок"))
    f = journal(sid, *first)
    assert actions(t, sid) == [("/1", "первый")]
    with open(f, "a", encoding="utf-8") as out:                                    # дочитали позже, другим куском
        out.write(lines(user("два"), kimi("functions.Read:0", "/2"), result("functions.Read:0", "второй")))
    assert actions(t, sid) == [("/1", "первый"), ("/2", "второй")]


# ---------- очередь сообщений ----------
def at(sec):
    return f"2026-12-16T10:01:{sec:06.3f}Z"


def test_two_equal_messages_in_the_queue(home):                                    # noqa: F811
    """«Да» прислали дважды, агент взял первое — второе ждёт, а не исчезает."""
    sid, t = u(), Talks(home / "data")
    f = journal(sid, user("работай"), bot("делаю"), queue("enqueue", "Да", at(0)), queue("enqueue", "Да", at(5)),
                queue("dequeue", ts=at(10)), user("Да", at(10.013)))
    assert said(t, sid) == ["работай", "Да", "Да"]
    with open(f, "a", encoding="utf-8") as out:
        out.write(lines(bot("ок", ts=at(11)), queue("dequeue", ts=at(12)), user("Да", at(12.013))))
    assert said(t, sid) == ["работай", "Да", "Да"]


def test_message_survives_a_crash_right_after_it_was_taken(home):                  # noqa: F811
    """Агента убили между «взял из очереди» и записью сообщения: оно остаётся в ленте — и после перезапуска тоже."""
    sid, t = u(), Talks(home / "data")
    f = journal(sid, user("работай"), bot("делаю"), queue("enqueue", "Отмени заказ", at(0)), queue("dequeue", ts=at(1)))
    assert said(t, sid) == ["работай", "Отмени заказ"]
    with open(f, "a", encoding="utf-8") as out:
        out.write(lines(user("продолжай", "2026-12-16T11:00:00.000Z"), bot("продолжаю", ts="2026-12-16T11:00:05.000Z")))
    assert said(t, sid) == ["работай", "Отмени заказ", "продолжай"]


def test_scheduled_prompt_is_not_a_persons_message(home):                          # noqa: F811
    sid, t = u(), Talks(home / "data")
    journal(sid, user("привет"), bot("здравствуйте"), queue("enqueue", "проверь почту", at(0)),
            queue("dequeue", ts=at(1)), user("проверь почту", at(1), isMeta=True), bot("писем нет", ts=at(9)))
    assert said(t, sid) == ["привет"]
    assert [x["text"] for x in t.history({}, win(sid))[0]] == ["привет", "здравствуйте", "писем нет"]


# ---------- что лежит в базе ----------
def test_no_raw_journal_bytes_in_the_base(home):                                   # noqa: F811
    """Отметка «докуда прочитано» — отпечаток, а не кусок журнала: в нём могли быть ключ или рассуждения модели."""
    sid, t = u(), Talks(home / "data")
    journal(sid, user("а"), {**bot("б"), "zz": "sk-live-ТАЙНЫЙ-ХВОСТ"})
    t.open({}, win(sid))
    raw = b"".join(p.read_bytes() for p in (home / "data").glob("conversations.sqlite3*"))
    assert "ТАЙНЫЙ-ХВОСТ".encode() not in raw and "ТАЙНЫЙ-ХВОСТ" not in str(
        t.store.db().execute("SELECT * FROM session").fetchall())


def test_erased_while_being_read(home, monkeypatch):                               # noqa: F811
    """Чат стёрли, пока другой процесс дочитывал его журнал: назад он не возвращается и в новый чат не пишет."""
    sid, t = u(), Talks(home / "data")
    f = journal(sid, user("тайна"), bot("ответ"))
    (ses,) = t.open({}, win(sid))
    with open(f, "a", encoding="utf-8") as out:
        out.write(lines(user("ещё"), bot("да")))
    parse = conversation.Store._parse

    def slow(data, mid):
        t.store.forget(sid)                                                        # ровно между чтением и записью
        new, = t.store.link(u(), [Ref(u())])
        assert new[1] != ses                                                       # её номер новой не достался
        return parse(data, mid)
    monkeypatch.setattr(conversation.Store, "_parse", staticmethod(slow))
    assert t.store.sync_claude(ses, f) == 0
    assert not t.store.db().execute("SELECT 1 FROM message").fetchall()
    assert t.store.link(sid, [Ref(sid)]) == []


def test_erased_between_check_and_write(home):                                     # noqa: F811
    t, sid = Talks(home / "data"), u()
    real = t.store.tx

    def late():
        con = sqlite3.connect(t.store.file)                                        # другой процесс успел стереть
        con.execute("INSERT OR IGNORE INTO gone (sid, at) VALUES (?, 1)", (sid,))
        con.commit()
        con.close()
        return real()
    t.store.db()
    t.store.tx = late
    assert t.store.link(sid, [Ref(sid)]) == []
    assert not t.store.db().execute("SELECT 1 FROM session WHERE sid = ?", (sid,)).fetchone()


# ---------- журналы других агентов ----------
def test_other_agents_replies_are_updated_and_never_shortened(home):               # noqa: F811
    st = Talks(home / "data").store
    (_, ses), = st.link("c", [Ref("c", "codex")])
    ask = {"role": "user", "text": "статус?", "ts": "1"}

    def sync(text):
        st.sync_items(ses, [ask, {"role": "assistant", "text": text, "ts": "2"}], "gpt")
        return st.rows([ses])[-1].text
    assert sync("Оплачено") == "Оплачено" and sync("Отменено") == "Отменено"        # та же длина, другой смысл
    assert sync("Отменено: нет денег") == "Отменено: нет денег"
    assert sync("Отменено") == "Отменено: нет денег"                                # прочитано раньше, чем у нас


def test_old_replies_are_not_credited_to_the_current_model(home):                  # noqa: F811
    st = Talks(home / "data").store
    (_, ses), = st.link("c", [Ref("c", "codex")])
    items = [{"role": r, "text": f"{r}{n}", "ts": str(n)} for n, r in enumerate(("user", "assistant") * 2)]
    st.sync_items(ses, items, "gpt-новая")
    assert [r.model for r in st.rows([ses]) if r.role == "assistant"] == ["", "gpt-новая"]


# ---------- корзина ----------
@pytest.fixture
def panel(home, monkeypatch):                                                      # noqa: F811
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(home / "data"))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    monkeypatch.setattr(p.tmux, "windows", lambda: [])
    monkeypatch.setattr(p, "claude_homes", lambda: [None])
    return p


def two_sessions(p):
    """Чат, где сменили модель: прежняя сессия ``a``, нынешняя ``b``."""
    a, b = u(), u()
    journal(a, user("старое дело"), bot("ответ"))
    journal(b, user("новое дело"), bot("ответ"))
    p.projects.supersede(a, b, "")
    p.talks.open(p.projects.read(), win(b))
    return a, b


def test_erasing_an_old_session_keeps_the_living_chat(panel, monkeypatch):
    a, b = two_sessions(panel)
    transcripts.current(PATH, None, a).unlink()
    monkeypatch.setattr(chat_trash, "purge", lambda *x: [f"-work-shop__{a}"])
    panel.purge_trash()
    assert [x["text"] for x in panel.talks.history(panel.projects.read(), win(b))[0] if x["role"] == "user"] == [
        "старое дело", "новое дело"]


def test_deleted_chat_takes_all_its_sessions(panel):
    """Удалили чат, где меняли модель: в корзину уходят все его журналы, «Вернуть» возвращает все, через 30 дней
    стираются все — и из истории пульта."""
    a, b = two_sessions(panel)
    data, d = panel.cfg.data, panel.projects.read()
    files = {x: transcripts.current(PATH, None, x) for x in (a, b)}
    (files[a].with_suffix("") / "subagents").mkdir(parents=True)
    c = panel.window_chat(d, win(b))
    assert c.files == [files[a], files[b]]
    rec = chat_trash.put(data, files[b], "чат", "", c.files[:-1])
    assert not any(f.exists() for f in files.values()) and not files[a].with_suffix("").exists()
    chat_trash.restore(data, rec["id"])
    assert all(f.exists() for f in files.values()) and (files[a].with_suffix("") / "subagents").is_dir()
    chat_trash.put(data, files[b], "чат", "", c.files[:-1])
    panel.projects.set_chat(b, "", hidden=True)
    assert len(panel.purge_trash(now=2e9)) == 1
    con = panel.talks.store.db()
    assert not con.execute("SELECT 1 FROM message").fetchall()
    assert con.execute("SELECT count(*) FROM gone").fetchone() == (2,)


# ---------- лента ----------
def test_feed_version_changes_when_an_older_session_is_linked(panel):
    """Codex получает свою сессию после первого ответа: журнал тот же, а лента уже другая — страница перечитает."""
    a, b = u(), u()
    journal(a, user("до"), bot("ответ"))
    journal(b, user("после"), bot("ответ"))
    w = win(b)
    before = panel.chat_rev(w)
    panel.projects.supersede(a, b, "")
    after = panel.chat_rev(w)
    assert before and after != before and after.split("-")[0] != before.split("-")[0]


def test_link_to_another_chat_is_ignored():
    d = {"sessions": {"x": {"chat_id": "X"}, "b": {"chat_id": "A", "replaced_from": "a"},
                      "a": {"chat_id": "A", "replaced_from": "x", "replaced_by": "b"}}}
    assert projects.chain(d, "b") == ["a", "b"]
