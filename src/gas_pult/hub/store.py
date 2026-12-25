"""База «Мессенджера»: сущности, каналы, ссылка на пользователя пульта, журнал связей (только добавляем)."""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import sqlite3
import time
import unicodedata
from pathlib import Path

from gas_pult import taskcontact

KINDS = ("human", "agent")
# Канал «Входящих» (svc) → вид канала человека в taskcontact. Мосты: telegram, whatsapp, max, signal, vk; почта — mail.
SVC_KIND = {"telegram": "telegram", "whatsapp": "whatsapp", "max": "max", "maxweb": "max", "mail": "email",
            "sms": "sms", "phone": "phone"}
BRIDGE_ONLY = ("signal", "vk", "pult")        # без значения контакта: только чат моста; ``pult`` — окно агента
SVCS = (*SVC_KIND, *BRIDGE_ONLY)
NAME_MAX, NOTE_MAX, LABEL_MAX, CHAT_MAX = 80, 300, 40, 200

DDL = [
    """CREATE TABLE IF NOT EXISTS entities (id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('human', 'agent')),
       name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created REAL NOT NULL, archived REAL)""",
    """CREATE TABLE IF NOT EXISTS channels (id TEXT PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES entities (id),
       svc TEXT NOT NULL, value TEXT NOT NULL DEFAULT '', chat TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '',
       how TEXT NOT NULL, created REAL NOT NULL, closed REAL)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS channels_open_chat ON channels (svc, chat) WHERE closed IS NULL AND chat != ''",
    "CREATE INDEX IF NOT EXISTS channels_entity ON channels (entity_id)",
    """CREATE TABLE IF NOT EXISTS user_links (n INTEGER PRIMARY KEY AUTOINCREMENT,
       entity_id TEXT NOT NULL REFERENCES entities (id), uid TEXT NOT NULL, created REAL NOT NULL, closed REAL)""",
    """CREATE TABLE IF NOT EXISTS journal (n INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, action TEXT NOT NULL,
       entity_id TEXT NOT NULL, channel_id TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '')""",
]


def _name(s) -> str:
    return " ".join(str(s or "").split())[:NAME_MAX]


def norm(s) -> str:
    """Имя для сравнения подсказок: без регистра, «ё» = «е», без лишних знаков."""
    t = unicodedata.normalize("NFKC", str(s or "")).lower().replace("ё", "е")
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


class Hub:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextlib.contextmanager
    def _db(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fresh = not self.path.exists()
        con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            if fresh:
                os.chmod(self.path, 0o600)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys = ON")
            con.execute("PRAGMA journal_mode = WAL")
            for q in DDL:
                con.execute(q)
            yield con
        finally:
            con.close()

    # ---------- чтение ----------
    def listing(self, archived: bool = False) -> list[dict]:
        """Сущности с открытыми каналами и ссылкой на пользователя; свежие по имени."""
        with self._db() as c:
            where = "" if archived else " WHERE archived IS NULL"
            ents = [dict(r) for r in c.execute("SELECT * FROM entities" + where + " ORDER BY name COLLATE NOCASE")]
            chans: dict[str, list] = {}
            for r in c.execute("SELECT * FROM channels WHERE closed IS NULL ORDER BY created"):
                chans.setdefault(r["entity_id"], []).append(dict(r))
            q = "SELECT entity_id, uid FROM user_links WHERE closed IS NULL"
            links = {r["entity_id"]: r["uid"] for r in c.execute(q)}
        for e in ents:
            e["channels"], e["user"] = chans.get(e["id"], []), links.get(e["id"], "")
        return ents

    def get(self, eid: str) -> dict:
        e = next((x for x in self.listing(True) if x["id"] == eid), None)
        if e is None:
            raise LookupError("такого человека или агента нет")
        return e

    def owner_of(self, svc: str, chat: str) -> dict | None:
        """Сущность, к которой сейчас привязан чат (svc, chat), или None."""
        if not chat:
            return None
        with self._db() as c:
            r = c.execute("SELECT entity_id FROM channels WHERE svc=? AND chat=? AND closed IS NULL",
                          (svc, chat)).fetchone()
        return self.get(r["entity_id"]) if r else None

    def history(self, eid: str, limit: int = 50) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM journal WHERE entity_id=? ORDER BY n DESC LIMIT ?",
                                               (eid, limit))]

    # ---------- запись (только добавляем и закрываем) ----------
    def _log(self, c, action: str, eid: str, cid: str = "", note: str = ""):
        c.execute("INSERT INTO journal (at, action, entity_id, channel_id, note) VALUES (?, ?, ?, ?, ?)",
                  (time.time(), action, eid, cid, note[:200]))

    def add_entity(self, kind: str, name: str, note: str = "") -> dict:
        kind, name = str(kind or ""), _name(name)
        if kind not in KINDS:
            raise ValueError("сущность — человек или агент")
        if not name:
            raise ValueError("нужно имя")
        eid = "e-" + secrets.token_hex(5)
        with self._db() as c:
            c.execute("INSERT INTO entities (id, kind, name, note, created) VALUES (?, ?, ?, ?, ?)",
                      (eid, kind, name, " ".join(str(note or "").split())[:NOTE_MAX], time.time()))
            self._log(c, "create", eid, note=kind)
        return self.get(eid)

    def edit_entity(self, eid: str, name: str | None = None, note: str | None = None,
                    archived: bool | None = None) -> dict:
        self.get(eid)
        with self._db() as c:
            if name is not None:
                if not _name(name):
                    raise ValueError("нужно имя")
                c.execute("UPDATE entities SET name=? WHERE id=?", (_name(name), eid))
            if note is not None:
                c.execute("UPDATE entities SET note=? WHERE id=?", (" ".join(str(note).split())[:NOTE_MAX], eid))
            if archived is not None:                      # архив — флаг со временем; данные и связи остаются
                c.execute("UPDATE entities SET archived=? WHERE id=?", (time.time() if archived else None, eid))
                self._log(c, "archive" if archived else "restore", eid)
        return self.get(eid)

    def add_channel(self, eid: str, svc: str, *, value: str = "", chat: str = "", label: str = "",
                    confirmed: bool = False) -> dict:
        """Канал сущности: ``value`` — адрес контакта, который человек вписал сам (проверяется как у
        ``taskcontact.clean_channel``), или ``chat`` — чат моста из «Входящих» (только с ``confirmed``: связывает
        человек, не пульт). Один чат — у одной сущности; занят — ошибка с именем владельца связи."""
        ent = self.get(eid)
        svc, chat = str(svc or ""), str(chat or "")[:CHAT_MAX]
        if svc not in SVCS:
            raise ValueError("канал: " + ", ".join(SVCS))
        if ent["kind"] == "agent" and svc != "pult":
            raise ValueError("у агента один канал — его окно в пульте")
        if svc == "pult" and ent["kind"] != "agent":
            raise ValueError("окно пульта — канал агента")
        value = str(value or "").strip()
        if value:
            if svc not in SVC_KIND:
                raise ValueError("для этого канала адрес не нужен — выберите чат")
            value = taskcontact.clean_channel({"kind": SVC_KIND[svc], "value": value})["value"]
        if not value and not chat:
            raise ValueError("укажите адрес или выберите чат")
        if chat and not confirmed:
            raise PermissionError("связывает человек: подтвердите")
        if (other := self.owner_of(svc, chat)) is not None:
            raise ValueError(f"этот чат уже привязан к «{other['name']}» — сначала разъедините")
        cid = "c-" + secrets.token_hex(5)
        with self._db() as c:
            c.execute("INSERT INTO channels (id, entity_id, svc, value, chat, label, how, created)"
                      " VALUES (?,?,?,?,?,?,?,?)",
                      (cid, eid, svc, value, chat, " ".join(str(label or "").split())[:LABEL_MAX],
                       "chat" if chat else "manual", time.time()))
            self._log(c, "link", eid, cid, svc)
        return next(x for x in self.get(eid)["channels"] if x["id"] == cid)

    def unlink(self, cid: str) -> dict:
        """Разъединить: канал закрывается (время), запись и журнал остаются; чат снова «не привязан»."""
        with self._db() as c:
            r = c.execute("SELECT * FROM channels WHERE id=? AND closed IS NULL", (str(cid),)).fetchone()
            if r is None:
                raise LookupError("такой связи нет или она уже разъединена")
            c.execute("UPDATE channels SET closed=? WHERE id=?", (time.time(), cid))
            self._log(c, "unlink", r["entity_id"], cid, r["svc"])
        return self.get(r["entity_id"])

    def link_user(self, eid: str, uid: str) -> dict:
        """Связь с пользователем пульта — отдельной записью; контакт от этого пользователем не становится."""
        self.get(eid)
        uid = str(uid or "")
        if not re.fullmatch(r"\d{1,20}", uid):
            raise ValueError("пользователь пульта — число Telegram ID")
        with self._db() as c:
            c.execute("UPDATE user_links SET closed=? WHERE entity_id=? AND closed IS NULL", (time.time(), eid))
            c.execute("INSERT INTO user_links (entity_id, uid, created) VALUES (?, ?, ?)", (eid, uid, time.time()))
            self._log(c, "user_link", eid, note=uid)
        return self.get(eid)

    def unlink_user(self, eid: str) -> dict:
        self.get(eid)
        with self._db() as c:
            c.execute("UPDATE user_links SET closed=? WHERE entity_id=? AND closed IS NULL", (time.time(), eid))
            self._log(c, "user_unlink", eid)
        return self.get(eid)
