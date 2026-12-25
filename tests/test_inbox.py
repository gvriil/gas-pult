"""«Входящие» с колокольчиком (#1007): лента из мостов и почты, «прочитано» только в пульте, ответ — черновик."""

import json
import stat

import pytest

from gas_pult import inbox
from gas_pult import messengers as M

NOW = 1_800_000_000.0


def rows():
    return [
        {"id": "whatsapp:1@s.whatsapp.net:A1", "svc": "whatsapp", "chat": "1@s.whatsapp.net",
         "from": "Анна К.",
         "ts": NOW - 5, "line": "привет", "reply": True},
        {"id": "max:42:m1", "svc": "max", "chat": "42", "from": "Борис", "ts": NOW - 10, "line": "столик?",
         "reply": True},
        {"id": "mail:anna-gmail:7", "svc": "mail", "chat": "anna-gmail:7", "from": "Магазин",
         "addr": "shop@example.com",
         "ts": NOW - 50, "line": "Счёт", "reply": True},
    ]


def test_first_look_treats_old_as_seen_then_counts_only_new(tmp_path):
    f = inbox.feed(tmp_path, now=NOW, rows=rows())
    assert f["total"] == 0 and len(f["items"]) == 3                     # прежнее — видено, но в ленте показано
    newer = [{**r, "ts": r["ts"] + 100, "id": r["id"] + "n"} for r in rows()[:2]]
    f2 = inbox.feed(tmp_path, now=NOW + 200, rows=newer + rows())
    assert f2["counts"]["whatsapp"] == 1 and f2["counts"]["max"] == 1 and f2["total"] == 2
    assert f2["items"][0]["unread"] and f2["items"][0]["channel"] == "WhatsApp (личный)"
    only = inbox.feed(tmp_path, "max", now=NOW + 200, rows=newer + rows())["items"]
    assert [i["svc"] for i in only] == ["max", "max"]
    st = tmp_path / "inbox_read.json"
    assert stat.S_IMODE(st.stat().st_mode) == 0o600                      # отметки — файл 0600, не копия сообщений
    assert "привет" not in st.read_text()


def test_mark_read_by_id_channel_and_all_only_in_pult(tmp_path, monkeypatch):
    inbox.feed(tmp_path, now=NOW, rows=rows())
    newer = [{**r, "ts": NOW + 100 + i, "id": r["id"] + "n"} for i, r in enumerate(rows())]
    assert inbox.feed(tmp_path, now=NOW + 200, rows=newer)["total"] == 3
    inbox.mark_read(tmp_path, ids=[newer[0]["id"]], now=NOW + 300)
    assert inbox.feed(tmp_path, now=NOW + 300, rows=newer)["total"] == 2
    inbox.mark_read(tmp_path, svc="max", now=NOW + 400)
    f = inbox.feed(tmp_path, now=NOW + 400, rows=newer)
    assert f["counts"]["max"] == 0 and f["total"] == 1
    monkeypatch.setattr(inbox, "cached", lambda now=None: (newer, []))
    inbox.mark_read(tmp_path, everything=True, now=NOW + 500)
    assert inbox.feed(tmp_path, now=NOW + 500, rows=newer)["total"] == 0


def test_reply_is_a_draft_waiting_for_yes(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))
    d = inbox.reply(rows()[1], "Да, на 19:00")
    assert d["action"] == "send" and "Борис" in d["summary"] and "ждёт подтверждения" in d["status"]
    saved = json.loads(next((tmp_path / "confirm" / "max").glob("*.json")).read_text())
    assert saved["params"] == {"chat": "42", "text": "Да, на 19:00"}
    with pytest.raises(ValueError, match="пустой"):
        inbox.reply(rows()[1], "  ")
    sent = {}
    monkeypatch.setattr("gas_pult.connectors.mail_mcp.propose_send", lambda a: sent.update(a) or {"id": "x"})
    inbox.reply(rows()[2], "Спасибо")
    assert sent["to"] == ["shop@example.com"] and sent["reply_to_uid"] == "7" and sent["box"] == "anna-gmail"
    with pytest.raises(ValueError, match="нет адреса"):
        inbox.reply({**rows()[2], "addr": ""}, "x")


def test_gather_merges_bridges_and_mail_and_survives_mail_error(monkeypatch):
    items = [{"svc": "whatsapp", "chat": "7@s.whatsapp.net", "id": "A", "name": "", "from": "Анна", "ts": NOW,
              "text": "привет\nвторая"},
             {"svc": "whatsapp", "chat": "5@g.us", "id": "G", "from": "Борис", "ts": NOW - 1, "text": "в группе"}]
    monkeypatch.setattr(M, "recent", lambda since, timeout=12.0: (items, []))
    monkeypatch.setattr("gas_pult.mailsetup.unseen", lambda: (_ for _ in ()).throw(OSError("нет сети")))
    got = inbox.gather(NOW)
    assert [r["line"] for r in got] == ["привет вторая", "в группе"] and got[0]["from"] == "Анна"
    assert got[1]["from"].startswith("Группа без названия") and "Борис" in got[1]["from"]
    monkeypatch.setattr("gas_pult.mailsetup.unseen", lambda: [
        {"id": "9", "box": "a", "from": "Магазин", "addr": "s@x.ru", "subject": "Счёт " + "я" * 300, "ts": NOW + 5}])
    mail = next(r for r in inbox.gather(NOW) if r["svc"] == "mail")
    assert len(mail["line"]) <= inbox.LINE_MAX and mail["id"] == "mail:a:9"


def test_pult_tab_reads_push_inbox_without_spending_it():
    class Push:
        def _load(self, name):
            return {"7": [{"id": "1", "t": 10, "title": "Готово", "body": "задача", "w": "win"},
                          {"id": "2", "t": 20, "title": "Ждёт «Да»", "body": "ответ", "w": ""}]}
    tab = inbox.pult_tab(Push(), 7)
    assert [x["title"] for x in tab] == ["Ждёт «Да»", "Готово"]


def test_thread_for_messenger_and_mail(monkeypatch):
    monkeypatch.setattr(M, "call", lambda svc, op, **k: {"messages": [
        {"from": "Анна", "ts": 20, "text": "привет"}, {"from": "Вы", "ts": 10, "text": "ок", "me": True}]})
    got = inbox.thread("whatsapp", "1@s.whatsapp.net")["messages"]
    assert [(m["from"], m["mine"]) for m in got] == [("Вы", True), ("Анна", False)]          # от старых к новым
    monkeypatch.setattr("gas_pult.connectors.mail_mcp.get_message", lambda a: {
        "from": "Магазин <s@x.ru>", "date": "2026-12-20T10:00:00+00:00", "subject": "Счёт", "text": "Оплатите"})
    mail = inbox.thread("mail", "anna-gmail:7")["messages"][0]
    assert mail["subject"] == "Счёт" and mail["ts"] > 0 and mail["mine"] is False
    with pytest.raises(ValueError, match="нет такого канала"):
        inbox.thread("nope", "1")


def test_make_task_is_one_record_in_task_core_without_duplicates(tmp_path):
    from gas_pult import tasks
    t = tasks.Tasks(tmp_path / "tasks.json")
    row = rows()[0]
    got = inbox.make_task(row, t)
    assert got["title"].startswith("Анна К.: привет") and got["status"] == "todo" and got["src"] == row["id"]
    assert got["next"] == "Ответить" and got["by"] == "owner"
    again = inbox.make_task(row, t)
    assert again["id"] == got["id"] and again["dup"] is True and len(t.list()) == 1
    mail = inbox.make_task(rows()[2], t)
    assert mail["next"] == "Прочитать письмо" and len(t.list()) == 2
    t.update(got["id"], {"status": "done"})
    assert inbox.make_task(row, t)["id"] != got["id"]                    # закрытую задачу можно завести заново
