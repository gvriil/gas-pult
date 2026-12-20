"""Сообщения панели человеку: напоминание всегда видно в самой панели (владелец 20.12: «панель — всегда канал»).

Напоминание пространства (``space_remind``) бот раньше слал только в Telegram и на телефон; не дошло — тишина: отметка
«отправлено» стояла, человек ничего не видел. Теперь каждое напоминание ещё и ложится сюда, и панель показывает его при
открытии (тост и плашка до «Понятно»). Если ни один внешний канал не донёс, у записи ``external: false`` и панель
добавляет «не дошло в Telegram/на телефон — подключите канал» со ссылкой на «Подключения».

Файл ``notices.json`` (0600, ``store``): ``{uid: [{id, t, kind, text, external, seen}]}``; до ``KEEP`` записей на
человека, прочитанные не удаляем сразу — старые уходят только по лимиту. Чужого не видно: вызовы — по ``uid``."""

from __future__ import annotations

import secrets
import time
from pathlib import Path

from gas_pult import store

FILE = "notices.json"
KEEP = 50
TEXT_MAX = 600


def path_of(data: Path) -> Path:
    return Path(data) / FILE


def add(data: Path, uid, text: str, external: bool, kind: str = "remind") -> dict:
    """Положить сообщение человеку ``uid``; ``external`` — донёс ли его хоть один внешний канал."""
    rec = {"id": secrets.token_hex(4), "t": int(time.time()), "kind": str(kind)[:20],
           "text": str(text or "")[:TEXT_MAX], "external": bool(external), "seen": False}

    def run(d):
        d[str(int(uid))] = [*(d.get(str(int(uid))) or []), rec][-KEEP:]
        return d
    store.update(path_of(data), run, name=FILE)
    return rec


def listing(data: Path, uid, unseen: bool = False, limit: int = 20) -> list[dict]:
    items = list(store.load(path_of(data), name=FILE).get(str(int(uid))) or [])
    if unseen:
        items = [x for x in items if not x.get("seen")]
    return items[-limit:]


def seen(data: Path, uid, nid: str = "") -> int:
    """Отметить прочитанным одно сообщение (``nid``) или все; сколько отметили."""
    n = [0]

    def run(d):
        for x in d.get(str(int(uid))) or []:
            if not x.get("seen") and (not nid or x.get("id") == nid):
                x["seen"] = True
                n[0] += 1
        return d
    store.update(path_of(data), run, name=FILE)
    return n[0]
