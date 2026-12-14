"""Напоминание на время (reminders.py): сценарий персональной «Лагоды» 14.12 —
«Напомни завтра в десять уточнить у Саши смету по летней террасе»: точное время в поясе человека, доставка один раз,
перенос, отмена, без дублей, личное — не в рабочей сводке, другим людям ничего не уходит."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from gas_pult import brief, cli, notifyroute, reminders, tasks
from gas_pult.botparts.monitor import MonitorPart

MSK = ZoneInfo("Europe/Moscow")
NOW = datetime(2026, 12, 14, 21, 0, tzinfo=MSK)          # понедельник вечер, Москва
TITLE = "Уточнить у Саши смету по летней террасе"


def store(tmp_path, now=NOW):
    return tasks.Tasks(tmp_path / "tasks.json", clock=lambda: now.timestamp())


def put(t, **kw):
    return t.add({"title": TITLE, "remind_at": "2026-12-15 10:00", "tz": "Europe/Moscow", "scope": "personal", **kw})


def test_exact_time_in_persons_zone(tmp_path):
    x = put(store(tmp_path))
    assert x["remind_at"] == "2026-12-15T10:00" and x["tz"] == "Europe/Moscow"
    assert reminders.human(x) == "вторник, 15 декабря 2026, 10:00 (Europe/Moscow)"
    assert x["due"] == "2026-12-15" and x["next"] == "напомнить 15.12 10:00"
    assert reminders.when(x) == datetime(2026, 12, 15, 7, 0, tzinfo=UTC)


def test_past_time_and_bad_values_are_refused(tmp_path):
    t = store(tmp_path)
    with pytest.raises(ValueError, match="уже прошло"):
        put(t, remind_at="2026-12-14 10:00")
    with pytest.raises(ValueError, match="часовой пояс"):
        put(t, tz="Moscow/Nowhere")
    with pytest.raises(ValueError, match="ГГГГ-ММ-ДД ЧЧ:ММ"):
        put(t, remind_at="завтра в десять")
    with pytest.raises(ValueError):
        put(t, remind_at="2026-02-30 10:00")
    with pytest.raises(ValueError, match="personal"):
        put(t, scope="family")
    assert t.list() == []


def test_same_reminder_twice_is_one_record(tmp_path):
    t = store(tmp_path)
    a = put(t)
    b = t.add({"title": "уточнить  у Саши смету по летней террасе", "remind_at": "2026-12-15T10:00",
               "tz": "Europe/Moscow", "scope": "personal"})
    assert b["id"] == a["id"] and b.get("dup") is True
    assert len(t.list()) == 1
    c = put(t, remind_at="2026-12-15 11:00")                # другое время — это другое напоминание
    assert c["id"] != a["id"] and len(t.list()) == 2


def test_delivered_once_at_the_minute(tmp_path):
    t = store(tmp_path)
    x = put(t)
    assert reminders.due(t.list(), datetime(2026, 12, 15, 9, 59, tzinfo=MSK)) == []
    ready = reminders.due(t.list(), datetime(2026, 12, 15, 10, 0, tzinfo=MSK))
    assert [r["id"] for r in ready] == [x["id"]]
    assert [r["id"] for r in t.mark_reminded([x["id"]])] == [x["id"]]
    assert t.mark_reminded([x["id"]]) == []                 # второй процесс — уже отмечено, не шлёт
    assert reminders.due(t.list(), datetime(2026, 12, 15, 10, 5, tzinfo=MSK)) == []


def test_reschedule_sends_again_and_cancel_stops(tmp_path):
    t = store(tmp_path)
    x = put(t)
    t.mark_reminded([x["id"]])
    y = t.update(x["id"], {"remind_at": "2026-12-16 09:30"})
    assert "reminded_at" not in y and y["due"] == "2026-12-16" and len(t.list()) == 1
    assert reminders.due(t.list(), datetime(2026, 12, 16, 9, 30, tzinfo=MSK))[0]["id"] == x["id"]
    t.update(x["id"], {"status": "done"})                    # отмена
    assert reminders.due(t.list(), datetime(2026, 12, 17, 0, 0, tzinfo=MSK)) == []
    with pytest.raises(ValueError, match="уже прошло"):
        t.update(x["id"], {"status": "todo", "remind_at": "2026-12-01 10:00"})


def test_bot_tick_sends_only_to_owner_once(tmp_path):
    t = store(tmp_path)
    put(t)
    sent = []
    bot = SimpleNamespace(tasks=t, broadcast=lambda text, **kw: sent.append((text, kw)))
    assert MonitorPart.remind_tick(bot, datetime(2026, 12, 15, 9, 0, tzinfo=MSK)) == 0
    assert MonitorPart.remind_tick(bot, datetime(2026, 12, 15, 10, 0, 30, tzinfo=MSK)) == 1
    assert MonitorPart.remind_tick(bot, datetime(2026, 12, 15, 10, 1, tzinfo=MSK)) == 0
    assert sent == [(f"Напоминание: {TITLE}", {"kind": "remind"})]


def test_late_delivery_is_marked(tmp_path):
    x = put(store(tmp_path))
    assert reminders.message(x, datetime(2026, 12, 16, 9, 0, tzinfo=MSK)).startswith(
        "Напоминание (опоздало, просили на 15.12 10:00)")


def test_personal_not_in_work_brief():
    late = {"title": "личное", "due": "2026-12-01", "status": "todo", "scope": "personal"}
    work = {"title": "рабочее", "due": "2026-12-01", "status": "todo", "scope": "work"}
    _, failed = brief.pult_tasks([late, work], 0, "2026-12-14")
    assert [r["text"] for r in failed] == ["рабочее"]


def test_default_zone_is_persons_brief_zone(tmp_path):
    (tmp_path / "brief_prefs.json").write_text(json.dumps({"1": {"tz": "Europe/Moscow"}}))
    x = store(tmp_path).add({"title": TITLE, "remind_at": "2026-12-15 10:00"})
    assert x["tz"] == "Europe/Moscow"
    assert reminders.default_tz(None) == reminders.server_tz_name()


def test_remind_is_own_notify_event():
    assert "remind" in notifyroute.EVENTS
    rec = {"events": {"remind": False}}
    assert notifyroute.route(rec, "remind", push=True, email=False) == set()
    assert notifyroute.route(None, "remind", push=True, email=False) == {"push", "telegram"}


def test_cli_confirms_exact_time_and_dup(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "_windows", lambda: [])
    monkeypatch.setattr(cli, "own_window", lambda: ("", ""))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    args = ["task", "add", TITLE, "--remind-at", "2099-12-15 10:00", "--tz", "Europe/Moscow", "--scope", "personal",
            "--chat", "none"]
    cli.main(args)
    out = capsys.readouterr().out
    assert "напомню: вторник, 15 декабря 2099, 10:00 (Europe/Moscow) · личное" in out
    cli.main(args)
    assert "уже стоит, новую не создал" in capsys.readouterr().out
    assert len(tasks.Tasks(tmp_path / "tasks.json").list()) == 1
