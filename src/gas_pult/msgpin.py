"""Закреплённые сообщения чата (GAS-122 PR3f, docs/MEMORY-MATRIX.md §11): человек отмечает важное сообщение, оно
остаётся под рукой в меню чата. Хранится у чата в ``projects.json`` (``sessions[sid].pins``) — тот же файл и тот же код
у владельца, участника и пространства (0015); идёт за разговором при смене поставщика (``supersede``).

Номер сообщения в журнале при смене модели сдвигается, поэтому ключ — хэш **роли, текста и времени до минуты**:
одинаковые короткие «ок», «да» в разное время — разные закрепления. Время сдвинулось — сообщение ищут по тексту и
роли, ближайшее по времени (``nearest``, им пользуется панель). Закрепление ничего не меняет в чате и ничего не
удаляет; открепить — тот же вызов (переключатель)."""

from __future__ import annotations

import hashlib
import re
import time

MAX = 30                 # закреплённых сообщений в чате
SNIPPET = 300            # знаков текста, которые храним (целиком сообщение — в журнале чата)
ROLES = ("user", "assistant")


def norm(text) -> str:
    return " ".join(str(text or "").split())


def minute(ts) -> str:
    """Время сообщения до минуты в виде «ГГГГ-ММ-ДД ЧЧ:ММ» (как в журнале); не разобрали — пусто."""
    m = re.search(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", str(ts or ""))
    return m.group(0).replace("T", " ") if m else ""


def key(role: str, text, ts="") -> str:
    """Ключ закрепления: роль + текст + минута."""
    raw = f"{role}\n{norm(text)}\n{minute(ts)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def make(role, text, ts="") -> dict:
    """Запись закрепления; пустой текст и неизвестная роль — ошибка (400)."""
    role = str(role or "")
    t = norm(text)
    if role not in ROLES:
        raise ValueError("закрепить можно сообщение человека или ответ агента")
    if not t:
        raise ValueError("в сообщении нет текста — закреплять нечего")
    return {"k": key(role, t, ts), "role": role, "text": t[:SNIPPET], "ts": minute(ts), "at": int(time.time())}


def nearest(pin: dict, cands: list[dict]) -> dict | None:
    """Сообщение для закрепления среди ``cands`` (``{role, text, ts}``): точный ключ, иначе тот же текст и роль,
    ближайшее по времени (время сдвинулось при смене модели)."""
    same = [c for c in cands if c.get("role") == pin.get("role") and norm(c.get("text"))[:SNIPPET] == pin.get("text")]
    for c in same:
        if key(c["role"], c.get("text"), c.get("ts")) == pin.get("k"):
            return c
    if not same:
        return None
    want = _epoch(pin.get("ts"))
    return min(same, key=lambda c: abs(_epoch(c.get("ts")) - want)) if want else same[0]


def _epoch(ts) -> float:
    m = minute(ts)
    try:
        return time.mktime(time.strptime(m, "%Y-%m-%d %H:%M")) if m else 0.0
    except ValueError:
        return 0.0
