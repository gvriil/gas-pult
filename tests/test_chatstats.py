"""Показатели чатов по своей истории (chatstats.py): исходы ходов, скорость, смены модели. Журналы — синтетические."""

import json
import time
from datetime import UTC, datetime

import pytest
from test_continuation import KEY, KIMI, NEW, go, home, owned, state_ok  # noqa: F401 — home: фикстура
from test_conversation import bot, call, journal, result, u, user, win

from gas_pult import chatstats, cli, outbox, projects
from gas_pult.conversation import Ref
from gas_pult.talks import Talks


def at(sec: float) -> str:
    """Время журнала: ``sec`` секунд от «час назад»."""
    return datetime.fromtimestamp(T0 + sec, UTC).isoformat().replace("+00:00", "Z")


T0 = time.time() - 3600


def when(row, sec):
    return {**row, "timestamp": at(sec)}


def fail(text):
    return bot(text, "<synthetic>", isApiErrorMessage=True)


@pytest.fixture
def chat(home):                                                                    # noqa: F811
    """Чат из семи ходов: ответ, отказ, остановка, обрыв, молчание, ответ по ходу работы, ещё один ответ."""
    sid = u()
    rows = [when(user("первый"), 0), when(bot("ответ"), 4),
            when(user("второй"), 100), when(fail("API Error: 402 Insufficient balance"), 101),
            when(user("третий"), 200), when(bot("начал"), 203), when(user("[Request interrupted by user]"), 205),
            when(user("четвёртый"), 300), when(call("t1", command="make"), 310),
            when(user("пятый"), 400),
            when(user("шестой"), 500), when(call("t2", command="ls"), 502), when(result("t2", "a.txt"), 503),
            when(bot("готово"), 506),
            when(user("седьмой"), 600), when(bot("да"), 630)]
    journal(sid, owned(NEW), *rows)
    t = Talks(home / "data")
    t.open({}, win(sid))
    return home, sid, t


def test_how_turns_end(chat):
    home, sid, t = chat                                                            # noqa: F811
    got = chatstats.turns(t.store.db(), sid)
    assert [x.end for x in got] == ["done", "failed", "stopped", "cut", "silent", "done", "done"]
    assert got[1].error == "balance" and got[0].first == pytest.approx(4, abs=0.01) and got[5].tools == 1
    assert got[3].open == [("Bash", "make")] and got[0].model == "claude-opus-5-5" and not got[1].model
    r = chatstats.stats(home / "data", days=1)
    assert r["turns"] == 7 and r["ends"]["done"] == 3 and r["errors"] == {"balance": 1}
    assert r["no_answer"] == round(3 / 7, 4) and r["providers"]["claude"]["first_p90"] == 30
    assert chatstats.stats(home / "data", days=1, now=time.time() + 5 * 86400)["turns"] == 0      # вне периода
    text = chatstats.report(r)
    assert "ответ получен: 3 из 7" in text and "закончились деньги — 1" in text
    assert "первый" not in text and "make" not in text                             # слов разговора в отчёте нет


def test_running_turn_is_not_a_failure(home):                                      # noqa: F811
    sid, now = u(), datetime.fromtimestamp(time.time() - 60, UTC).isoformat()
    journal(sid, {**user("только что"), "timestamp": now}, {**call("t9", command="sleep"), "timestamp": now})
    t = Talks(home / "data")
    t.open({}, win(sid))
    assert [x.end for x in chatstats.turns(t.store.db(), sid)] == ["running"]
    assert chatstats.stats(home / "data")["no_answer"] is None


@pytest.mark.parametrize("profile, model, real, same", [
    ("openrouter", KIMI, KIMI, True), ("openrouter", KIMI, "moonshotai/kimi-k2.7-code[1m]", True),
    ("openrouter", KIMI, "claude-opus-5-5", False), ("zai", "", "glm-5.3", True), ("zai", "", "claude-opus-5-5", False),
    ("claude", "", "claude-sonnet-5-5", True), ("claude", "sonnet", "claude-sonnet-5-5", True),
    ("claude", "claude-opus-5-5", "claude-sonnet-5-5", False), ("fcc", "", "что-то-своё", True)])
def test_is_it_the_model_the_person_chose(profile, model, real, same):
    assert chatstats.same_model(profile, model, real) is same


def test_switches_are_measured(home, capsys, monkeypatch):                         # noqa: F811
    """Смена: историю передали, ответила выбранная модель; чужой ответ и повтор действия видны в отчёте."""
    first = sid = u()
    journal(sid, owned(NEW), when(user("Дело"), 0), when(call("x1", command="pay --once"), 5))
    # выбрали Kimi — она повторила действие с неизвестным итогом; выбрали GLM — ответил Claude
    steps = (("openrouter", KIMI, KIMI, [when(call("y0", command="pay --once"), 30)]),
             ("zai", "", "claude-opus-5-5", []))
    for k, (profile, model, real, again) in enumerate(steps):
        step, c, d = go(home, sid, profile, state_ok(), model=model)
        step.carry()
        step.join()
        sid = step.sid
        said, got = when(user(f"вопрос {k}"), 20 + 100 * k), when(bot("ответ", real), 40 + 100 * k)
        journal(sid, owned(KEY), said, *again, got)
        c.talks.open(d.read(), win(sid))
        assert projects.chat_id_of(d.read(), sid) == first != sid
    r = chatstats.stats(home / "data", days=1)
    s = r["switches"]
    assert (s["all"], s["tried"], s["ok"], s["with_context"], s["mismatch"], s["repeated"]) == (2, 2, 2, 2, 1, 1)
    text = chatstats.show(home / "data", first)
    assert "НЕ ТА МОДЕЛЬ" in text and KIMI in text and text.count("claude ") >= 3 and "Дело" not in text
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(home / "data"))
    cli.main(["chats", "show", sid])                                               # id любой сессии — тот же чат
    assert f"Чат {first}" in capsys.readouterr().out
    cli.main(["chats", "stats", "--days", "1", "--json"])
    assert json.loads(capsys.readouterr().out)["switches"]["mismatch"] == 1


def test_delivery_is_counted(chat):
    home, *_ = chat                                                                # noqa: F811
    outbox.accept(home / "data", "m1", "привет", wid="@1")
    assert chatstats.stats(home / "data")["sent"] == {"accepted": 1}


def test_one_chat_tells_who_asked_and_what_it_cost(home):                          # noqa: F811
    """Разбор сбоя (§12 задания): кто прислал, чей вход, действия, токены, цена. Слов разговора в выводе нет."""
    sid, one, two = u(), bot("вот", "claude-haiku-5-5", mid="msg_1"), bot("вот", KIMI, mid="msg_AbCd1234")
    for row in (one, two):
        row["message"]["usage"] = {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 9000}
    journal(sid, owned(NEW), when(user("где накладная?"), 0), when(call("t1", command="ls"), 1),
            when(result("t1", "a"), 2), when(one, 3), when(user("а счёт?"), 50), when(two, 52))
    data = home / "data"
    Talks(data).open({}, win(sid))
    outbox.accept(data, "m1", "где накладная?", chat_id=sid, uid=7, src="panel")
    outbox.accept(data, "m2", "где накладная?", chat_id="другой-чат", uid=8)
    (data / "openrouter-costs.json").write_text(json.dumps({"gen-1797476410-AbCd1234": 0.5, "gen-1797476411-x": None}))
    text = chatstats.show(data, sid)
    first, second = text.splitlines()[-2:]
    assert "от 7 (panel)" in first and "действий 1 (Bash 1)" in first and "токенов 10k → 100" in first
    assert "≈ $0.00" in first and "от —" in second and "≈ $0.500" in second      # счёт, а не оценка
    assert "аккаунт Claude " in text and NEW not in text                           # отметка, а не сам аккаунт
    assert "накладная" not in text and "счёт" not in text
    got = chatstats.stats(data, days=1)["providers"]
    assert got["openrouter"]["usd"] == 0.5 and "≈ $0.50 по ценам API" in chatstats.report(chatstats.stats(data, days=1))
    (data / "openrouter-costs.json").write_text("не json")
    assert chatstats.bills(data) == {}


def test_other_agent_answers_for_itself(home, monkeypatch):                        # noqa: F811
    """Claude → Codex → GLM (настоящий прогон 17.12): ответ Codex на просьбу пульта не приписан прежнему ходу, время
    «до минуты, UTC» не сдвигает смену, «ответила» — та модель, которую выбрали."""
    conv, sid, cdx, glm = u(), u(), u(), u()
    st = Talks(home / "data").store
    T = lambda sec: datetime.fromtimestamp(T0 + sec, UTC)                          # noqa: E731
    minute = lambda sec: T(sec).strftime("%Y-%m-%d %H:%M")                         # noqa: E731
    refs = [Ref(sid, "claude", "/p"), Ref(cdx, "codex", "/p"), Ref(glm, "claude", "/p")]
    a, c, g = (i for _, i in st.link(conv, refs))
    say = lambda role, text, ts, model="": {"role": role, "text": text, "ts": ts, "model": model}      # noqa: E731
    put(st, a, [say("user", "код склада?", at(0)), say("assistant", "К-17", at(2), "claude-haiku-5-5")])
    put(st, c, [say("mark", "[Пульт: чат продолжает другой агент]", minute(100)),
                say("assistant", "Прочитаю переписку", minute(100), "gpt-6.3-astra"),
                say("user", "а ворота?", minute(130)), say("assistant", "третьи", minute(130), "gpt-6.3-astra")])
    put(st, g, [say("user", "повтори", at(300)), say("assistant", "К-17, третьи", at(303), "glm-5.3")])
    monkeypatch.setattr(time, "time", lambda: T0 + 90)
    st.switched(conv, sid, "", "agent", "codex", "", "1", {"messages": 2})
    monkeypatch.setattr(time, "time", lambda: T0 + 290)
    st.switched(conv, cdx, glm, "agent", "zai", "", "1", {"messages": 4})
    monkeypatch.setattr(time, "time", lambda: T0 + 3600)
    r = chatstats.stats(home / "data", days=1)
    assert r["turns"] == 3 and {k: v["turns"] for k, v in r["providers"].items()} == {"claude": 1, "codex": 1, "zai": 1}
    assert (r["switches"]["ok"], r["switches"]["tried"], r["switches"]["mismatch"]) == (2, 2, 0)
    done = chatstats.turns(st.db(), conv)
    assert [m["answered_by"] for m in chatstats.switches(st.db(), conv, 0, done)] == ["gpt-6.3-astra", "glm-5.3"]
    assert abs(done[1].at - (T0 + 100)) < 60                                       # а не на час раньше


def put(st, ses: int, rows: list[dict]):
    """Записи сессии — сразу в историю, как их кладёт разбор журнала."""
    con = st.db()
    with con:
        for n, r in enumerate(rows):
            i = con.execute("INSERT INTO message (key, role, text, ts, model) VALUES (?, ?, ?, ?, ?)",
                            (f"{ses}-{n}", r["role"], r["text"], r["ts"], r["model"])).lastrowid
            con.execute("INSERT INTO entry (session, pos, msg) VALUES (?, ?, ?)", (ses, n, i))
