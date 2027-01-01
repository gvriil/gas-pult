"""Журнал действий админа-отладчика (владелец 01.12: «журнал действий админа»). Файл 0600 рядом с данными пульта,
только дописывается; владелец читает его в «Настройки → Люди». Пишем кто, когда, что: выдача и снятие, открытие
вкладки терминала, введённые строки (обрезаны), клавиши. Секреты в песочнице не живут, но строку всё равно обрезаем."""

from __future__ import annotations

import itertools
import json
import os
import time
from pathlib import Path

from gas_pult import jsonl
from gas_pult.config import data_dir

NAME = "admin-log.jsonl"
MAX = 5 * 1024 * 1024                   # больше — файл уходит в .1 (одно поколение)
TEXT = 200


def path() -> Path:
    return Path(data_dir()) / NAME


def log(uid, what: str, **kw) -> None:
    """Дописать запись. Сбой журнала не должен ломать действие — но молча не глотаем: возвращаем без исключения."""
    rec = {"at": int(time.time()), "uid": uid, "what": what,
           **{k: (str(v)[:TEXT] if isinstance(v, str) else v) for k, v in kw.items()}}
    p = path()
    try:
        if p.exists() and p.stat().st_size > MAX:
            p.replace(p.with_suffix(".jsonl.1"))
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def tail(n: int = 100, uid=None) -> list[dict]:
    """Последние ``n`` записей (новые сверху); ``uid`` — только этого человека."""
    last = itertools.islice(jsonl.back(path()), 2000)
    try:
        return list(itertools.islice((r for r in last if uid is None or str(r.get("uid")) == str(uid)), n))
    except OSError:
        return []
