"""Запрос «В задачу» / «В напоминание» принимает настоящий ``/api/tasks/add``: задача помнит чат, текст, время и пояс;
дубль напоминания не плодится; прошедшее время — понятная ошибка (``tasks.Tasks``)."""

import pytest

from gas_pult import tasks


def mk(tmp_path):
    return tasks.Tasks(tmp_path / "tasks.json")


BODY = {"title": "Позвонить поставщику", "text": "Позвонить поставщику до пятницы",
        "next": "открыть чат и разобрать сообщение", "chat": "@7", "chat_title": "Магазин", "by": "owner",
        "sid": "11111111-1111-4111-8111-111111111111"}


def test_task_from_message_keeps_chat_and_text(tmp_path):
    t = mk(tmp_path).add(BODY)
    assert t["status"] == "todo" and t["chat"] == "@7" and t["chat_title"] == "Магазин"
    assert t["text"].startswith("Позвонить")


def test_reminder_from_message_and_duplicate_and_past(tmp_path):
    k = mk(tmp_path)
    ok = {**BODY, "remind_at": "2099-01-01T10:00", "tz": "Europe/Moscow", "scope": "personal", "next": "напомнить"}
    first = k.add(ok)
    assert first["remind_at"] == "2099-01-01T10:00" and first["scope"] == "personal" and first["due"] == "2099-01-01"
    assert k.add(ok)["dup"] is True and len(k.list()) == 1
    with pytest.raises(ValueError, match="уже прошло"):
        k.add({**BODY, "remind_at": "2000-01-01T10:00", "tz": "Europe/Moscow"})
