"""«Чёрный ящик» входящих сообщений: текст ложится на диск ДО вставки в окно агента (P0 14.12: пропала 40-минутная
расшифровка — в ``chat-events.jsonl`` и ``sends.jsonl`` только длина и отпечаток).

Таблица ``outbox_messages`` в ``pult.sqlite3`` (0600, WAL, ``synchronous=FULL`` — ``sqlstore.connect``). Состояния:

- ``accepted`` — принято сервером, в окно ещё не вставлено;
- ``queued`` — окно ещё на стартовом экране или без поля ввода: сообщение ждёт и уйдёт само (28.12, P0);
- ``pasted`` — вставлено, ждём появления в разговоре агента;
- ``confirmed`` — сообщение видно в журнале агента (не «поле ввода опустело»);
- ``unconfirmed`` — окно свободно, а в разговоре сообщения нет: человеку — «Не дошло» и «Отправить ещё раз»;
- ``failed`` — вставить не удалось (окно не готово, остановлено, открыт вопрос).

Повтор с тем же ``mid`` после ``pasted`` или ``confirmed`` второй раз не вставляется — и после перезапуска службы.
Тексты хранятся ``config.outbox_days`` дней (по умолчанию 30). Только стандартная библиотека.
"""

from __future__ import annotations

import re
import threading
import time
import uuid

from gas_pult import sqlstore
from gas_pult.focus import guest_unmark

STATUSES = ("accepted", "queued", "pasted", "confirmed", "unconfirmed", "failed")
SENT = ("queued", "pasted", "confirmed")   # уже в окне или ждёт его: повтор того же запроса не вставляет второй раз
TEXT_MAX = 500_000                      # знаков: больше панель всё равно не принимает
CHECK = (1.0, 2.0, 3.0, 5.0, 5.0, 7.0, 7.0)     # паузы между проверками журнала: всего 30 с простоя
BUSY_EVERY = 10.0                       # с: агент занят — проверяем реже (журнал может быть в десятки МБ)
WATCH_MAX = 2 * 3600.0                  # с: пока агент занят — сообщение в очереди, ждём; дольше не следим
KEY = 60                                # столько знаков без пробелов сравниваем (как панель): дальше журнал мог
                                        # заменить вложение; повторы того же начала учтены точкой отсчёта
QUEUE_STALE = 1200.0                    # с: «в очереди» дольше — служба перезапускалась, очередь потеряна: «не дошло»
COLS = ("mid", "wid", "sid", "chat_id", "uid", "src", "text", "status", "error", "created_at", "updated_at",
        "confirmed_at")
_pruned: dict[str, float] = {}
_lock = threading.Lock()


def _con(data):
    return sqlstore.connect(data)


def _row(r) -> dict:
    return dict(zip(COLS, r, strict=True))


def get(data, mid: str) -> dict | None:
    r = _con(data).execute(f"SELECT {','.join(COLS)} FROM outbox_messages WHERE mid = ?", (str(mid),)).fetchone()
    return _row(r) if r else None


def accept(data, mid: str, text: str, wid: str = "", sid: str = "", chat_id: str = "", uid: int = 0,
           src: str = "", clock=time.time) -> dict:
    """Записать сообщение до вставки. Уже есть с этим ``mid`` — вернуть как есть (``known``: True); неудачное или
    неподтверждённое — снова ``accepted`` (человек повторяет отправку)."""
    mid = str(mid or "")[:80] or uuid.uuid4().hex
    now = clock()
    con = _con(data)
    with _lock:
        old = get(data, mid)
        if old and old["status"] in SENT:
            return {**old, "known": True}
        retry = bool(old) and old["status"] in ("failed", "unconfirmed")
        if old:
            con.execute("UPDATE outbox_messages SET wid = ?, sid = ?, status = 'accepted', error = '', "
                        "updated_at = ? WHERE mid = ?", (wid, sid or old["sid"], now, mid))
        else:
            con.execute(f"INSERT INTO outbox_messages ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})",
                        (mid, wid, sid, chat_id, int(uid or 0), src, str(text)[:TEXT_MAX], "accepted", "", now, now, 0))
    return {**get(data, mid), "known": False, "retry": retry}


def mark(data, mid: str, status: str, error: str = "", sid: str = "", clock=time.time):
    if status not in STATUSES:
        raise ValueError(f"состояние: {', '.join(STATUSES)}")
    now = clock()
    _con(data).execute("UPDATE outbox_messages SET status = ?, error = ?, sid = CASE WHEN ? = '' THEN sid ELSE ? END, "
                       "updated_at = ?, confirmed_at = CASE WHEN ? = 'confirmed' THEN ? ELSE confirmed_at END "
                       "WHERE mid = ?", (status, str(error)[:300], sid, sid, now, status, now, str(mid)))


def recent(data, limit: int = 50, wid: str = "", status: tuple[str, ...] = ()) -> list[dict]:
    """Последние сообщения, новые сверху — восстановление владельцем (``GET /api/outbox``)."""
    where, args = [], []
    if wid:
        where.append("wid = ?")
        args.append(wid)
    if status:
        where.append(f"status IN ({','.join('?' * len(status))})")
        args += list(status)
    q = f"SELECT {','.join(COLS)} FROM outbox_messages" + (f" WHERE {' AND '.join(where)}" if where else "")
    rows = _con(data).execute(q + " ORDER BY created_at DESC LIMIT ?", (*args, max(1, min(int(limit), 500))))
    return [_row(r) for r in rows.fetchall()]


def lost(data, wid: str, uid: int | None = None, days: float = 7, limit: int = 20, clock=time.time) -> list[dict]:
    """Не дошедшие сообщения окна (``unconfirmed``; ``failed`` — ошибка, которую страница показала сразу и вернула текст
    в поле, сюда не идёт) с текстом — чтобы они были видны с любого устройства и
    после перезагрузки страницы, а не только там, где их набрали. ``uid`` — только свои (пусто — владелец видит все).
    Повторная отправка с тем же ``mid`` меняет состояние, и сообщение отсюда уходит."""
    now = clock()
    where = ["wid = ?", "(status = 'unconfirmed' OR (status = 'queued' AND updated_at < ?))",
             "created_at > ?"]
    args = [str(wid), now - QUEUE_STALE, now - days * 86400]
    if uid is not None:
        where.append("uid = ?")
        args.append(int(uid))
    rows = _con(data).execute(f"SELECT {','.join(COLS)} FROM outbox_messages WHERE {' AND '.join(where)} "
                              "ORDER BY created_at DESC LIMIT ?", (*args, max(1, min(int(limit), 50)))).fetchall()
    return [{"id": r["mid"], "text": r["text"], "status": r["status"], "error": r["error"], "at": r["created_at"]}
            for r in map(_row, rows)][::-1]


def states(data, mids: list[str]) -> dict[str, dict]:
    """Состояния по id — для пузырьков в панели: {mid: {status, error}} (текст не отдаём)."""
    mids = [str(m)[:80] for m in mids if m][:50]
    if not mids:
        return {}
    rows = _con(data).execute(f"SELECT mid, status, error FROM outbox_messages WHERE mid IN "
                              f"({','.join('?' * len(mids))})", mids).fetchall()
    return {m: {"status": s, "error": e} for m, s, e in rows}


def prune(data, days: int, clock=time.time):
    """Раз в час — убрать записи старше ``days`` дней (0 — хранить всё)."""
    now = clock()
    if days <= 0 or now - _pruned.get(str(data), 0) < 3600:
        return
    _pruned[str(data)] = now
    _con(data).execute("DELETE FROM outbox_messages WHERE created_at < ?", (now - days * 86400,))


# ---------- подтверждение: сообщение в разговоре агента ----------
def _norm(text: str) -> str:
    return re.sub(r"\s+", "", guest_unmark(str(text or "")))


def in_box(box: str | None, text: str) -> bool:
    """Наш текст так и лежит в поле ввода агента — Enter после вставки потерялся."""
    key = _norm(text)[:KEY]
    return bool(key) and box is not None and key in _norm(box)


def count(items: list[dict], text: str) -> int:
    """Сколько сообщений человека в ленте — это ``text`` (по началу без пробелов: переносы и обёртки не мешают)."""
    key = _norm(text)[:KEY]
    return sum(1 for m in items if m.get("role") == "user" and key in _norm(m.get("text"))) if key else 0


def watchable(text: str) -> bool:
    """Команды «/…», «!…» и «#…» агент в ленту сообщением не пишет — подтверждать нечем."""
    return not str(text or "").lstrip().startswith(("/", "!", "#"))


def watch(data, mid: str, text: str, look, baseline: int = 0, sleep=time.sleep, clock=time.time) -> str:
    """Следить, пока сообщение не появится в разговоре. ``look()`` → (сколько таких в ленте, занят ли агент, sid);
    None — окна больше нет. Занят (ход идёт, открыт вопрос) — сообщение в очереди: ждём. Свободен 30 с подряд, а
    сообщения нет — ``unconfirmed``. Возвращает итоговое состояние."""
    start, step, busy = clock(), 0, False
    while True:
        sleep(BUSY_EVERY if busy else CHECK[min(step, len(CHECK) - 1)])
        seen = look()
        if seen is None:
            break
        n, busy, sid = seen
        if n > baseline:
            mark(data, mid, "confirmed", sid=sid, clock=clock)
            return "confirmed"
        step = 0 if busy else step + 1
        if step >= len(CHECK) or clock() - start > WATCH_MAX:
            break
    mark(data, mid, "unconfirmed", "сообщения нет в разговоре агента", clock=clock)
    return "unconfirmed"
