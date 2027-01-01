"""Черновики фонового разбора: итог чата, обещание без задачи, отчёт. Решает только человек.

Состояния: ``draft`` → ``accepted`` или ``dismissed``; ``restore`` возвращает в ``draft``. Разбор умеет только создать
черновик и дополнить ещё не рассмотренный: решённое человеком он не меняет и второй раз не предлагает (``key``).
У каждого пункта — ссылка на исходный фрагмент (``ref``): чат или файл, время или строка, дословная цитата.
"""

from __future__ import annotations

import json
import re
import secrets

from gas_pult.workspace import store as st

KINDS = ("chat", "promise", "report")
ACTS = {"accept": "accepted", "dismiss": "dismissed", "restore": "draft"}
ID = re.compile(r"dr_[0-9a-f]{16}")


def _view(r: tuple) -> dict:
    i, kind, key, state, created, updated, title, body = r
    return {"id": i, "kind": kind, "key": key, "state": state, "created": created, "updated": updated, "title": title,
            **json.loads(body)}


COLS = "id, kind, key, state, created, updated, title, body"


def by_key(s: st.Store, key: str) -> dict | None:
    r = s.con.execute(f"SELECT {COLS} FROM draft WHERE ws = ? AND key = ?", (s.ws, key)).fetchone()
    return _view(r) if r else None


def save(s: st.Store, kind: str, key: str, title: str, body: dict) -> bool:
    """Создать черновик или обновить нерассмотренный; ``False`` — человек уже решил, не трогаем."""
    now, text = s.clock(), json.dumps(body, ensure_ascii=False)
    return s.con.execute(
        """INSERT INTO draft VALUES (?,?,?,?,'draft',?,?,?,?) ON CONFLICT (ws, key) DO UPDATE SET
             updated = excluded.updated, title = excluded.title, body = excluded.body WHERE state = 'draft'""",
        ("dr_" + secrets.token_hex(8), s.ws, kind, key, now, now, title[:160], text)).rowcount > 0


def listing(s: st.Store, state: str = "draft", limit: int = 100) -> list[dict]:
    rows = s.con.execute(f"SELECT {COLS} FROM draft WHERE ws = ? AND state = ? ORDER BY updated DESC, id LIMIT ?",
                         (s.ws, state, max(1, min(int(limit), 500))))
    return [_view(r) for r in rows]


def get(s: st.Store, did: str) -> dict:
    r = None
    if ID.fullmatch(str(did or "")):
        r = s.con.execute(f"SELECT {COLS} FROM draft WHERE ws = ? AND id = ?", (s.ws, did)).fetchone()
    if r is None:
        raise st.NotFound("такого черновика нет")
    return _view(r)


def act(s: st.Store, did: str, what: str) -> dict:
    """Решение человека. ``accept`` ничего не отправляет и не меняет в источнике — только отметка."""
    if what not in ACTS:
        raise ValueError("действие: accept, dismiss или restore")
    get(s, did)
    s.con.execute("UPDATE draft SET state = ?, updated = ? WHERE ws = ? AND id = ?", (ACTS[what], s.clock(), s.ws, did))
    s.log("draft", id=did, act=what)
    return get(s, did)
