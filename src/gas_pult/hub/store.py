"""База «Мессенджера»: сущности, каналы, ссылка на пользователя пульта, журнал связей (только добавляем)."""

from __future__ import annotations

import contextlib
import hashlib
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
IMPORT_MAX = 100
FAV = "fav"                           # «Избранное» — такая же папка, только своя у каждого и без имени
FOLDERS_MAX, FOLDER_NAME_MAX = 30, 24
SEND_DUP_S = 60                       # то же сообщение тому же адресату после успешной отправки — повтор в этот срок
SEND_STUCK_S = 600                    # «идёт» дольше — считаем зависшей: не блокируем навсегда (таймаут моста — 90 с)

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


def _add_merged_into(con) -> None:
    """Версия 2 (26.12): «объединить» сущности — столбец ``merged_into``; у баз, где он уже есть, ничего не делаем."""
    if "merged_into" not in {r[1] for r in con.execute("PRAGMA table_info(entities)")}:
        con.execute("ALTER TABLE entities ADD COLUMN merged_into TEXT")


def _base_schema(con) -> None:
    """Версия 1: таблицы и индексы (``IF NOT EXISTS`` — у уже существующих баз без версии ничего не меняется)."""
    for q in DDL:
        con.execute(q)


def _add_signals(con) -> None:
    """Версия 3 (27.12): признаки контакта для объединения — телефон, почта, ник, имя по чату моста или адресу почты, с
    источником и датой (телефон в WhatsApp может смениться владельцем)."""
    con.execute("""CREATE TABLE IF NOT EXISTS signals (n INTEGER PRIMARY KEY AUTOINCREMENT, svc TEXT NOT NULL,
       chat TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, source TEXT NOT NULL, first REAL NOT NULL,
       seen REAL NOT NULL, UNIQUE (svc, chat, kind, value))""")
    con.execute("CREATE INDEX IF NOT EXISTS signals_value ON signals (kind, value)")


# Версия схемы — ``PRAGMA user_version`` (27.12, разбор архитектуры). Правила: только добавляющие миграции (новая
# таблица, новый столбец, новый индекс; столбцы и таблицы не удаляем и не переименовываем — откат выкладки на прежний
# код не ломает базу); у каждой — свой номер подряд, миграция сама проверяет, что делать нечего (``IF NOT EXISTS``,
# проверка столбца), чтобы база без номера (до 27.12) спокойно прошла все шаги. Новее, чем знает код, — не трогаем и
# номер не понижаем. Новая миграция: функция, запись здесь, тест в tests/test_hub_schema.py.
def _add_distinct(con) -> None:
    """Версия 4 (27.12): «Разные люди» — пары, которые человек пометил, что объединять не надо (запоминается)."""
    con.execute("CREATE TABLE IF NOT EXISTS distinct_pairs (a TEXT NOT NULL, b TEXT NOT NULL, at REAL NOT NULL,"
                " PRIMARY KEY (a, b))")


def _add_sends(con) -> None:
    """Версия 5 (27.12): учёт отправок по кнопке — по одной строке на операцию, **без текста** (только отпечаток)."""
    con.execute("""CREATE TABLE IF NOT EXISTS sends (op TEXT PRIMARY KEY, entity_id TEXT NOT NULL,
       channel_id TEXT NOT NULL, svc TEXT NOT NULL, chat TEXT NOT NULL, digest TEXT NOT NULL, state TEXT NOT NULL,
       pid TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS sends_digest ON sends (digest, created)")


def _add_marks(con) -> None:
    """Версия 6 (28.12): «Избранное» и свои папки. Чат или человек лежит в папке отметкой; сами чаты не двигаются и не
    прячутся. Снятая отметка и убранная папка — со временем ``closed``: их можно вернуть."""
    con.execute("CREATE TABLE IF NOT EXISTS folders (id TEXT PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL,"
                " closed REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS marks (folder TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL,"
                " closed REAL, PRIMARY KEY (folder, key))")


MIGRATIONS = {1: _base_schema, 2: _add_merged_into, 3: _add_signals, 4: _add_distinct, 5: _add_sends, 6: _add_marks}
SCHEMA_VERSION = max(MIGRATIONS)


def migrate(con) -> int:
    """Довести базу до ``SCHEMA_VERSION`` по одной миграции; вернуть номер, на котором база осталась."""
    have = con.execute("PRAGMA user_version").fetchone()[0]
    for n in sorted(MIGRATIONS):
        if n > have:
            MIGRATIONS[n](con)
            con.execute(f"PRAGMA user_version = {n}")
            have = n
    return have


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
            migrate(con)
            yield con
        finally:
            con.close()

    # ---------- чтение ----------
    def listing(self, archived: bool = False) -> list[dict]:
        """Сущности с открытыми каналами и ссылкой на пользователя; по имени. Объединённые в другую не показываются
        отдельно (с ``archived=True`` — показываются, у них ``merged_into``); у главной сущности их каналы идут в общем
        списке с пометкой ``from`` (имя) и ``from_entity``."""
        with self._db() as c:
            where = "" if archived else " WHERE archived IS NULL AND merged_into IS NULL"
            ents = [dict(r) for r in c.execute("SELECT * FROM entities" + where + " ORDER BY name COLLATE NOCASE")]
            chans: dict[str, list] = {}
            for r in c.execute("SELECT * FROM channels WHERE closed IS NULL ORDER BY created"):
                chans.setdefault(r["entity_id"], []).append(dict(r))
            q = "SELECT entity_id, uid FROM user_links WHERE closed IS NULL"
            links = {r["entity_id"]: r["uid"] for r in c.execute(q)}
            kids: dict[str, list] = {}
            for r in c.execute("SELECT id, name, merged_into FROM entities WHERE merged_into IS NOT NULL"):
                kids.setdefault(r["merged_into"], []).append((r["id"], r["name"]))
        for e in ents:
            own = chans.get(e["id"], [])
            for kid, kname in kids.get(e["id"], []):
                own += [{**x, "from": kname, "from_entity": kid} for x in chans.get(kid, [])]
            e["channels"], e["user"] = own, links.get(e["id"], "")
            e["merged"] = [{"id": k, "name": n} for k, n in kids.get(e["id"], [])]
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

    def open_chats(self) -> list[dict]:
        """Все привязанные сейчас чаты (канал, чат) — одним запросом."""
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT svc, chat FROM channels WHERE closed IS NULL AND chat<>''")]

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

    def log_send(self, eid: str, cid: str, svc: str, n: int) -> None:
        """След отправки в журнале связей: кому, каким каналом и сколько знаков — **без текста**."""
        with self._db() as c:
            self._log(c, "sent", eid, cid, f"{svc}, {int(n)} зн.")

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

    # ---------- «Избранное» и папки ----------
    def _keys(self, key: str) -> list[str]:
        """Все ключи одной строки списка: человек, объединённые с ним и их чаты (``u:канал:чат``); чат без карточки —
        один ключ. Отметка, поставленная до привязки чата к человеку, так не теряется."""
        key = str(key or "")
        if key.startswith("u:"):
            svc, _, chat = key[2:].partition(":")
            if svc not in SVCS or not chat or len(chat) > CHAT_MAX:
                raise ValueError("такого чата нет")
            return [key]
        e = self.get(key)
        return [e["id"], *(m["id"] for m in e["merged"]),
                *(f"u:{c['svc']}:{c['chat']}" for c in e["channels"] if c["chat"])]

    def marks(self) -> dict:
        """{favs: [ключ], folders: [{id, name, keys}]} — только действующие."""
        with self._db() as c:
            by: dict[str, list[str]] = {}
            for r in c.execute("SELECT folder, key FROM marks WHERE closed IS NULL ORDER BY at"):
                by.setdefault(r["folder"], []).append(r["key"])
            rows = c.execute("SELECT id, name FROM folders WHERE closed IS NULL ORDER BY created").fetchall()
        return {"favs": by.get(FAV, []),
                "folders": [{"id": r["id"], "name": r["name"], "keys": by.get(r["id"], [])} for r in rows]}

    def mark(self, key: str, folder: str, on: bool) -> dict:
        """Положить строку в папку (``FAV`` — «Избранное») или убрать из неё. Сам чат остаётся в общем списке."""
        keys, folder, now = self._keys(key), str(folder or ""), time.time()
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")                       # папку не уберут между проверкой и записью
            try:
                if folder != FAV and not c.execute("SELECT 1 FROM folders WHERE id=? AND closed IS NULL",
                                                   (folder,)).fetchone():
                    raise LookupError("такой папки нет")
                if on:
                    c.execute("INSERT INTO marks (folder, key, at) VALUES (?, ?, ?) ON CONFLICT (folder, key)"
                              " DO UPDATE SET at=excluded.at, closed=NULL", (folder, keys[0], now))
                else:
                    c.executemany("UPDATE marks SET closed=? WHERE folder=? AND key=? AND closed IS NULL",
                                  [(now, folder, k) for k in keys])
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise
        return self.marks()

    def folder(self, act: str, fid: str = "", name: str = "") -> dict:
        """Папка: create, rename, remove (чаты остаются), restore. Возвращает её id и все отметки."""
        name = " ".join(str(name or "").split())[:FOLDER_NAME_MAX]
        fid = str(fid or "")
        if act not in ("create", "rename", "remove", "restore"):
            raise ValueError("действие: create, rename, remove, restore")
        if act in ("create", "rename") and not name:
            raise ValueError("нужно название папки")
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")                       # две вкладки сразу: проверка и запись — одним шагом
            try:
                live = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM folders WHERE closed IS NULL")}
                if act in ("create", "rename") and any(norm(n) == norm(name) and i != fid for i, n in live.items()):
                    raise ValueError(f"папка «{name}» уже есть")
                if act in ("create", "restore") and fid not in live and len(live) >= FOLDERS_MAX:
                    raise ValueError(f"папок не больше {FOLDERS_MAX}")
                if act == "create":
                    fid = "f-" + secrets.token_hex(5)
                    c.execute("INSERT INTO folders (id, name, created) VALUES (?, ?, ?)", (fid, name, time.time()))
                elif not c.execute("SELECT 1 FROM folders WHERE id=?", (fid,)).fetchone():
                    raise LookupError("такой папки нет")
                elif act == "rename":
                    c.execute("UPDATE folders SET name=? WHERE id=?", (name, fid))
                else:
                    c.execute("UPDATE folders SET closed=? WHERE id=?", (time.time() if act == "remove" else None, fid))
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise
        return {"id": fid, **self.marks()}

    # ---------- объединение: флаг, ничего не переносится и не удаляется; отмена — снять флаг ----------
    def merge_preview(self, into: str, other: str) -> dict:
        """Что станет, если ``other`` объединить в ``into``: каналы ``other`` пойдут в общую ленту ``into``."""
        a, b = self.get(into), self.get(other)
        if a["id"] == b["id"]:
            raise ValueError("это один и тот же человек")
        if a["kind"] != "human" or b["kind"] != "human":
            raise ValueError("объединяются только люди")
        if a.get("merged_into") or b.get("merged_into"):
            raise ValueError("один из них уже объединён — сначала отмените")
        if b.get("merged"):
            raise ValueError(f"в «{b['name']}» уже объединены другие — сначала отмените их")
        if a["user"] and b["user"] and a["user"] != b["user"]:
            raise ValueError("у обоих своя связь с пользователем пульта — объединять нельзя")
        return {"into": {"id": a["id"], "name": a["name"]}, "from": {"id": b["id"], "name": b["name"]},
                "moves": [{"id": c["id"], "svc": c["svc"], "value": c["value"], "chat": bool(c["chat"])}
                          for c in b["channels"]],
                "keeps": len(a["channels"]), "user": a["user"] or b["user"]}

    def merge(self, into: str, other: str, confirmed: bool = False) -> dict:
        """Объединить: только после подтверждения человека. Каналы остаются у ``other`` (с их историей); главная
        сущность показывает их в своей ленте. Отмена — ``unmerge``."""
        pv = self.merge_preview(into, other)
        if not confirmed:
            raise PermissionError("объединяет человек: подтвердите")
        with self._db() as c:
            c.execute("UPDATE entities SET merged_into=? WHERE id=?", (into, other))
            self._log(c, "merge", into, note=other)
            self._log(c, "merged_into", other, note=into)
            if pv["user"] and not self.get(into)["user"]:
                c.execute("INSERT INTO user_links (entity_id, uid, created) VALUES (?, ?, ?)",
                          (into, pv["user"], time.time()))
        return self.get(into)

    def unmerge(self, other: str) -> dict:
        e = self.get(other)
        if not e.get("merged_into"):
            raise LookupError("этот человек не объединён")
        into = e["merged_into"]
        with self._db() as c:
            c.execute("UPDATE entities SET merged_into=NULL WHERE id=?", (other,))
            self._log(c, "unmerge", into, note=other)
            self._log(c, "unmerged", other, note=into)
        return self.get(into)

    def merge_suggest(self) -> list[dict]:
        """Подсказки «возможно, один человек»: два живых человека с одним именем (без регистра, «ё» = «е»). Объединяет
        только человек, после предпросмотра."""
        by: dict[str, list[dict]] = {}
        for e in self.listing():
            if e["kind"] == "human" and norm(e["name"]):
                by.setdefault(norm(e["name"]), []).append(e)
        return [{"a": {"id": x[0]["id"], "name": x[0]["name"]}, "b": {"id": x[1]["id"], "name": x[1]["name"]},
                 "why": "то же имя"} for x in by.values() if len(x) == 2]

    # ---------- признаки для объединения (hub/signals.py): только добавляем, ничего не удаляем ----------
    def signal_put(self, rows: list[dict]) -> int:
        """Записать признаки; повтор обновляет только время «видели» (дату первой записи и источник не трогает)."""
        now, n = time.time(), 0
        with self._db() as c:
            for r in rows or []:
                kind, value = str(r.get("kind") or ""), str(r.get("value") or "").strip()
                if kind not in ("phone", "email", "nick", "name") or not value or not r.get("chat"):
                    continue
                chat = str(r["chat"])[:CHAT_MAX]
                cur = c.execute("UPDATE signals SET seen=? WHERE svc=? AND chat=? AND kind=? AND value=?",
                                (now, r["svc"], chat, kind, value[:200]))
                if cur.rowcount == 0:
                    c.execute("INSERT INTO signals (svc, chat, kind, value, source, first, seen)"
                              " VALUES (?,?,?,?,?,?,?)",
                              (r["svc"], chat, kind, value[:200], str(r.get("source") or "")[:20], now, now))
                    n += 1
        return n

    def signal_rows(self) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT svc, chat, kind, value, source, first, seen FROM signals")]

    def distinct_add(self, keys_a, keys_b) -> int:
        """«Разные люди»: запомнить, что эти двое — не один человек (ключи «канал|чат»); больше не подсказываем."""
        now, n = time.time(), 0
        with self._db() as c:
            for x in {str(k)[:250] for k in keys_a}:
                for y in {str(k)[:250] for k in keys_b}:
                    if x != y:
                        n += c.execute("INSERT OR IGNORE INTO distinct_pairs (a, b, at) VALUES (?,?,?)",
                                       (min(x, y), max(x, y), now)).rowcount
        return n

    def distinct_set(self) -> set:
        with self._db() as c:
            return {(r["a"], r["b"]) for r in c.execute("SELECT a, b FROM distinct_pairs")}

    # ---------- стереть человека насовсем: только по кнопке человека, с предпросмотром и копией для отката ----------
    # Право на удаление (GDPR, ст. 17). Автоматически не стираем ничего (правило 25.11): предпросмотр → «Стереть» с
    # подтверждением → перед удалением рядом ложится копия стираемых строк (``<база>.erased/``, 0600) → «Вернуть» кладёт
    # строки обратно. Сама копия — тоже данные человека: она живёт, пока человек отдельным нажатием не сотрёт её
    # окончательно («Стереть копию»); сроком пульт её сам не удаляет. В журнале остаётся строка «erase» без имени и без
    # адресов: что стёрто (число каналов, записей) и когда.
    # Таблицы с полем ``entity_id``, добавленные поздними версиями схемы: стирание убирает и их. Новая такая таблица (с
    # адресатом, чатом, адресом) — сюда, иначе она переживёт стирание. Нет таблицы в базе — пропускаем.
    BY_ENTITY = ("sends",)

    @property
    def _bak(self) -> Path:
        return self.path.with_name(self.path.name + ".erased")

    @staticmethod
    def _chat_keys(chans: list[dict]) -> set[str]:
        return {f"{x['svc']}|{x['chat']}" for x in chans if x["chat"]}

    def _collect(self, c, eid: str) -> dict:
        """Все строки базы, где есть этот человек: он сам и объединённые в него записи, их каналы (в том числе
        закрытые), связь с пользователем, журнал, признаки для объединения и пары «разные люди»."""
        ents = [dict(r) for r in c.execute("SELECT * FROM entities WHERE id=? OR merged_into=?", (eid, eid))]
        if not any(e["id"] == eid for e in ents):
            raise LookupError("такого человека или агента нет")
        ids = [e["id"] for e in ents]
        ph = ",".join("?" * len(ids))
        chans = [dict(r) for r in c.execute(f"SELECT * FROM channels WHERE entity_id IN ({ph})", ids)]
        links = [dict(r) for r in c.execute(f"SELECT * FROM user_links WHERE entity_id IN ({ph})", ids)]
        jr = [dict(r) for r in c.execute(f"SELECT * FROM journal WHERE entity_id IN ({ph}) OR note IN ({ph})",
                                         ids + ids)]
        chats = {(x["svc"], x["chat"]) for x in chans if x["chat"]}
        vals = {str(x["value"]).strip().lower() for x in chans if x["value"]}
        sig = [dict(r) for r in c.execute("SELECT * FROM signals")
               if (r["svc"], r["chat"]) in chats or str(r["chat"]).strip().lower() in vals
               or (r["kind"] in ("phone", "email") and str(r["value"]).strip().lower() in vals)]
        keys = self._chat_keys(chans)
        pairs = [dict(r) for r in c.execute("SELECT * FROM distinct_pairs") if r["a"] in keys or r["b"] in keys]
        out = {"entities": ents, "channels": chans, "user_links": links, "journal": jr, "signals": sig,
               "distinct_pairs": pairs}
        for table in self.BY_ENTITY:                       # таблицы поздних версий схемы: есть не у каждой базы
            have = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            out[table] = [dict(r) for r in c.execute(f"SELECT * FROM {table} WHERE entity_id IN ({ph})", ids)] \
                if have else []
        return out

    def erase_preview(self, eid: str) -> dict:
        """Что сотрётся (без стирания): сам человек, объединённые в него записи, каналы с адресами, число записей."""
        with self._db() as c:
            d = self._collect(c, eid)
        me = next(e for e in d["entities"] if e["id"] == eid)
        return {"entity": {"id": eid, "name": me["name"], "kind": me["kind"]},
                "also": [{"id": e["id"], "name": e["name"]} for e in d["entities"] if e["id"] != eid],
                "channels": [{"svc": x["svc"], "value": x["value"], "chat": bool(x["chat"]),
                              "closed": bool(x["closed"])} for x in d["channels"]],
                "counts": {k: len(v) for k, v in d.items()},
                "outside": ["Входящие и история мессенджеров (стирается отдельно: «Стереть историю» у моста)",
                            "задачи и контакты в задачах", "уже отправленные письма и сообщения"],
                "backup": "Перед стиранием рядом сохранится копия; «Вернуть» кладёт всё обратно. Копия — тоже данные "
                          "человека: сотрите её окончательно кнопкой «Стереть копию»."}

    def erase(self, eid: str, confirmed: bool = False) -> dict:
        """Стереть насовсем — только после подтверждения человека. Сначала копия на диск (не записалась — ничего не
        стираем), потом удаление одной транзакцией. Возвращает ``{"backup": id, "counts": …}``."""
        import json

        if not confirmed:
            raise PermissionError("стирает человек: подтвердите")
        with self._db() as c:
            d = self._collect(c, eid)
            bid = time.strftime("%Y%m%d-%H%M%S") + "-" + eid
            self._bak.mkdir(parents=True, exist_ok=True, mode=0o700)
            f = self._bak / (bid + ".json")
            tmp = f.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as h:
                json.dump({"v": 1, "at": time.time(), "eid": eid, **d}, h, ensure_ascii=False)
                h.flush()
                os.fsync(h.fileno())
            os.replace(tmp, f)
            ids = [e["id"] for e in d["entities"]]
            ph = ",".join("?" * len(ids))
            c.execute("BEGIN")
            try:
                c.executemany("DELETE FROM signals WHERE n=?", [(x["n"],) for x in d["signals"]])
                c.executemany("DELETE FROM distinct_pairs WHERE a=? AND b=?",
                              [(x["a"], x["b"]) for x in d["distinct_pairs"]])
                c.executemany("DELETE FROM journal WHERE n=?", [(x["n"],) for x in d["journal"]])
                for table in self.BY_ENTITY:
                    if d[table]:
                        c.execute(f"DELETE FROM {table} WHERE entity_id IN ({ph})", ids)
                c.execute(f"DELETE FROM user_links WHERE entity_id IN ({ph})", ids)
                c.execute(f"DELETE FROM channels WHERE entity_id IN ({ph})", ids)
                c.execute(f"DELETE FROM entities WHERE id IN ({ph})", ids)
                self._log(c, "erase", eid, note=f"{len(d['channels'])} кан., {len(d['journal'])} зап., "
                                                f"{len(d['signals'])} призн.")
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                f.unlink(missing_ok=True)
                raise
        return {"backup": bid, "counts": {k: len(v) for k, v in d.items()}}

    def _backup_path(self, bid: str) -> Path:
        if not re.fullmatch(r"\d{8}-\d{6}-e-[0-9a-f]{10}", str(bid or "")):
            raise ValueError("нет такой копии")
        f = self._bak / (bid + ".json")
        if not f.is_file():
            raise LookupError("такой копии нет: её уже вернули или стёрли")
        return f

    def erased(self) -> list[dict]:
        """Копии стёртого: id, когда, кого (имя), сколько записей. Новые сверху."""
        import json

        out = []
        for f in sorted(self._bak.glob("*.json"), reverse=True) if self._bak.is_dir() else []:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                me = next(e for e in d["entities"] if e["id"] == d["eid"])
            except (OSError, ValueError, StopIteration, KeyError):
                continue
            out.append({"id": f.stem, "at": d.get("at"), "name": me["name"], "kind": me["kind"],
                        "counts": {k: len(d.get(k) or []) for k in
                                   ("entities", "channels", "user_links", "journal", "signals", "distinct_pairs")}})
        return out

    def erased_count(self) -> int:
        return len(list(self._bak.glob("*.json"))) if self._bak.is_dir() else 0

    def erase_restore(self, bid: str, confirmed: bool = False) -> dict:
        """Вернуть стёртое из копии. Занято (такой человек или тот же чат уже есть) — ничего не меняем. Вернули — копию
        убираем: те же строки снова в базе, второй экземпляр данных человека не нужен."""
        import json

        if not confirmed:
            raise PermissionError("возвращает человек: подтвердите")
        f = self._backup_path(bid)
        d = json.loads(f.read_text(encoding="utf-8"))
        with self._db() as c:
            have = {r["id"] for r in c.execute("SELECT id FROM entities")}
            if any(e["id"] in have for e in d["entities"]):
                raise ValueError("этот человек уже есть в базе — возвращать нечего")
            c.execute("BEGIN")
            try:
                for e in d["entities"]:
                    if e.get("merged_into") and e["merged_into"] not in have and e["merged_into"] != d["eid"]:
                        e = {**e, "merged_into": None}              # главную запись, куда его объединили, уже стёрли
                    cols = list(e)
                    c.execute(f"INSERT INTO entities ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                              [e[k] for k in cols])
                for table in ("channels", "user_links", "journal"):
                    for r in d[table]:
                        r = {k: v for k, v in r.items() if not (table != "channels" and k == "n")}
                        c.execute(f"INSERT INTO {table} ({','.join(r)}) VALUES ({','.join('?' * len(r))})",
                                  list(r.values()))                # без OR IGNORE: занятый чат — ошибка, а не пропуск
                for table in self.BY_ENTITY:
                    for r in d.get(table) or []:
                        c.execute(f"INSERT OR IGNORE INTO {table} ({','.join(r)}) VALUES ({','.join('?' * len(r))})",
                                  list(r.values()))
                for r in d["signals"]:
                    r = {k: v for k, v in r.items() if k != "n"}
                    c.execute(f"INSERT OR IGNORE INTO signals ({','.join(r)}) VALUES ({','.join('?' * len(r))})",
                              list(r.values()))
                for r in d["distinct_pairs"]:
                    c.execute("INSERT OR IGNORE INTO distinct_pairs (a, b, at) VALUES (?,?,?)",
                              (r["a"], r["b"], r["at"]))
                self._log(c, "erase_restore", d["eid"])
                c.execute("COMMIT")
            except sqlite3.IntegrityError as e:
                c.execute("ROLLBACK")
                raise ValueError("не получилось вернуть: чат уже привязан к другому человеку") from e
            except Exception:
                c.execute("ROLLBACK")
                raise
        f.unlink(missing_ok=True)
        return self.get(d["eid"])

    def erase_purge(self, bid: str, confirmed: bool = False) -> dict:
        """Стереть копию окончательно: после этого вернуть человека нельзя. Только по нажатию человека."""
        import json

        if not confirmed:
            raise PermissionError("стирает человек: подтвердите")
        f = self._backup_path(bid)
        eid = json.loads(f.read_text(encoding="utf-8")).get("eid", "")
        f.unlink()
        with self._db() as c:
            self._log(c, "erase_purge", eid)
        return {"ok": True}

    # ---------- импорт по галочкам ----------
    def import_items(self, items: list[dict], confirmed: bool = False) -> dict:
        """Каждому отмеченному чату — свой человек (или привязка к ``entity``). Только после подтверждения человека;
        группы не импортируются; занятый чат пропускается с причиной. Один сбой не отменяет остальных."""
        if not confirmed:
            raise PermissionError("импортирует человек: подтвердите выбор")
        out = {"created": [], "linked": [], "skipped": []}
        for it in list(items or [])[:IMPORT_MAX]:
            svc, chat = str(it.get("svc") or ""), str(it.get("chat") or "")
            try:
                if chat.endswith("@g.us") or chat.endswith("@broadcast") or chat == "status@broadcast":
                    raise ValueError("группа — не человек")
                if svc not in SVCS or not chat:
                    raise ValueError("нужны канал и чат")
                if (other := self.owner_of(svc, chat)) is not None:
                    raise ValueError(f"уже привязан к «{other['name']}»")
                eid = str(it.get("entity") or "")
                new = not eid
                if new:                                        # человека заводим, только когда чат точно свободен
                    eid = self.add_entity("human", _name(it.get("name")) or _name(chat))["id"]
                self.add_channel(eid, svc, chat=chat, confirmed=True)
                for alt in [str(x) for x in (it.get("also") or [])][:5]:   # тот же человек под вторым номером (lid)
                    if self.owner_of(svc, alt) is None and not alt.endswith(("@g.us", "@broadcast")):
                        self.add_channel(eid, svc, chat=alt, confirmed=True)
                (out["created"] if new else out["linked"]).append({"entity": eid, "svc": svc, "chat": chat})
            except (ValueError, LookupError, PermissionError) as e:
                out["skipped"].append({"svc": svc, "chat": chat, "why": str(e)[:120]})
        return out

    # ---------- учёт отправок по кнопке: одна операция — одна отправка ----------
    @staticmethod
    def send_digest(svc: str, chat: str, text: str) -> str:
        """Кому и что — без карточки: привязали чат к человеку между двумя нажатиями — это всё то же сообщение."""
        return hashlib.sha256(f"{svc}|{chat}|{text}".encode()).hexdigest()

    def send_begin(self, op: str, eid: str, cid: str, svc: str, chat: str, text: str, force: bool = False) -> dict:
        """Атомарно записать операцию. ``new`` — True только у того, кто записал первым: он и отправляет. Тот же ``op``
        (повтор после потерянного ответа, двойное нажатие) и то же сообщение тому же адресату за ``SEND_DUP_S`` секунд
        (вторая вкладка) возвращают прежнюю запись. Если прежняя отправка с неизвестным исходом — повтор только с
        ``force`` (человек проверил переписку)."""
        dg, now = self.send_digest(svc, chat, text), time.time()
        with self._db() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                row = c.execute("SELECT * FROM sends WHERE op=?", (op,)).fetchone()
                if row is not None:
                    if row["digest"] != dg:
                        raise ValueError("этот номер операции уже занят другим сообщением")
                    if row["state"] == "unknown" and force:       # человек проверил переписку: та же операция — заново
                        c.execute("UPDATE sends SET state='registered', pid='', updated=? WHERE op=?", (now, op))
                        c.execute("COMMIT")
                        return {"new": True, "op": op, "state": "registered", "pid": ""}
                    c.execute("COMMIT")
                    return {"new": False, **dict(row)}
                # «идёт» блокирует, пока выполняется (мост ждёт до 90 с — окно в 60 с давало дубль со второй вкладки);
                # успешная отправка — SEND_DUP_S; неизвестный исход — пока человек не подтвердит (force)
                dup = c.execute(
                    "SELECT * FROM sends WHERE digest=? AND ((state IN ('registered', 'granted') AND updated > ?) "
                    "OR (state = 'sent' AND updated > ?) OR state = 'unknown') ORDER BY created DESC LIMIT 1",
                    (dg, now - SEND_STUCK_S, now - SEND_DUP_S)).fetchone()
                if dup is not None and not (dup["state"] == "unknown" and force):
                    c.execute("COMMIT")
                    return {"new": False, "dup": True, **dict(dup)}
                c.execute("INSERT INTO sends (op, entity_id, channel_id, svc, chat, digest, state, created, updated)"
                          " VALUES (?, ?, ?, ?, ?, ?, 'registered', ?, ?)", (op, eid, cid, svc, chat, dg, now, now))
                c.execute("COMMIT")
            except BaseException:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
        return {"new": True, "op": op, "state": "registered", "pid": ""}

    def send_grant(self, op: str, pid: str) -> bool:
        """``registered`` → ``granted`` ровно один раз: победитель выдаёт «Да» и запускает отправку."""
        with self._db() as c:
            n = c.execute("UPDATE sends SET state='granted', pid=?, updated=? WHERE op=? AND state='registered'",
                          (pid, time.time(), op)).rowcount
        return n == 1

    def send_set(self, op: str, state: str) -> None:
        """Итог: ``sent`` — мост принял; ``failed`` — точно не ушло; ``unknown`` — мог уйти (таймаут, обрыв)."""
        if state not in ("sent", "failed", "unknown"):
            raise ValueError("состояние отправки: sent, failed, unknown")
        with self._db() as c:
            c.execute("UPDATE sends SET state=?, updated=? WHERE op=?", (state, time.time(), op))

    def send_get(self, op: str) -> dict | None:
        with self._db() as c:
            r = c.execute("SELECT op, entity_id, channel_id, svc, state, pid, created, updated FROM sends WHERE op=?",
                          (op,)).fetchone()
        return dict(r) if r else None
