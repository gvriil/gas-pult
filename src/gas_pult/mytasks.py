"""Личные списки задач участника и администратора (T550, «да» владельца 26.12: «даём участникам личные списки задач»).

Тот же класс ``tasks.Tasks`` и тот же код, что у владельца, но свой файл на человека: ``<данные>/tasks/<uid>.json``.
Список владельца (``tasks.json``) не читается и не пишется. Чей список — решает сервер по входу человека
(``who()``/``terms_uid()``), а не поле запроса: чужой номер задачи просто не найден (404).

Что личному списку нельзя (остаётся владельцу): команды (``cmd``, ``kind=command``), запуск агентом (``act``,
``/api/tasks/run``), привязка к окнам и разговорам (``chat``, ``sid`` — это чаты владельца), напоминания (их шлёт
``reminders.py`` по списку владельца), отчёты об ошибках (``team_to``…). «Поручения», доска и сроки — тоже владельцу.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

from gas_pult.tasks import Tasks

ALLOWED = ("title", "next", "status", "kind", "phone", "to", "draft", "with", "when", "question", "options", "link",
           "due", "urgent", "important", "q", "rev", "answer")
_UID = re.compile(r"[0-9A-Za-z_-]{1,40}")
_books: dict[str, Tasks] = {}
_lock = threading.Lock()


def key(uid) -> str:
    """Имя файла списка: только безопасные символы; нет входа — отказ."""
    k = str(uid if uid is not None else "")
    if not _UID.fullmatch(k):
        raise PermissionError("личный список — только после входа")
    return k


def book(data: Path, uid) -> Tasks:
    """Список человека; один объект на человека, чтобы замок потоков был общий."""
    k = key(uid)
    path = Path(data) / "tasks" / f"{k}.json"
    with _lock:
        t = _books.get(str(path))
        if t is None:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.parent.chmod(0o700)
            t = _books[str(path)] = Tasks(path)
    return t


def scrub(d: dict, server: dict | None = None) -> dict:
    """Что человек может записать в свою задачу: только ``ALLOWED``; команды отклоняются."""
    if not isinstance(d, dict):
        raise ValueError("нужен объект")
    if d.get("kind") == "command" or d.get("cmd"):
        raise PermissionError("команды — только у владельца")
    out = {k: v for k, v in d.items() if k in ALLOWED}
    out.update(server or {})
    return out


def files(data: Path) -> list[Path]:
    """Все личные списки — для копии и проверки хранилища (``sqlstore``): они лежат обычным JSON, не в SQLite."""
    return sorted((Path(data) / "tasks").glob("*.json"))
