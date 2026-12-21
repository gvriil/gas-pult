"""Связь с человеком и обратная связь (T129, шаг 1б).

Каналы, обращение, ответ, календарь, заметка, повтор. Данные — выдуманные."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from gas_pult import taskcontact as tk
from gas_pult import taskcore as tc

NOW = datetime(2027, 1, 15, 9, 0, tzinfo=UTC)
TS = NOW.timestamp()


def person(**kw):
    return tk.clean_contact({"channels": [{"kind": "whatsapp", "value": "+7 999 000-00-01"},
                                          {"kind": "telegram", "value": "@test_user"},
                                          {"kind": "email", "value": "Test@Example.COM"}], **kw})


# ---------- каналы ----------

def test_channels_are_validated_and_normalised():
    c = person(preferred="telegram")
    got = [x["kind"] for x in tk.order_channels(c)]                         # предпочтительный — первым
    assert got == ["telegram", "whatsapp", "email"]
    assert c["channels"][0]["value"] == "+79990000001" and c["channels"][2]["value"] == "Test@example.com"
    assert person()["preferred"] == "whatsapp"                                  # не указан — первый подключённый
    for bad in ({"kind": "whatsapp", "value": "89990000001"}, {"kind": "telegram", "value": "@ab"},
                {"kind": "email", "value": "a@b"}, {"kind": "icq", "value": "1"}, {"kind": "max", "value": " "},
                {"kind": "email", "value": "a@b.ru, c@d.ru"}):
        with pytest.raises(ValueError):
            tk.clean_channel(bad)
    with pytest.raises(ValueError, match="по одному"):
        tk.clean_contact({"channels": [{"kind": "sms", "value": "+79990000001"},
                                       {"kind": "sms", "value": "+79990000002"}]})
    with pytest.raises(ValueError, match="не подключён"):
        tk.clean_contact({"channels": [], "preferred": "sms"})
    assert tk.clean_contact({"channels": [{"kind": "telegram", "value": "+79990000001"}]})["channels"][0]["value"] \
        == "+79990000001"                                                       # Telegram по телефону тоже можно


def test_quiet_hours_cross_midnight_and_zone():
    c = person(quiet={"from": "22:00", "to": "08:00", "tz": "Europe/Moscow"})
    assert tk.quiet_until(c, datetime(2027, 1, 15, 20, 0, tzinfo=UTC)) == "08:00"      # 23:00 в Москве
    assert tk.quiet_until(c, datetime(2027, 1, 15, 4, 59, tzinfo=UTC)) == "08:00"      # 07:59 в Москве
    assert tk.quiet_until(c, datetime(2027, 1, 15, 5, 0, tzinfo=UTC)) == ""            # 08:00 — уже можно
    assert tk.quiet_until(person(), NOW) == ""
    day = person(quiet={"from": "13:00", "to": "14:00", "tz": "UTC"})
    assert tk.quiet_until(day, datetime(2027, 1, 15, 13, 30, tzinfo=UTC)) == "14:00"
    for bad in ({"from": "25:00", "to": "08:00"}, {"from": "08:00", "to": "08:00"},
                {"from": "22:00", "to": "08:00", "tz": "Mars/Base"}):
        with pytest.raises(ValueError):
            person(quiet=bad)


def test_auto_send_needs_consent_quiet_and_yes_manual_does_not():
    ok = lambda c, k, m, a=True, now=NOW: tk.can_send(c, k, m, a, now)  # noqa: E731
    c = person(consent={"telegram": {"at": TS, "how": "link"}}, quiet={"from": "22:00", "to": "23:59", "tz": "UTC"})
    assert ok(c, "telegram", "auto") == (True, "")
    assert ok(c, "telegram", "auto", a=False) == (False, "нет «Да» владельца на этот текст")
    assert ok(c, "email", "auto")[1].startswith("нет согласия")
    assert ok(c, "whatsapp", "auto")[1].startswith("через этот канал пульт пока не отправляет")
    assert ok(c, "sms", "auto") == (False, "канал не подключён")
    late = datetime(2027, 1, 15, 22, 30, tzinfo=UTC)
    assert ok(c, "telegram", "auto", now=late) == (False, "часы тишины до 23:59")
    ok_manual, hint = ok(c, "whatsapp", "manual", a=False, now=late)
    assert ok_manual and "часы тишины до 23:59" in hint                      # решает владелец, пульт подсказывает
    assert ok(c, "telegram", "robot") == (False, "способ: manual или auto")


def test_open_links_carry_ready_text():
    t = "Привет! Нужна смета?\nСрок: завтра & сегодня"
    wa = tk.open_link("whatsapp", "+79990000001", t)
    assert wa["url"].startswith("https://wa.me/79990000001?text=") and not wa["copy"]
    assert "%0A" in wa["url"] and "%26" in wa["url"] and " " not in wa["url"]
    assert tk.open_link("telegram", "@test_user", t) == {"url": "https://t.me/test_user", "copy": True}
    assert tk.open_link("telegram", "+79990000001", t)["url"] == "https://t.me/+79990000001"
    mail = tk.open_link("email", "a@example.com", t, "Смета")["url"]
    assert mail.startswith("mailto:a@example.com?subject=%D0%A1") and "&body=" in mail
    assert tk.open_link("sms", "+79990000001", t)["url"].startswith("sms:+79990000001?&body=")
    assert tk.open_link("phone", "+79990000001", t) == {"url": "tel:+79990000001", "copy": False}
    assert tk.open_link("max", "x", t) == {"url": "", "copy": True}


def test_draft_is_short_and_plain():
    d = tk.draft("Согласовать смету", name="Анна", asker="Гавриил", due="завтра", done_when="смета подписана",
                 url="https://example.test/r/abc")
    assert d.splitlines() == ["Здравствуйте, Анна!", "Гавриил просит: Согласовать смету.", "Срок: завтра.",
                              "Готово, когда: смета подписана.", "Ответьте одним нажатием: https://example.test/r/abc"]
    assert tk.draft("Смета").splitlines() == ["Здравствуйте!", "Просьба: Смета."]
    assert len(tk.draft("x" * 5000, url="u")) <= 900


# ---------- обращение и ответ ----------

def assignment(**kw):
    return tc.new_assignment("Согласовать смету", assignee="p-x", now=TS, **kw)


def test_new_assignment_validates():
    a = assignment(due="2027-01-20")
    assert a["status"] == "new" and a["source"]["ext"] == "new:" + a["id"] and a["done_when"] == ""
    with pytest.raises(ValueError):
        tc.new_assignment(" ")
    with pytest.raises(ValueError):
        tc.new_assignment("x", status="hidden")
    with pytest.raises(ValueError):
        tc.new_assignment("x", source={"kind": "carrier-pigeon"})


def test_outreach_graph_and_code():
    out, code = tk.new_outreach("a-1", "p-x", "whatsapp", "manual", "текст", TS)
    assert len(code) == 25 and code.isalnum() and code not in str(out) and out["token_hash"] == tk.code_hash(code)
    assert out["state"] == "draft" and out["exp"] == TS + 14 * 86400
    out = tk.advance(tk.advance(out, "ready", TS), "sent", TS + 5)
    assert out["sent_at"] == TS + 5
    with pytest.raises(ValueError, match="нельзя"):
        tk.advance(out, "draft", TS)
    assert tk.advance(out, "opened", TS + 9)["opened_at"] == TS + 9
    assert tk.new_outreach("a", "p", "sms", "manual", "t", TS, days=500)[0]["exp"] == TS + 90 * 86400
    with pytest.raises(ValueError):
        tk.new_outreach("a", "p", "icq", "manual", "t", TS)
    assert tk.new_code() != tk.new_code()


def sent_outreach(rec, **kw):
    out, code = tk.new_outreach(rec["id"], "p-x", "telegram", "manual", "текст", TS, **kw)
    return tk.advance(tk.advance(out, "ready", TS), "sent", TS + 1), code


@pytest.mark.parametrize("kind,text,status,waiting", [
    ("accepted", "", "doing", None), ("question", "Какой склад?", "waiting", tc.OWNER),
    ("done", "", "waiting", tc.OWNER), ("declined", "Занят", "waiting", tc.OWNER), ("text", "Привет", "new", None)])
def test_reply_changes_only_this_assignment(kind, text, status, waiting):
    rec = assignment()
    out, _ = sent_outreach(rec)
    rec2, out2, ev = tk.apply_reply(rec, out, kind, text, TS + 100)
    assert rec2["status"] == status and rec2["waiting_on"] == waiting and rec2["updated"] == TS + 100
    assert out2["state"] == "replied" and out2["replied_at"] == TS + 100 and out2["replies"][0]["kind"] == kind
    assert ev["kind"] == "reply" and ev["by"] == "p-x" and ev["old"] == "new" and ev["new"] == status
    assert tk.REPLIES[kind] in ev["note"] and rec["status"] == "new"             # исходная запись не тронута


def test_reply_guards():
    rec = assignment()
    out, _ = sent_outreach(rec)
    with pytest.raises(ValueError, match="что именно"):
        tk.apply_reply(rec, out, "question", " ", TS + 5)
    with pytest.raises(ValueError, match="ответ:"):
        tk.apply_reply(rec, out, "delete", "", TS + 5)
    with pytest.raises(ValueError, match="не действует"):
        tk.apply_reply(rec, out, "accepted", "", out["exp"] + 1)                  # срок ссылки вышел
    draft, _ = tk.new_outreach(rec["id"], "p-x", "telegram", "manual", "t", TS)
    with pytest.raises(ValueError, match="не действует"):
        tk.apply_reply(rec, draft, "accepted", "", TS + 5)                        # ещё не отправлено
    with pytest.raises(ValueError, match="другому"):
        tk.apply_reply({**rec, "id": "a-other"}, out, "accepted", "", TS + 5)
    for _ in range(tk.REPLY_MAX):
        rec, out, _ = tk.apply_reply(rec, out, "text", "ещё", TS + 6)
    with pytest.raises(ValueError, match="слишком много"):
        tk.apply_reply(rec, out, "text", "ещё", TS + 7)
    closed = {**assignment(), "status": "done"}
    out2, _ = sent_outreach(closed)
    rec3, _, ev = tk.apply_reply(closed, out2, "question", "Ещё вопрос", TS + 8)
    assert rec3["status"] == "done" and "Ещё вопрос" in ev["note"]                # закрытое не открывается ответом


def test_reply_page_shows_only_one_assignment():
    rec = assignment(due="2027-01-20", next="внутренняя заметка агента", card={"cmd": "rm -rf"},
                     report={"team_to": "t:1"})
    out, _ = sent_outreach(rec)
    v = tk.reply_view({**rec, "done_when": "смета подписана"}, out, "Гавриил")
    assert v == {"title": "Согласовать смету", "due": "2027-01-20", "done_when": "смета подписана", "asker": "Гавриил",
                 "status": "new", "actions": list(tk.REPLIES), "replied": []}
    assert tk.reply_view({**rec, "status": "done"}, out)["actions"] == []


def test_find_by_code_hides_what_exists():
    con = sqlite3.connect(":memory:")
    tk.ensure(con)
    out, code = tk.new_outreach("a-1", "p-x", "email", "manual", "текст", TS)
    tk.save_outreach(con, {**out, "replies": []})
    got = tk.find_by_code(con, code, TS + 1)
    assert got["id"] == out["id"] and got["text"] == "текст" and got["state"] == "draft"
    assert tk.find_by_code(con, code, out["exp"] + 1) is None                      # просрочен
    for bad in ("", "short", code[:-1], code + "x", code[:-1] + "-", None, "A" * 25):
        assert tk.find_by_code(con, bad, TS) is None
    stored = repr(con.execute("SELECT * FROM outreach").fetchall())
    assert "token_hash" in got and code not in stored                        # в базе только хеш


# ---------- календарь ----------

def test_ics_has_alarm_and_folds_lines():
    ev = tk.new_event("Встреча: смета, склад; подпись", "2027-01-16 10:00", "Europe/Moscow", minutes=90,
                      place="Москва, ул. Тестовая, 1", remind=(15, 0))
    text = tk.ics(ev, NOW)
    lines = text.split("\r\n")
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-2] == "END:VCALENDAR" and lines[-1] == ""
    assert "DTSTART:20270116T070000Z" in lines and "DTEND:20270116T083000Z" in lines
    assert f"UID:{ev['uid']}" in lines and "SUMMARY:Встреча: смета\\, склад\\; подпись" in lines
    assert lines.count("BEGIN:VALARM") == 2 and "TRIGGER:-PT15M" in lines and "TRIGGER:PT0S" in lines
    long = tk.new_event("Очень " + "длинное название " * 20, "2027-01-16 10:00", "UTC")
    for ln in tk.ics(long, NOW).split("\r\n"):
        assert len(ln.encode()) <= 75
    unfolded = tk.ics(long, NOW).replace("\r\n ", "")
    assert "SUMMARY:Очень длинное название" in unfolded                              # строка склеивается без потерь
    for bad in ({"title": " "}, {"start": "завтра"}, {"minutes": 0}, {"scope": "x"}, {"remind": (99999,)}):
        args = {"title": "t", "start": "2027-01-16 10:00", "tz": "UTC", **bad}
        with pytest.raises(ValueError):
            tk.new_event(args.pop("title"), args.pop("start"), args.pop("tz"), **args)


def test_today_is_one_feed_with_waiting_block():
    a = {**assignment(), "id": "a-1", "title": "Позвонить", "remind_at": "2027-01-15T11:30"}
    b = {**assignment(), "id": "a-2", "title": "Просрочено", "due": "2027-01-10"}
    c = {**assignment(), "id": "a-3", "title": "Сегодня срок", "due": "2027-01-15"}
    d = {**assignment(), "id": "a-4", "title": "Отложено", "due": "2027-01-25", "defer_until": "2027-01-20"}
    d2 = {**assignment(), "id": "a-8", "title": "Отложено, но срок сегодня", "due": "2027-01-15",
          "defer_until": "2027-01-20"}
    e = {**assignment(), "id": "a-5", "title": "Ждём Анну", "status": "waiting", "waiting_on": "p-anna", "updated": 5}
    f = {**assignment(), "id": "a-6", "title": "Ждёт вас", "status": "waiting", "waiting_on": tc.OWNER,
         "due": "2027-01-15"}
    g = {**assignment(), "id": "a-7", "title": "Готово", "status": "done", "due": "2027-01-15"}
    meet = tk.new_event("Встреча", "2027-01-15 09:30", "UTC")
    other = tk.new_event("Завтра", "2027-01-16 09:30", "UTC")
    tl = tk.timeline([a, b, c, d, d2, e, f, g], [meet, other], "2027-01-15")
    titles = [x["title"] for x in tl["feed"]]
    assert [(x["at"], x["kind"]) for x in tl["feed"][:2]] == [("09:30", "event"), ("11:30", "remind")]
    assert titles[:2] == ["Встреча", "Позвонить"]                                    # по времени; без времени — ниже
    assert set(titles[2:]) == {"Сегодня срок", "Ждёт вас", "Просрочено", "Отложено, но срок сегодня"}   # срок важнее
    assert [x["title"] for x in tl["waiting"]] == ["Ждём Анну"]               # ждём ответа — отдельно, не в ленте
    assert {x["kind"] for x in tl["feed"] if x["title"] == "Просрочено"} == {"overdue"}


# ---------- заметка ----------

def test_note_becomes_assignment_and_stays():
    n = tk.new_note("  Купить кофе для офиса  ", now=TS)
    assert n["text"] == "Купить кофе для офиса" and n["converted_to"] is None
    rec, n2 = tk.note_to_assignment(n, now=TS)
    assert rec["title"] == "Купить кофе для офиса" and rec["source"] == {"kind": "manual", "ext": "note:" + n["id"]}
    assert n2["converted_to"] == rec["id"] and n["converted_to"] is None and n2["text"] == n["text"]
    with pytest.raises(ValueError, match="уже стала"):
        tk.note_to_assignment(n2)
    assert tk.note_to_assignment(tk.new_note("", voice="v/1", now=TS))[0]["title"] == "Из голосовой заметки"
    with pytest.raises(ValueError, match="пустая"):
        tk.new_note("  ")


# ---------- повтор и «отложить» ----------

def reminder(at="2027-01-15T10:00", tz="Europe/Moscow", **kw):
    return {"id": "a-1", "status": "new", "remind_at": at, "tz": tz, **kw}


def at(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M").replace(tzinfo=UTC)


def test_repeat_rules_are_validated():
    assert tk.clean_repeat(None) is None
    assert tk.clean_repeat({"freq": "weekly", "byday": [4, 0], "until": "2027-03-01"}) == \
        {"freq": "weekly", "interval": 1, "byday": [0, 4], "until": "2027-03-01"}
    for bad in ({"freq": "hourly"}, {"freq": "daily", "interval": 0}, {"freq": "daily", "byday": [1]},
                {"freq": "weekly", "byday": [7]}, {"freq": "daily", "until": "2027-03-01", "count": 3},
                {"freq": "daily", "until": "завтра"}):
        with pytest.raises(ValueError):
            tk.clean_repeat(bad)
    with pytest.raises(ValueError, match="сначала время"):
        tk.set_repeat({"id": "a"}, {"freq": "daily"})


def test_daily_weekly_monthly_next_occurrence():
    d = tk.set_repeat(reminder(), {"freq": "daily", "interval": 2})
    assert tk.next_occurrence(d, at("2027-01-15T07:00")).isoformat().startswith("2027-01-17T10:00")      # после первого
    first = tk.next_occurrence(d, at("2027-01-15T06:59"))                       # ещё само первое
    assert first.isoformat().startswith("2027-01-15T10:00")
    w = tk.set_repeat(reminder("2027-01-15T10:00"), {"freq": "weekly", "byday": [0, 4]})     # 15.01.2027 — пятница
    assert tk.next_occurrence(w, at("2027-01-15T06:59")).strftime("%d.%m") == "15.01"          # сама первая пятница
    nxt, seq = at("2027-01-15T08:00"), []
    for _ in range(4):
        nxt = tk.next_occurrence(w, nxt.astimezone(UTC))
        seq.append(nxt.strftime("%d.%m"))
    assert seq == ["18.01", "22.01", "25.01", "29.01"]                               # пн и пт
    m = tk.set_repeat(reminder("2027-01-31T10:00"), {"freq": "monthly"})
    seq, cur = [], at("2027-01-31T08:00")
    for _ in range(3):
        cur = tk.next_occurrence(m, cur).astimezone(UTC)
        seq.append(cur.isoformat()[:10])
    assert seq == ["2027-02-28", "2027-03-31", "2027-04-30"]                  # в коротком месяце — последний день


def test_repeat_ends_by_count_or_date_and_keeps_local_time_across_dst():
    c = tk.set_repeat(reminder(), {"freq": "daily", "count": 2})
    assert tk.next_occurrence(c, at("2027-01-15T08:00")) and not tk.next_occurrence(c, at("2027-01-16T08:00"))
    u = tk.set_repeat(reminder(), {"freq": "daily", "until": "2027-01-16"})
    assert tk.next_occurrence(u, at("2027-01-15T08:00")) and not tk.next_occurrence(u, at("2027-01-16T08:00"))
    berlin = tk.set_repeat(reminder("2027-03-27T10:00", "Europe/Berlin"), {"freq": "daily"})   # 28.03 — лето
    a = tk.next_occurrence(berlin, at("2027-03-27T10:00"))
    b = tk.next_occurrence(berlin, a)
    assert (a.strftime("%d %H:%M"), b.strftime("%d %H:%M")) == ("28 10:00", "29 10:00")   # местное время не сдвинулось
    assert a.utcoffset() == timedelta(hours=2) and a.astimezone(UTC).hour == 8


def test_fire_advances_repeat_and_marks_single():
    one = reminder()
    assert tk.effective_remind(one).isoformat().startswith("2027-01-15T10:00")
    done = tk.fire(one, NOW)
    assert done["reminded_at"] == TS and tk.effective_remind(done) is None            # одноразовое — больше не напомнит
    rep = tk.set_repeat(reminder(), {"freq": "daily", "count": 3})
    r1 = tk.fire(rep, at("2027-01-15T07:00"))
    assert r1["remind_at"] == "2027-01-16T10:00" and "reminded_at" not in r1
    assert r1["repeat"]["anchor"] == "2027-01-15T10:00"
    r2 = tk.fire(r1, at("2027-01-16T07:00"))
    assert r2["remind_at"] == "2027-01-17T10:00"
    r3 = tk.fire(r2, at("2027-01-17T07:00"))                                          # третье было последним
    assert r3["reminded_at"] and tk.effective_remind(r3) is None
    assert tk.effective_remind({**rep, "status": "done"}) is None


def test_snooze_overrides_then_returns_to_schedule():
    r = tk.set_repeat(reminder(), {"freq": "daily"})
    s = tk.snooze(r, at("2027-01-15T07:00"), minutes=30)
    assert s["snoozed_until"] == "2027-01-15T10:30" and tk.effective_remind(s).strftime("%H:%M") == "10:30"
    assert tk.snooze(r, at("2027-01-15T07:00"), until="2027-01-15 18:00")["snoozed_until"] == "2027-01-15T18:00"
    fired = tk.fire(s, at("2027-01-15T07:31"))                                        # отложенное сработало
    assert "snoozed_until" not in fired and fired["remind_at"] == "2027-01-16T10:00"
    again = tk.snooze(tk.fire(reminder(), NOW), at("2027-01-15T07:00"), minutes=5)   # снова напомнит
    assert "reminded_at" not in again
    for kw in ({}, {"minutes": 5, "until": "2027-01-16 10:00"}, {"until": "2027-01-14 10:00"}):
        with pytest.raises(ValueError):
            tk.snooze(r, at("2027-01-15T07:00"), **kw)


# ---------- таблицы и пробный перенос ----------

def test_new_tables_are_created_empty_and_rolled_back():
    con = sqlite3.connect(":memory:", isolation_level=None)
    tc.ensure(con)
    for t in tk.TABLES:
        assert con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0
    con.execute("INSERT INTO notes (id, created, batch, data) VALUES ('n-1', 1, 'b1', '{}')")
    con.execute("INSERT INTO calendar_events (id, start, tz, batch, data) "
                "VALUES ('e-1', '2027-01-15T10:00', 'UTC', 'b1', '{}')")
    assert tc.rollback(con, "b1")["notes"] == 1 and tc.rollback(con, "b1")["calendar_events"] == 0
    assert con.execute("SELECT count(*) FROM notes").fetchone()[0] == 0


# ---------- подписи статусов и вид «Система» (прототип 354, 16.12) ----------

def test_status_labels_in_owner_words():
    rec = assignment()                                                      # исполнитель — не владелец, ещё не писали
    lab = tk.status_label
    assert lab(rec) == "Не отправлено" and lab(rec, sent=True) == "Ждём ответа"
    assert lab({**rec, "assignee": tc.OWNER}) == "Новое" and lab({**rec, "status": "doing"}) == "В работе"
    assert lab({**rec, "status": "waiting", "waiting_on": "p-x"}) == "Ждём ответа"
    assert lab({**rec, "status": "done"}) == "Готово" and lab({**rec, "status": "cancelled"}) == "Отменено"
    out, _ = sent_outreach(rec)
    done, _, _ = tk.apply_reply(rec, out, "done", "", TS + 9)
    assert done["owner_action"] == "accept" and lab(done) == "Примите результат"
    ask, _, _ = tk.apply_reply(rec, out, "question", "Какой склад?", TS + 9)
    assert ask["owner_action"] == "answer" and lab(ask) == "Есть вопрос" and lab(ask, view="system") == "Ждёт вас"
    assert tk.REPLIES["question"] == "Есть вопрос"                          # слова прототипа, не «Вопрос»
    acc, _, _ = tk.apply_reply(rec, out, "accepted", "", TS + 9)
    assert acc["owner_action"] is None and lab(acc) == "В работе"


def test_contact_title_is_kept_short():
    ch = [{"kind": "telegram", "value": "@test_user"}]
    c = tk.clean_contact({"channels": ch, "title": "  управляющий,   Терраса "})
    assert c["title"] == "управляющий, Терраса" and "title" not in person()
