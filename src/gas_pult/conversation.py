"""Своя история чата — не зависит от поставщика модели (P0 16.12; docs/adr/0003-chat-independent-of-provider.md).

Зачем. Журнал агента (Claude Code, Codex, Pi…) — файл программы поставщика. Он привязан к аккаунту, при смене
аккаунта копируется не целиком (живой чат 16.12: 115 сообщений из 1 384), другому агенту не читается, а удалить его
может сама программа. Пока он был единственной историей, чат принадлежал поставщику. Теперь у каждого разговора есть
своя запись у нас, а журнал — техническая сессия: их у чата сколько угодно, и ни одна не обязательна.

- ``conversation`` — чат. ``id`` — наш номер чата (``projects.chat_id_of``): не меняется ни с моделью, ни с аккаунтом.
- ``session`` — техническая сессия поставщика (журнал): какой агент, файл, докуда прочитан. Порядок в чате — ``n``.
- ``message`` — запись разговора: слова человека (``user``), ответ (``assistant``), вызов инструмента с итогом
  (``tool``), сводка сжатия (``summary``), пояснение пульта (``note``), разрыв ответа (``mark``). ``state`` у слов
  человека: ``wait`` — ждёт в очереди агента, ``read`` — отдано по ходу работы, ``taken`` — взято следующим ходом, а
  обычной записи нет (агента убили), ``void`` — очередь заменена обычной записью (в ленте не показываем).
- ``entry`` — какая запись на каком месте в какой сессии. Копия журнала несёт те же записи: текст храним один раз
  (16.12: из 120 тыс. записей разных — 46 тыс.).

Правила:
- **Только добавляем.** Журнал исчез, укоротился или переписан — наши записи остаются; повтор импорта не создаёт
  дублей (ключ записи — её ``uuid`` в журнале; у действия — ещё и номер вызова: сам по себе он не уникален).
- **Ровно один раз.** Записи и «докуда прочитано» — одной транзакцией; бот и панель пишут в одну базу.
- **Без секретов и рассуждений модели.** Текст — через ``secrets_guard.redact``; блоки ``thinking`` не берём.
- Вывод инструментов — с обрезкой (``OUT_MAX``): для продолжения важны начало, конец и итог, полный — в журнале.

База — отдельный файл ``<данные>/conversations.sqlite3`` (0600, WAL): откат — выключить ``GAS_PULT_CONVERSATIONS=0``,
остальные данные пульта не затронуты. Только стандартная библиотека.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from gas_pult import handoff, secrets_guard, transcripts

DB_NAME = "conversations.sqlite3"
ENV = "GAS_PULT_CONVERSATIONS"
BUSY_MS = 10_000
BLOCK = 4 << 20                             # журнал читаем кусками: память не растёт с размером файла
TAIL = 64
TEXT_MAX = 400_000                          # слова человека и ответ — практически целиком
IN_MAX, OUT_MAX = 1_000, 2_000              # вызов инструмента и его вывод — с обрезкой
CLAUDE = "claude"

# Схема по номеру: user_version = число выполненных шагов (как sqlstore.SCHEMA). Шаги только добавляются.
SCHEMA = [
    ["""CREATE TABLE conversation (id TEXT PRIMARY KEY, scope TEXT NOT NULL DEFAULT 'owner',
            project TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', created REAL NOT NULL,
            updated REAL NOT NULL) WITHOUT ROWID""",
     # AUTOINCREMENT — номер стёртой сессии не достанется новой, пока прежнюю ещё кто-то читает
     """CREATE TABLE session (id INTEGER PRIMARY KEY AUTOINCREMENT, conv TEXT NOT NULL REFERENCES conversation(id),
            n INTEGER NOT NULL DEFAULT 0, harness TEXT NOT NULL, sid TEXT NOT NULL, home TEXT NOT NULL DEFAULT '',
            path TEXT NOT NULL DEFAULT '', file TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '',
            ino INTEGER NOT NULL DEFAULT 0, offset INTEGER NOT NULL DEFAULT 0, tail TEXT NOT NULL DEFAULT '',
            queue TEXT NOT NULL DEFAULT '', count INTEGER NOT NULL DEFAULT 0, epoch INTEGER NOT NULL DEFAULT 0,
            created REAL NOT NULL, seen REAL NOT NULL DEFAULT 0, lost REAL NOT NULL DEFAULT 0,
            UNIQUE (harness, sid))""",
     "CREATE INDEX session_conv ON session (conv, n)",
     """CREATE TABLE message (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, alt TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL, state TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
            ts TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', meta TEXT NOT NULL DEFAULT '')""",
     "CREATE UNIQUE INDEX message_alt ON message (alt) WHERE alt != ''",
     # очередь сообщений — единицы записей: без своего индекса каждый запрос человека просматривал всю базу
     "CREATE INDEX message_queue ON message (text) WHERE alt = '' AND state != ''",
     """CREATE TABLE entry (session INTEGER NOT NULL REFERENCES session(id), pos INTEGER NOT NULL,
            msg INTEGER NOT NULL REFERENCES message(id), PRIMARY KEY (session, pos)) WITHOUT ROWID""",
     "CREATE UNIQUE INDEX entry_msg ON entry (msg, session)",
     # чат удалён окончательно: его журналы, если где-то остались, обратно не импортируем
     "CREATE TABLE gone (sid TEXT PRIMARY KEY, at REAL NOT NULL) WITHOUT ROWID"],
    # журнал смен: кто вёл чат дальше, почему и что ему передали (``report`` — отчёт context.build, без текста)
    ["""CREATE TABLE switch (id INTEGER PRIMARY KEY, conv TEXT NOT NULL, at REAL NOT NULL, old TEXT NOT NULL,
            new TEXT NOT NULL, why TEXT NOT NULL, profile TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',
            who TEXT NOT NULL DEFAULT '', report TEXT NOT NULL DEFAULT '')""",
     "CREATE INDEX switch_conv ON switch (conv, id)"],
]
ROLES = ("user", "assistant", "tool", "summary", "note", "mark")


def enabled() -> bool:
    return os.environ.get(ENV, "1").strip() not in ("0", "off", "false", "no")


@dataclass
class Row:
    """Запись разговора в общем для всех агентов виде. При разборе журнала бывают и служебные ``role``: ``result`` —
    итог инструмента, ``enqueue`` / ``dequeue`` / ``remove`` / ``queued`` — очередь сообщений Claude Code, ``meta`` —
    запрос не от человека (расписание, хук): в базу не идёт."""
    key: str
    role: str
    text: str = ""
    ts: str = ""
    model: str = ""
    meta: dict = field(default_factory=dict)
    state: str = ""
    id: int = 0


@dataclass(frozen=True)
class Ref:
    """Техническая сессия поставщика: где лежит журнал. ``home`` — папка Claude участника, "" — владельца."""
    sid: str
    harness: str = CLAUDE
    path: str = ""
    home: str = ""
    file: str = ""


def cut(text: str, limit: int) -> str:
    """Длинный текст — начало и конец: у вывода команд итог обычно внизу."""
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    return f"{text[:head]}\n… пропущено {len(text) - limit} знаков …\n{text[-(limit - head):]}"


def clean(text: str, limit: int = TEXT_MAX) -> str:
    """Текст без секретов и не длиннее предела. Секреты убираем до обрезки: иначе половина ключа не узнаётся."""
    text = str(text or "")
    if len(text) > limit * 3:
        text = cut(text, limit * 3)
    return cut(secrets_guard.redact(text)[0], limit)


# ---------- журнал Claude Code → записи ----------

def _result_text(content) -> str:
    if isinstance(content, str):
        return content
    out = []
    for b in content or [] if isinstance(content, list) else []:
        if isinstance(b, dict):
            out.append(str(b.get("text") or "") if b.get("type") == "text" else
                       f"[{b.get('type') or 'вложение'}]" if b.get("type") != "tool_reference" else "")
    return "\n".join(x for x in out if x)


def _usage(msg: dict) -> dict:
    u = msg.get("usage") or {}
    out = {k: int(u.get(n) or 0) for k, n in (("in", "input_tokens"), ("out", "output_tokens"),
                                              ("cr", "cache_read_input_tokens"), ("cw", "cache_creation_input_tokens"))}
    return {k: v for k, v in out.items() if v}


def claude_rows(e: dict, last_mid: str = "") -> list[Row]:
    """Строка журнала Claude Code → записи разговора. ``last_mid`` — id прошлого ответа API: расход у блоков одного
    ответа одинаковый, считаем его один раз. Итог инструмента приходит отдельной строкой: ``role="result"``, в базе
    он дополняет запись вызова."""
    if not isinstance(e, dict) or e.get("isSidechain"):
        return []
    kind, uid, ts = e.get("type"), str(e.get("uuid") or ""), str(e.get("timestamp") or "")
    if kind == "queue-operation":
        return _queue(e, ts)
    if not uid:
        return []
    msg = e.get("message") if isinstance(e.get("message"), dict) else {}
    content = msg.get("content")
    if kind == "assistant":
        return [] if transcripts.is_filler(e) else _assistant(e, msg, content, uid, ts, last_mid)
    if kind == "user":
        if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            cut = {"cut": 1} if e.get("toolDenialKind") == "user-rejected" else {}
            return [Row(str(b.get("tool_use_id") or ""), "result", clean(_result_text(b.get("content")), OUT_MAX), ts,
                        meta={**({"error": 1} if b.get("is_error") else {}), **cut})
                    for b in content if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id")]
        text = transcripts.text_of(content).strip()
        if e.get("isCompactSummary"):
            return [Row(uid, "summary", clean(text), ts)]
        if transcripts.is_real_prompt(e):
            return [_prompt(uid, text, ts, content)]
        if e.get("isMeta"):                              # слова не человека, но взятое из очереди на этом нашлось
            return [Row(uid, "meta", ts=ts)]
        return [Row(uid, "mark", ts=ts)] if transcripts.is_service(text) else []
    if kind == "attachment" and (a := e.get("attachment") or {}).get("type") == "queued_command":
        raw = transcripts.text_of(a.get("prompt")) if isinstance(a.get("prompt"), list) else str(a.get("prompt") or "")
        if a.get("commandMode", "prompt") != "prompt" or transcripts.is_service(raw):
            return [Row(uid, "mark", ts=ts)]
        row = _prompt(uid, raw.strip(), ts, a.get("prompt"))
        row.role, row.state = "queued", "read"                   # отдано агенту по ходу работы
        return [row] if row.text else []
    if kind == "system" and transcripts.BLOCKED in str(e.get("content") or ""):
        why = str(e["content"]).split(transcripts.BLOCKED, 1)[1].lstrip(" :\n")
        return [Row(uid, "note", clean(why), ts)]
    return []


def _queue(e: dict, ts: str) -> list[Row]:
    """Очередь Claude Code: сообщение, отправленное во время ответа. У старых версий это единственный его след —
    пропустить нельзя (сверка 16.12: без очереди терялись слова человека). Служебные вставки — только место в очереди:
    ``dequeue`` берёт самое старое."""
    op, raw = e.get("operation"), str(e.get("content") or "")
    mark = hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:12]
    if op == "enqueue":
        row = _prompt(f"q:{ts}:{mark}", raw.strip(), ts, None)
        row.role, row.state, row.meta["h"] = "enqueue", "wait", mark
        if transcripts.is_service(raw):
            row.text = ""
        return [row]
    return [Row(mark, op, ts=ts)] if op in ("dequeue", "remove") else []


def _prompt(uid: str, text: str, ts: str, content) -> Row:
    text = transcripts.PASTED.sub("", text).strip()
    meta = {}
    if (bare := transcripts.guest_unmark(text)) and bare != text:
        meta["guest"], text = 1, bare                            # писал человек по ссылке, а не владелец
    if n := sum(isinstance(b, dict) and b.get("type") == "image" for b in content) if isinstance(content, list) else 0:
        meta["images"] = n
    if text.startswith("[Request interrupted"):
        meta["stop"] = 1                                         # человек остановил ответ
    return Row(uid, "user", clean(text), ts, meta=meta)


def _assistant(e: dict, msg: dict, content, uid: str, ts: str, last_mid: str) -> list[Row]:
    model, mid, out = str(msg.get("model") or ""), str(msg.get("id") or ""), []
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
    for k, b in enumerate(blocks if isinstance(blocks, list) else []):
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text" and str(b.get("text") or "").strip():
            meta = {"error": 1} if e.get("isApiErrorMessage") or model == "<synthetic>" else {}
            out.append(Row(f"{uid}:{k}" if k else uid, "assistant", clean(b["text"].strip()), ts, model, meta))
        elif b.get("type") in ("tool_use", "server_tool_use") and b.get("id"):
            arg = b.get("input") if isinstance(b.get("input"), dict) else {}
            meta = {"name": str(b.get("name") or "")[:120], "arg": clean(_arg(arg), IN_MAX)}
            # номер вызова уникален не у всех: у Kimi в каждом чате «functions.Read:0» (17.12) — ключом он быть не может
            out.append(Row(f"{uid or ts}:{b['id']}", "tool", "", ts, model, meta))
    if out and mid and mid != last_mid and (u := _usage(msg)):
        out[0].meta["usage"] = u
    if out and mid:
        out[0].meta["mid"] = mid
    return out


def _arg(arg: dict) -> str:
    """Суть вызова инструмента: команда, файл, запрос — без содержимого файлов целиком."""
    for k in ("command", "file_path", "path", "pattern", "url", "query", "prompt", "description"):
        if isinstance(arg.get(k), str) and arg[k].strip():
            return arg[k]
    return json.dumps(arg, ensure_ascii=False) if arg else ""


# ---------- база ----------

class Store:
    """База разговоров. Один экземпляр на процесс; соединение — своё у каждого потока."""

    KEEP = 24                                                    # разобранные ленты прежних сессий — в памяти

    def __init__(self, data: Path):
        self.file = Path(data) / DB_NAME
        self._local = threading.local()
        self._lock = threading.Lock()
        self._busy: dict[str, threading.Lock] = {}               # одна сессия — один читатель журнала в процессе
        self._feeds: OrderedDict[tuple, list] = OrderedDict()

    # --- соединение и схема
    def db(self) -> sqlite3.Connection:
        con = getattr(self._local, "con", None)
        if con is not None and getattr(self._local, "file", None) == self.file:
            return con
        fresh = not self.file.exists()
        self.file.parent.mkdir(parents=True, exist_ok=True)
        if fresh:
            with contextlib.suppress(FileExistsError):
                os.close(os.open(self.file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        con = sqlite3.connect(self.file, timeout=BUSY_MS / 1000, isolation_level=None, check_same_thread=False)
        con.execute(f"PRAGMA busy_timeout = {BUSY_MS}")
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = NORMAL")               # после сбоя питания дочитаем из журнала агента
        con.execute("PRAGMA cache_size = -16384")                # ключи записей случайны: с 2 МБ по умолчанию импорт
        con.execute("PRAGMA mmap_size = 268435456")              # упирался в чтение страниц (замер 16.12)
        self._migrate(con)
        self._local.con, self._local.file = con, self.file
        return con

    def close(self):
        """Закрыть соединение этого потока (временная база, ``continuation.gather``)."""
        if con := getattr(self._local, "con", None):
            self._local.con = None
            con.close()

    @staticmethod
    def _migrate(con: sqlite3.Connection):
        have = con.execute("PRAGMA user_version").fetchone()[0]
        if have >= len(SCHEMA):
            return                                               # база новее кода (откат версии): шаги только добавляют
        con.execute("BEGIN IMMEDIATE")
        try:
            have = con.execute("PRAGMA user_version").fetchone()[0]
            for step in SCHEMA[have:]:
                for sql in step:
                    con.execute(sql)
            con.execute(f"PRAGMA user_version = {max(have, len(SCHEMA))}")
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise

    @contextlib.contextmanager
    def tx(self):
        con = self.db()
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise

    # --- чат и его технические сессии
    def link(self, conv: str, refs: list[Ref], scope: str = "owner", project: str = "",
             title: str = "") -> list[tuple[Ref, int]]:
        """Чат ``conv`` и его журналы по порядку (первый — самый старый). Новые сессии добавляются, у знакомых меняется
        порядок и чат: копия, которую связали позже, переезжает вместе со своими записями. Возвращает журналы с id
        сессий — без тех, что удалены окончательно."""
        con, now = self.db(), time.time()

        def alive(refs):
            return [r for r in refs if not con.execute("SELECT 1 FROM gone WHERE sid = ?", (r.sid,)).fetchone()]
        refs = alive(refs)
        if not conv or not refs:
            return []
        have = con.execute("SELECT harness, sid, id, n FROM session WHERE conv = ? ORDER BY n", (conv,)).fetchall()
        known = con.execute("SELECT scope, project, title FROM conversation WHERE id = ?", (conv,)).fetchone()
        if known == (scope, project or (known or ("", "", ""))[1], title or (known or ("", "", ""))[2]) and \
                [(h, s) for h, s, _, _ in have] == [(r.harness, r.sid) for r in refs]:
            return list(zip(refs, (i for _, _, i, _ in have), strict=True))      # всё уже так — без записи
        ids = []
        with self.tx() as con:
            if not (refs := alive(refs)):                        # стёрли, пока мы готовились
                return []
            con.execute("""INSERT INTO conversation (id, scope, project, title, created, updated) VALUES (?,?,?,?,?,?)
                           ON CONFLICT (id) DO UPDATE SET scope = excluded.scope, updated = excluded.updated,
                             project = CASE excluded.project WHEN '' THEN project ELSE excluded.project END,
                             title = CASE excluded.title WHEN '' THEN title ELSE excluded.title END""",
                        (conv, scope, project, title, now, now))
            mine = {(r.harness, r.sid) for r in refs}
            rest = [i for h, s, i, _ in have if (h, s) not in mine]     # сессии, о которых цепочка забыла, — первыми
            for n, i in enumerate(rest):
                con.execute("UPDATE session SET n = ? WHERE id = ?", (n, i))
            for n, r in enumerate(refs, len(rest)):
                con.execute("""INSERT INTO session (conv, n, harness, sid, home, path, file, created)
                               VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (harness, sid) DO UPDATE SET conv = excluded.conv,
                                 n = excluded.n, home = excluded.home,
                                 path = CASE excluded.path WHEN '' THEN path ELSE excluded.path END,
                                 file = CASE excluded.file WHEN '' THEN file ELSE excluded.file END""",
                            (conv, n, r.harness, r.sid, r.home, r.path, r.file, now))
                ids.append((r, con.execute("SELECT id FROM session WHERE harness = ? AND sid = ?",
                                           (r.harness, r.sid)).fetchone()[0]))
        return ids

    def sessions(self, conv: str) -> list[dict]:
        cols = ("id", "n", "harness", "sid", "home", "path", "file", "owner", "count", "seen", "lost")
        q = self.db().execute(f"SELECT {', '.join(cols)} FROM session WHERE conv = ? ORDER BY n, id", (conv,))
        return [dict(zip(cols, r, strict=True)) for r in q]

    def harness_of(self, sid: str) -> str:
        """Какой агент вёл сессию (по прежним импортам); не знаем — ""."""
        r = self.db().execute("SELECT harness FROM session WHERE sid = ?", (sid,)).fetchone()
        return r[0] if r else ""

    def conversation_of(self, harness: str, sid: str) -> str:
        r = self.db().execute("SELECT conv FROM session WHERE harness = ? AND sid = ?", (harness, sid)).fetchone()
        return r[0] if r else ""

    def has(self, sids: list[str]) -> bool:
        q = f"SELECT 1 FROM session WHERE count > 0 AND sid IN ({','.join('?' * len(sids))}) LIMIT 1"
        return bool(sids) and self.db().execute(q, sids).fetchone() is not None

    def index(self) -> list[dict]:
        """Сессии всех чатов по порядку — для списка «Завершённых» (``chatlist.py``): сотни строк, без текста."""
        cols = ("id", "conv", "sid", "harness", "home", "path", "file", "count", "project", "title")
        q = self.db().execute("""SELECT s.id, s.conv, s.sid, s.harness, s.home, s.path, s.file, s.count, c.project,
                                   c.title FROM session s JOIN conversation c ON c.id = s.conv
                                 ORDER BY s.conv, s.n, s.id""")
        return [dict(zip(cols, r, strict=True)) for r in q]

    def about(self, sessions: list[int]) -> dict:
        """О чате коротко: ``last`` — когда последнее сообщение, ``msgs`` — сколько сообщений человека, ``model`` — кто
        ответил последним."""
        con, where = self.db(), f"e.session IN ({','.join('?' * len(sessions))})"
        n, last = con.execute(f"""SELECT count(DISTINCT CASE m.role WHEN 'user' THEN m.id END), max(m.ts)
                                  FROM entry e JOIN message m ON m.id = e.msg
                                  WHERE {where} AND m.role IN ('user', 'assistant')""", sessions).fetchone()
        model = con.execute(f"""SELECT m.model FROM entry e JOIN message m ON m.id = e.msg
                                WHERE {where} AND m.role = 'assistant' AND m.model NOT IN ('', '<synthetic>')
                                ORDER BY m.ts DESC, e.pos DESC LIMIT 1""", sessions).fetchone()
        return {"last": last or "", "msgs": n, "model": model[0] if model else ""}

    def first(self, sids: list[str]) -> str:
        """С чего начали разговор: первое сообщение человека в первой из этих сессий, где оно есть."""
        q = """SELECT m.text FROM session s JOIN entry e ON e.session = s.id JOIN message m ON m.id = e.msg
               WHERE s.sid = ? AND m.role = 'user' ORDER BY e.pos LIMIT 1"""
        return next((r[0] for s in sids if (r := self.db().execute(q, (s,)).fetchone())), "")

    # --- импорт
    def _guard(self, key: str) -> threading.Lock:
        with self._lock:
            return self._busy.setdefault(key, threading.Lock())

    def sync_claude(self, ses: int, f: Path) -> int:
        """Дочитать журнал Claude Code (только новые полные строки). Возвращает число новых записей."""
        with self._guard(f"s{ses}"):
            return self._sync_claude(ses, Path(f))

    def _sync_claude(self, ses: int, f: Path) -> int:
        row, added = self.db().execute("SELECT ino, offset, tail FROM session WHERE id = ?", (ses,)).fetchone(), 0
        if not row:
            raise LookupError("нет такой сессии")
        ino, offset, print_ = row
        was, tail = (ino, offset), b""                           # что видели: другой процесс мог дочитать раньше нас
        try:
            fh = open(f, "rb")                                   # noqa: SIM115 — закрывается в finally ниже
        except OSError:
            return self.lost(ses)
        try:
            st = os.fstat(fh.fileno())
            if offset:
                fh.seek(max(0, offset - TAIL))
                tail = fh.read(offset - fh.tell())
                if st.st_ino != ino or st.st_size < offset or _print(tail) != print_:
                    offset, tail = 0, b""                        # переписан — с начала; повторы отсекут ключи записей
            if st.st_size == offset:
                return 0
            fh.seek(offset)
            carry, mid, start, start_tail, again = b"", "", offset, tail, not offset
            while block := fh.read(BLOCK):
                buf = carry + block
                z = buf.rfind(b"\n") + 1
                carry = buf[z:]
                if not z:
                    continue
                rows, owner, mid = self._parse(buf[:z], mid)
                end, end_tail = start + z, (start_tail + buf[max(0, z - TAIL):z])[-TAIL:]
                got = self._write(ses, rows, was, (st.st_ino, end, end_tail), owner, again)
                if got < 0:                                      # другой процесс уже дочитал — его записи те же
                    return added
                added, start, start_tail, was, again = added + got, end, end_tail, (st.st_ino, end), False
            return added
        finally:
            fh.close()

    @staticmethod
    def _parse(data: bytes, mid: str) -> tuple[list[Row], str, str]:
        rows, owner = [], ""
        for raw in data.split(b"\n"):
            if not raw:
                continue
            try:
                e = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            if e.get("type") == "session-owner":
                owner = owner_mark(e.get("accountUuid")) or owner
                continue
            got = claude_rows(e, mid)
            rows += got
            mid = next((r.meta["mid"] for r in got if r.meta.get("mid")), mid)
        return rows, owner, mid

    def _write(self, ses: int, rows: list[Row], was: tuple[int, int], now: tuple[int, int, bytes], owner: str,
               again: bool) -> int:
        """Записи и новая отметка «докуда прочитано» — одной транзакцией. -1 — отметка уже не та (прочитал другой) или
        чат тем временем стёрли. ``again`` — журнал читаем с начала: очередь тоже с начала."""
        with self.tx() as con:
            row = con.execute("SELECT ino, offset, count, queue FROM session WHERE id = ?", (ses,)).fetchone()
            if not row or row[:2] != was:
                return -1
            count, w = row[2], _Writer(con, ses, row[2], None if again else _load(row[3]))
            for r in rows:
                w.put(r)
            con.execute("""UPDATE session SET ino = ?, offset = ?, tail = ?, queue = ?, count = ?, seen = ?, lost = 0,
                             owner = CASE ? WHEN '' THEN owner ELSE ? END WHERE id = ?""",
                        (*now[:2], _print(now[2]), _dump({"q": w.queue, "t": w.taken} if w.queue or w.taken else None),
                         w.count, time.time(), owner, owner, ses))
            if w.count > count:
                self._touch(con, ses)
            return w.count - count

    @staticmethod
    def _touch(con: sqlite3.Connection, ses: int):
        con.execute("UPDATE conversation SET updated = ? WHERE id = (SELECT conv FROM session WHERE id = ?)",
                    (time.time(), ses))

    def lost(self, ses: int) -> int:
        """Журнала нет на диске: записи остаются, отмечаем, с какого времени продолжить его нельзя. Журнал, который мы
        ни разу не видели, — не потеря: у нового окна его ещё нет."""
        row = self.db().execute("SELECT lost, count FROM session WHERE id = ?", (ses,)).fetchone()
        if row and not row[0] and row[1]:
            with self.tx() as con:
                con.execute("UPDATE session SET lost = ? WHERE id = ? AND lost = 0", (time.time(), ses))
        return 0

    def sync_items(self, ses: int, items: list[dict], model: str = "") -> int:
        """Журнал другого агента (Codex, Pi, OpenCode, Hermes, Antigravity): уже собранные реплики ``{role, text, ts}``.
        Последняя реплика растёт, пока агент пишет, — её обновляем; если история переписана с какого-то места —
        старое остаётся, новое добавляется следом."""
        with self._guard(f"s{ses}"), self.tx() as con:
            count, epoch = con.execute("SELECT count, epoch FROM session WHERE id = ?", (ses,)).fetchone()
            mark = f"s{ses}e{epoch}i"
            base = {k: (i, r, t, n) for i, k, r, t, *n in con.execute(
                """SELECT m.id, m.key, m.role, m.ts, length(m.text), substr(m.text, -64) FROM entry e
                   JOIN message m ON m.id = e.msg WHERE e.session = ?""", (ses,)) if k.startswith(mark)}
            at = next((n for n, it in enumerate(items) if (b := base.get(f"{mark}{n}")) and b[1] != "mark"
                       and (b[1], b[2]) != (_role(it), str(it.get("ts") or ""))), None)
            if at is not None:
                epoch, mark, base = epoch + 1, f"s{ses}e{epoch + 1}i", {}
            w, changed, first = _Writer(con, ses, count), 0, not base
            for n, it in enumerate(items[at or 0:], at or 0):
                old, raw = base.get(f"{mark}{n}"), str(it.get("text") or "").strip()
                bare = transcripts.guest_unmark(raw)
                text = clean(bare.strip())
                if old and old[3] == [len(text), text[-64:]]:
                    continue
                if old:                                          # короче и то же начало — прочитано раньше, чем у нас
                    changed += con.execute("UPDATE message SET text = ?1 WHERE id = ?2 AND substr(text, 1, ?3) != ?1",
                                           (text, old[0], len(text))).rowcount
                    continue
                role = _role(it)
                if role == "user" and (text.startswith(handoff.MARK) or transcripts.is_note(text)):   # слова пульта
                    role = "mark"
                # чем отвечали раньше, журнал не говорит: нынешняя модель — только у последнего и новых ответов
                who = model if role == "assistant" and (not first or n == len(items) - 1) else ""
                w.put(Row(f"{mark}{n}", role, text, str(it.get("ts") or ""), str(it.get("model") or who),
                          {"guest": 1} if bare != raw else {}))
            if changed or w.count > count or at is not None:
                con.execute("UPDATE session SET count = ?, epoch = ?, seen = ?, lost = 0 WHERE id = ?",
                            (w.count, epoch, time.time(), ses))
                self._touch(con, ses)
            return changed + w.count - count

    # --- смены
    def add_note(self, ses: int, key: str, text: str, meta: dict):
        """Пояснение пульта в ленте сессии (первой записью новой сессии). Повтор с тем же ключом ничего не меняет."""
        with self.tx() as con:
            count = con.execute("SELECT count FROM session WHERE id = ?", (ses,)).fetchone()[0]
            w = _Writer(con, ses, count, [])
            w._add(Row(key, "note", text, time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()), meta=meta))
            con.execute("UPDATE session SET count = ?, seen = ? WHERE id = ?", (w.count, time.time(), ses))

    def switched(self, conv: str, old: str, new: str, why: str, profile: str, model: str, who: str, report: dict):
        with self.tx() as con:
            con.execute("""INSERT INTO switch (conv, at, old, new, why, profile, model, who, report)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (conv, time.time(), old, new, why, profile, model, str(who), _dump(report)))

    def switches(self, conv: str) -> list[dict]:
        cols = ("at", "old", "new", "why", "profile", "model", "who", "report")
        q = self.db().execute(f"SELECT {', '.join(cols)} FROM switch WHERE conv = ? ORDER BY id", (conv,))
        return [{**dict(zip(cols, r, strict=True)), "report": _load(r[-1]) or {}} for r in q]

    # --- чтение
    def rows(self, sessions: list[int], roles=ROLES, seen: set[int] | None = None) -> list[Row]:
        """Записи сессий по порядку, без повторов: копия журнала несёт те же записи, что и оригинал. ``seen`` — id уже
        показанных записей; пополняется."""
        out, con = [], self.db()
        seen = set() if seen is None else seen
        for s in sessions:
            for i, key, role, state, text, ts, model, meta in con.execute(
                    """SELECT m.id, m.key, m.role, m.state, m.text, m.ts, m.model, m.meta FROM entry e
                       JOIN message m ON m.id = e.msg WHERE e.session = ? ORDER BY e.pos""", (s,)):
                if i in seen:
                    continue
                seen.add(i)
                if role in roles and state != "void":
                    out.append(Row(key, role, text, ts, model, _load(meta) or {}, state, i))
        return out

    def find(self, sessions: list[int], words: str, limit: int = 20, around: int = 400) -> list[Row]:
        """Поиск по всей истории чата: записи, где есть все слова (без учёта регистра), новые сначала. Текст — кусок
        вокруг первого слова; «№123» — запись целиком."""
        rows, want = self.rows(sessions, ("user", "assistant", "tool", "summary")), words.casefold().split()
        if words.strip().lstrip("№").isdigit():
            return [r for r in rows if r.id == int(words.strip().lstrip("№"))]
        out = []
        for r in reversed(rows):
            text = r.text + (f"\n{r.meta.get('name')}: {r.meta.get('arg')}" if r.role == "tool" else "")
            low = text.casefold()
            if want and all(x in low for x in want):
                at = low.index(want[0])
                a, z = max(0, at - around), at + around
                r.text = ("…" if a else "") + text[a:z] + ("…" if z < len(text) else "")
                out.append(r)
                if len(out) >= limit:
                    break
        return out

    FEED = ("user", "assistant", "note", "summary", "mark")

    def feed(self, sessions: list[int]) -> list[dict]:
        """Лента чата: реплики человека и ответы, собранные по тем же правилам, что у живого журнала
        (``transcripts._Feed``): текст хода до следующего запроса — один ответ. Прежние сессии не меняются — их часть
        в памяти, заново собирается только последняя."""
        if not sessions:
            return []
        con = self.db()
        stamp = tuple((s, *con.execute("SELECT count, epoch, offset, seen FROM session WHERE id = ?", (s,)).fetchone())
                      for s in sessions)
        old = self._cached(stamp[:-1], lambda: self._fold(sessions[:-1], [], set())) if sessions[1:] else ([], set())
        return self._cached(stamp, lambda: self._fold(sessions[-1:], old[0], set(old[1])))[0]

    def _fold(self, sessions: list[int], items: list[dict], seen: set[int]) -> tuple[list[dict], set[int]]:
        """Лента ``items`` и ещё эти сессии; ``seen`` — какие записи в ней уже есть."""
        return items + fold(self.rows(sessions, self.FEED, seen)), seen

    def _cached(self, key: tuple, make):
        with self._lock:
            if key in self._feeds:
                self._feeds.move_to_end(key)
                return self._feeds[key]
        got = make()
        with self._lock:
            for k in [k for k in self._feeds if [x[0] for x in k] == [x[0] for x in key]]:
                del self._feeds[k]                               # прежний вид той же ленты
            self._feeds[key] = got
            while len(self._feeds) > self.KEEP:
                self._feeds.popitem(last=False)
        return got

    def check(self) -> dict:
        """Целостность базы и счётчики — для проверки после восстановления из копии."""
        con = self.db()
        one = lambda q: con.execute(q).fetchone()[0]                                    # noqa: E731
        return {"integrity": one("PRAGMA integrity_check"), "conversations": one("SELECT count(*) FROM conversation"),
                "sessions": one("SELECT count(*) FROM session"), "messages": one("SELECT count(*) FROM message"),
                "orphans": one("SELECT count(*) FROM message WHERE id NOT IN (SELECT msg FROM entry)"),
                "broken": one("SELECT count(*) FROM entry WHERE msg NOT IN (SELECT id FROM message)"),
                "lost": one("SELECT count(*) FROM session WHERE lost > 0"),
                "mismatch": one("""SELECT count(*) FROM session s WHERE s.count !=
                                   (SELECT count(*) FROM entry e WHERE e.session = s.id)""")}

    def forget(self, conv: str) -> int:
        """Стереть чат из базы — только вслед за окончательным удалением самого чата (корзина пуста). Записи, которые
        есть ещё в одном чате (ветка), остаются у него."""
        with self.tx() as con:
            con.execute("INSERT OR IGNORE INTO gone (sid, at) SELECT sid, ? FROM session WHERE conv = ?",
                        (time.time(), conv))
            con.execute("DELETE FROM entry WHERE session IN (SELECT id FROM session WHERE conv = ?)", (conv,))
            n = con.execute("DELETE FROM message WHERE id NOT IN (SELECT msg FROM entry)").rowcount
            con.execute("DELETE FROM session WHERE conv = ?", (conv,))
            con.execute("DELETE FROM conversation WHERE id = ?", (conv,))
        return n


class _Writer:
    """Запись строк одной сессии внутри открытой транзакции: место в сессии и очередь сообщений."""

    def __init__(self, con: sqlite3.Connection, ses: int, count: int, queue: dict | None = None):
        self.con, self.ses, self.count, was = con, ses, count, queue if isinstance(queue, dict) else {}
        self.queue: list[list[str]] = list(was.get("q") or [])           # ждут: [[отпечаток, ключ|""], …]
        self.taken: list[list[str]] = list(was.get("t") or [])           # взяты, записи ещё нет: [[ключ, время], …]

    def put(self, r: Row):
        if r.role == "result":
            return self._result(r)
        had = bool(self.taken) and r.role not in ("enqueue", "dequeue", "remove")
        came = self._settle(r) if had else False
        if r.role == "meta":                                     # запрос по расписанию: ответ на него — отдельно
            return self._add(Row(r.key, "mark", ts=r.ts)) if had else None
        if r.role == "enqueue":
            self.queue.append([r.meta.get("h", ""), r.key if r.text else ""])
            if r.text:
                r.role = "user"
                self._add(r)
            return None
        if r.role == "dequeue" and self.queue:                   # взято следующим ходом: дальше — обычная запись
            if key := self.queue.pop(0)[1]:
                self._state(key, "taken")
                self.taken.append([key, r.ts])
            else:                                                # служебная вставка: ответ на неё — отдельная реплика
                self._add(Row(f"q:{r.ts}:cut", "mark", ts=r.ts))
        if r.role == "dequeue":
            return None
        if r.role == "remove":                                   # отдано по ходу работы
            k = next((n for n, (h, _) in enumerate(self.queue) if h == r.key), None)
            if k is not None and (key := self.queue.pop(k)[1]):
                self._state(key, "read")
            return None
        if r.role == "queued":
            return self._queued(r)
        if r.role == "user" and not came:                        # то же сообщение уже ждало в очереди — не дважды
            for (i,) in self._open(r.text, "wait")[:1]:          # одно к одному: «Да» могли прислать дважды
                self.con.execute("UPDATE message SET state = 'void' WHERE id = ?", (i,))
        elif r.role == "note":                                   # хук остановил сообщение: в ленте — его пояснение
            self.con.execute("""UPDATE message SET state = 'void' WHERE id = (SELECT m.id FROM entry e
                                JOIN message m ON m.id = e.msg WHERE e.session = ? AND m.state = 'wait'
                                ORDER BY e.pos DESC LIMIT 1)""", (self.ses,))
        return self._add(r)

    def _settle(self, r: Row) -> bool:
        """Взятое из очереди появилось обычной записью — копия из очереди не нужна. Обычно это 13 мс, не больше секунды
        (10 726 случаев, 17.12). Дольше — агента убили между двумя строками: сообщение человека остаётся в ленте.
        True — пришло именно оно."""
        came = False
        for key, ts in self.taken:
            text = self.con.execute("SELECT text FROM message WHERE key = ?", (key,)).fetchone()[0]
            same = r.role == "user" and text in r.text
            if same or abs(_sec(r.ts) - _sec(ts)) <= 10:
                self._state(key, "void", "taken")
                came |= same
        self.taken = []
        return came

    def _find(self, key: str):
        # «alt != ''» — иначе SQLite не берёт частичный индекс и просматривает всю таблицу
        return self.con.execute("""SELECT id FROM message WHERE key = ?1 UNION ALL
                                   SELECT id FROM message WHERE alt = ?1 AND alt != ''""", (key,)).fetchone()

    def _add(self, r: Row, alt: str = ""):
        row = self._find(r.key)
        mid = row[0] if row else self.con.execute(
            "INSERT INTO message (key, alt, role, state, text, ts, model, meta) VALUES (?,?,?,?,?,?,?,?)",
            (r.key, alt, r.role, r.state, r.text, r.ts, r.model, _dump(r.meta))).lastrowid
        cur = self.con.execute("""INSERT INTO entry (session, pos, msg) VALUES (?,?,?)
                                  ON CONFLICT (msg, session) DO NOTHING""", (self.ses, self.count, mid))
        self.count += cur.rowcount

    def _open(self, text: str, *states: str) -> list[tuple[int]]:
        """Сообщения очереди этой сессии с таким текстом, по порядку."""
        rows = self.con.execute("""SELECT m.id, m.state, e.pos FROM message m JOIN entry e ON e.msg = m.id
                                   WHERE m.alt = '' AND m.state != '' AND m.text = ? AND e.session = ?""",
                                (text, self.ses)).fetchall()
        return [(i,) for i, st, _ in sorted(rows, key=lambda r: r[2]) if st in states]

    def _state(self, key: str, state: str, was: str = "wait"):
        self.con.execute("UPDATE message SET state = ? WHERE key = ? AND state = ?", (state, key, was))

    def _queued(self, r: Row):
        """Сообщение из очереди, отданное агенту: оно уже есть — отмечаем прочитанным и запоминаем его ``uuid``: в
        копии журнала очереди нет, есть только эта запись. Копию прочитали раньше оригинала — запись с этим ``uuid``
        уже своя, и место в очереди ей не нужно."""
        rows, have = self._open(r.text, "wait", "read"), self._find(r.key)
        if rows and not have:
            self.con.execute("UPDATE message SET state = 'read', alt = ? WHERE id = ?", (r.key, rows[-1][0]))
            return None
        if rows and self.con.execute("SELECT 1 FROM message WHERE key = ?", (r.key,)).fetchone():
            self.con.execute("UPDATE message SET state = 'void' WHERE id = ?", rows[-1])
        r.role = "user"
        return self._add(r)

    def _result(self, r: Row):
        """Итог инструмента — в запись его вызова в этой же сессии, последнего с таким номером. Вызова нет (обрезанная
        копия) — итог без имени не храним."""
        row = self.con.execute("""SELECT m.id, m.meta FROM entry e JOIN message m ON m.id = e.msg WHERE e.session = ?
                                  AND m.role = 'tool' AND substr(m.key, instr(m.key, ':') + 1) = ?
                                  ORDER BY e.pos DESC LIMIT 1""", (self.ses, r.key)).fetchone()
        if row:
            meta = {**(_load(row[1]) or {}), "done": r.ts or 1, **{k: 1 for k in ("error", "cut") if r.meta.get(k)}}
            self.con.execute("UPDATE message SET text = ?, meta = ? WHERE id = ?", (r.text, _dump(meta), row[0]))


def fold(rows: list[Row]) -> list[dict]:
    """Записи → реплики ленты ``{role, text, ts, queued?, note?}``."""
    items, torn = [], False
    for r in rows:
        ts = r.ts[:16].replace("T", " ")
        if r.role == "user":
            items.append({"role": "user", "text": transcripts.shown(r.text), "ts": ts,
                          **({"queued": r.state} if r.state in ("wait", "read") else {})})
        elif r.role == "note":
            kind = r.meta.get("kind") or "blocked"       # о смене модели говорит Лагода, а не модель — своя роль
            items.append({"role": "note" if kind == "switch" else "assistant", "text": r.text, "ts": ts, "note": kind})
            torn = True
        elif r.role == "assistant":
            err = bool(r.meta.get("error"))            # ошибку модели не склеиваем с ответом: лента покажет её словами
            if items and items[-1]["role"] == "assistant" and not torn and not err:
                items[-1]["text"] += "\n\n" + r.text
            else:
                items.append({"role": "assistant", "text": r.text, "ts": ts, **({"error": 1} if err else {})})
            torn = err
        elif r.role in ("mark", "summary"):
            torn = True
    return items


def _sec(ts: str) -> float:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _print(tail: bytes) -> str:
    """Отпечаток последних байтов прочитанного: не переписан ли журнал. Сами байты не храним: в них бывают секреты."""
    return hashlib.sha256(tail).hexdigest()[:32]


def owner_mark(account) -> str:
    """Чей аккаунт вёл журнал — короткая отметка, а не сам id: сравнить можно, восстановить нельзя."""
    account = str(account or "")
    return hashlib.sha256(account.encode()).hexdigest()[:12] if account else ""


def _role(it: dict) -> str:
    return "user" if it.get("role") == "user" else "assistant"


def _dump(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":")) if x else ""


def _load(s: str):
    try:
        return json.loads(s) if s else None
    except ValueError:
        return None
