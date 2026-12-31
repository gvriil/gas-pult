"""Журналы JSONL (одна запись — одна строка): читаем по записи и делим только по переводу строки.

Одно место вместо своих циклов в каждом модуле. Закрывает две ошибки, найденные замером 31.12.2026:

- **Память.** Журнал разговора вырастает до 300 МБ. Прочитанный целиком, он стоил панели 700 МБ, а перевод в формат
  другого поставщика — 1,6 ГБ. Здесь в памяти — одна запись.
- **Потерянные записи.** ``str.splitlines()`` делит текст не только по ``\\n``, но и по U+2028, U+2029, U+0085 и
  нескольким управляющим знакам. Они бывают внутри сообщения (вставка из Word, PDF, с телефона): половинки записи не
  разбираются, и она молча пропадает.

Битая или ещё не дописанная строка — не ошибка, её пропускаем. Только стандартная библиотека.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

BLOCK = 1 << 18                                         # байт за одно чтение с конца


def parse(raw: bytes) -> dict | None:
    """Запись из строки журнала; обрывок, не JSON или не словарь — ``None``."""
    try:
        e = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return None
    return e if isinstance(e, dict) else None


def when(e: dict) -> float:
    """Время записи (``timestamp``) в секундах; нет или не разобрать — 0."""
    try:
        return datetime.fromisoformat(str(e.get("timestamp"))).timestamp()
    except ValueError:
        return 0.0


def lines(f: Path, start: int = 0) -> Iterator[bytes]:
    """Целые строки с байта ``start`` вместе с ``\\n``: сумма их длин — насколько продвинулись. Последнюю без ``\\n``
    не отдаём: её ещё пишут, дочитаем в следующий раз."""
    with open(f, "rb") as fh:
        fh.seek(start)
        for raw in fh:
            if raw.endswith(b"\n"):
                yield raw


def entries(f: Path, need: bytes = b"") -> Iterator[dict]:
    """Записи от первой к последней. ``need`` — разбирать только строки с этими байтами: пропуск дешевле разбора."""
    with open(f, "rb") as fh:
        for raw in fh:
            if need in raw and (e := parse(raw)) is not None:
                yield e


def lines_back(f: Path) -> Iterator[bytes]:
    """Строки от последней к первой. Читаем кусками с конца: до начала дойдём, только если дослушают."""
    with open(f, "rb") as fh:
        pos, rest = fh.seek(0, 2), b""
        while pos > 0:
            step = min(BLOCK, pos)
            pos -= step
            fh.seek(pos)
            rows = (fh.read(step) + rest).split(b"\n")
            rest = rows.pop(0) if pos else b""          # начало строки — в предыдущем куске
            yield from reversed(rows)


def back(f: Path) -> Iterator[dict]:
    """Записи от последней к первой."""
    return (e for raw in lines_back(f) if (e := parse(raw)) is not None)


def tail(f: Path, size: int) -> tuple[list[bytes], bool]:
    """Целые строки последних ``size`` байт и «есть ли что-то раньше»."""
    with open(f, "rb") as fh:
        start = max(0, fh.seek(0, 2) - size)
        fh.seek(start)
        rows = fh.read().split(b"\n")
    return rows[1 if start else 0:], start > 0          # первая строка хвоста — обрывок
