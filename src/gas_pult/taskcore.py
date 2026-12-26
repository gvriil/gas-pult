"""Ядро задач: одна запись «Поручение» (T129, шаг 1 — модель и пробный перенос НА КОПИИ; боевые данные не меняются).

Образец — модель задач Tududi (MIT; сам Tududi не ставим): одна запись — много видов, человек — отдельная запись,
у каждого изменения есть история, время разведено на «срок», «не показывать до» и «напомнить». Три списка пульта
(``tasks.json`` — «что ждёт владельца», ``tracks.json`` — «что отправлено и кому», «Мои поручения» — «что ушло в чат»)
становятся **видами** одной записи.

Что здесь есть:

- ``Поручение`` (``assignments``): что; кто поручил (``by``); исполнитель (``assignee``); статус ``new`` · ``doing`` ·
  ``waiting`` (ждём ``waiting_on``) · ``done`` · ``cancelled``; приоритет ``now`` / ``week`` / ``later``; время —
  ``due`` (срок), ``defer_until`` (не показывать до), ``remind_at`` (напомнить; «ждём до какого дня» — это он же);
  источник ``source`` (чат, сообщение, ссылка, ``ext`` — адрес записи в старом списке); ``space`` — пространство
  (пусто — владелец; иначе пространство человека по фокус-ссылке или участника); ``legacy`` — исходная запись целиком.
- ``Человек`` (``persons``): ``owner`` · ``member`` (есть вход в пульт) · ``contact`` (входа нет) · ``agent`` (чат или
  проект-исполнитель — у ``tracks`` это почти все адресаты). Контакт можно позже сделать участником — ``id`` и
  история поручений остаются (в Tududi так же).
- История (``assignment_events``): кто, что и когда изменил. Только дописывается (триггеры); удалить можно лишь то,
  что принесён переносом, — откатом одной партии (``rollback``).

Перенос: ``plan`` (чистая функция, ничего не пишет) → ``apply`` (в одной транзакции, с номером партии) → ``verify``
(каждая старая запись на месте ровно один раз, исходная запись в ``legacy`` совпадает до байта, никто не скрыт) →
``rollback`` (одна команда: убирает партию целиком). Идентификаторы выводятся из старых (``t-<id>``, ``r-<id>``), так
что повторный прогон ничего не дублирует. Шаг 1 гоняет всё это только на копии базы (``trial``); прямо на боевых файлах
модуль не работает — ``preview`` отказывается открыть боевую базу и ``tracks.json``.

Видимость (``visible`` / ``public``): владелец видит всё; человек по фокус-ссылке и участник — только записи своего
пространства и те, где он исполнитель или «ждём его»; остальное — закрыто (по умолчанию «нет»), поля владельца
(команды, ссылки на окна, исходная запись) человеку не отдаются.

``reply_state`` — состояние ответа на поручение, отправленное в чат (sent · work · ask · done · lost): перенесено из
``orders.py`` ветки «Мои поручения» (хранилище ``orders.json`` не переносим — ответ вычисляется по журналу чата).

Только стандартная библиотека. Запуск (на копии): ``python -m gas_pult.taskcore preview --db КОПИЯ.sqlite3
--tracks КОПИЯ.json [--out отчёт.md]``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

STATUSES = ("new", "doing", "waiting", "done", "cancelled")
STATUS_TITLES = {"new": "новая", "doing": "в работе", "waiting": "ждёт вас", "done": "готово", "cancelled": "отменена"}
PRIORITIES = ("now", "week", "later")
PRIORITY_TITLES = {"now": "сейчас", "week": "на неделе", "later": "потом"}
SRC_KINDS = ("manual", "chat", "agent", "track", "error_report", "meeting", "voice", "form")
PERSON_KINDS = ("owner", "member", "contact", "agent")
EVENT_KINDS = ("created", "status", "assignee", "waiting", "due", "priority", "comment", "source", "reply", "contact")
OWNER = "p-owner"

# Состояния ``track`` → (статус, ждём владельца?). «Ждём владельца» — мяч у него: ответ пришёл, нужно решение, провал.
TRACK_STATUS = {"передана": ("new", False), "принята": ("doing", False), "в_работе": ("doing", False),
                "готово": ("done", False), "закрыта": ("done", False), "ответ_получен": ("waiting", True),
                "нужно_решение": ("waiting", True), "провал": ("waiting", True)}
# D4: «ответ получен», «нужно решение», «ошибка» — разные причины ожидания; ``waiting_on`` — за кем следующий шаг.
WAIT_REASON = {"ответ_получен": "reply_received", "нужно_решение": "decision_needed", "провал": "failed"}
TASK_STATUS = {"todo": "new", "doing": "doing", "waiting": "waiting", "done": "done"}

# Куда уходит каждое поле старой задачи. ``col`` — первоклассное поле записи; ``card`` — карточка действия или решения
# (как была); ``report`` — отчёт об ошибке из чата; ``source`` — откуда; всё остальное — только в ``legacy``.
TASK_COL = {"id": "id", "title": "title", "next": "next", "status": "status", "kind": "kind", "by": "by",
            "created": "created", "updated": "updated", "done_at": "done_at", "due": "due", "urgent": "priority",
            "important": "priority", "remind_at": "remind_at", "tz": "tz", "reminded_at": "reminded_at",
            "scope": "scope", "proj": "project"}
TASK_SOURCE = {"chat": "chat", "sid": "sid", "chat_title": "chat_title", "link": "link", "src": "src"}
TASK_CARD = ("cmd", "phone", "to", "draft", "with", "when", "question", "options", "why", "if_yes", "if_no",
             "if_later", "wait", "recommend", "risk", "undo", "evidence", "answer", "answer_at", "clarify", "result")
TASK_REPORT = ("device", "browser", "text", "team_to", "shot")
TRACK_COL = {"id": "id", "what": "title", "to": "assignee", "created": "created", "updated": "updated",
             "state": "status", "log": "events"}
TRACK_EXT = ("watch", "pr", "window", "prstate", "seen")

# Пространство у отчётов и задач, у которых оно не записано, — владелец (по умолчанию закрыто).
DDL = [
    """CREATE TABLE IF NOT EXISTS persons (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
        uid TEXT NOT NULL DEFAULT '', space TEXT NOT NULL DEFAULT '', batch TEXT, data TEXT NOT NULL DEFAULT '{}')""",
    """CREATE TABLE IF NOT EXISTS assignments (id TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL,
        assignee TEXT, waiting_on TEXT, by_person TEXT, project TEXT NOT NULL DEFAULT '',
        segment TEXT NOT NULL DEFAULT '',
        space TEXT NOT NULL DEFAULT '', priority TEXT, due TEXT, remind_at TEXT, src_kind TEXT NOT NULL,
        ext TEXT NOT NULL UNIQUE, created REAL NOT NULL, updated REAL NOT NULL, done_at REAL, batch TEXT,
        data TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS assignments_status ON assignments (status, space)",
    "CREATE INDEX IF NOT EXISTS assignments_who ON assignments (assignee, waiting_on)",
    """CREATE TABLE IF NOT EXISTS assignment_events (n INTEGER PRIMARY KEY AUTOINCREMENT,
        assignment_id TEXT NOT NULL, at REAL NOT NULL, by_person TEXT, kind TEXT NOT NULL,
        old TEXT NOT NULL DEFAULT '', new TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', batch TEXT)""",
    "CREATE INDEX IF NOT EXISTS assignment_events_a ON assignment_events (assignment_id, at)",
    # дописывать — можно всегда; менять — никогда; удалять — только то, что принёс перенос (откат партии)
    """CREATE TRIGGER IF NOT EXISTS assignment_events_no_update BEFORE UPDATE ON assignment_events
        BEGIN SELECT RAISE(ABORT, 'assignment_events: append-only'); END""",
    """CREATE TRIGGER IF NOT EXISTS assignment_events_no_delete BEFORE DELETE ON assignment_events
        WHEN OLD.batch IS NULL BEGIN SELECT RAISE(ABORT, 'assignment_events: append-only'); END""",
]


def ensure(con: sqlite3.Connection):
    """Создать таблицы (повтор безопасен). В шаге 2 станет шагом схемы ``sqlstore.SCHEMA``."""
    from gas_pult import taskcontact  # каналы, обращения, события, заметки — шаг 1б
    for sql in DDL:
        con.execute(sql)
    taskcontact.ensure(con)


# ---------- время и приоритет ----------

def ts(s) -> float:
    """Время из ``track`` («ГГГГ-ММ-ДД ЧЧ:ММ», местное) или число; непонятно — 0."""
    if isinstance(s, (int, float)):
        return float(s)
    try:
        return time.mktime(time.strptime(str(s or "")[:16], "%Y-%m-%d %H:%M"))
    except (ValueError, OverflowError):
        return 0.0


def priority_of(urgent, important) -> str | None:
    """Одно значение из двух старых. «Срочно» — всегда ``now`` (в списке оно и так наверху); «важно, не срочно» —
    ``week``; «не срочно и не важно» — ``later``; не оценено — ``None`` («не разобрано»). Различие «срочно и важно» /
    «срочно, но не важно» теряется в самой записи — оба значения остаются в ``legacy`` (спорный пункт предпросмотра)."""
    if urgent is True:
        return "now"
    if important is True:
        return "week"
    if urgent is False or important is False:
        return "later"
    return None


def quadrant(rec: dict, today: str | None = None) -> int:
    """Матрица Эйзенхауэра из приоритета и срока: срочно — ``now`` или срок прошёл/сегодня; важно — ``now``/``week``.
    1 — срочно и важно … 4 — ни то ни другое; 0 — приоритет не задан и срока нет."""
    today = today or time.strftime("%Y-%m-%d")
    p, due = rec.get("priority"), str(rec.get("due") or "")
    if p is None and not due:
        return 0
    urgent = p == "now" or bool(due and due <= today)
    important = p in ("now", "week")
    return {(True, True): 1, (False, True): 2, (True, False): 3, (False, False): 4}[(urgent, important)]


def hidden_now(rec: dict, today: str | None = None) -> bool:
    """«Не показывать до»: прячет из «Сегодня» только пока срок не наступил — просроченное обязательство не прячется
    (в Tududi это дыра: отложили — и забыли про договорной срок)."""
    today = today or time.strftime("%Y-%m-%d")
    defer, due = str(rec.get("defer_until") or "")[:10], str(rec.get("due") or "")
    return bool(defer and defer > today and not (due and due <= today))


# ---------- люди ----------

def _pid(kind: str, name: str) -> str:
    return "p-" + hashlib.sha1(f"{kind}:{name}".encode()).hexdigest()[:8]


def recipient(name: str) -> str:
    """Кому в итоге ушло: «владелец → окно x» — окну (берём то, что после последней стрелки)."""
    return " ".join(str(name or "").split("→")[-1].split())


def guess_person(name: str, known: frozenset[str] | set[str] = frozenset()) -> tuple[str, str, bool]:
    """(вид, имя, нужно ли подтверждение владельца) по строке «кому» из ``track``.

    ``owner`` — «владелец»; ``agent`` — окно, штаб, субагенты, репозиторий, имя проекта латиницей; ``contact`` —
    только при доказательстве, что это человек: имя из ``known`` (участник пульта, подтверждено владельцем, ему уже
    писали в Telegram), почта или пометка мессенджера в скобках. Всё остальное — ``unknown``: контакт не заводим,
    запись уходит в «Разобрать»."""
    s = recipient(name)
    low = s.lower()
    if not s:
        return "unknown", "", True
    if "владел" in low:
        return "owner", "владелец", False
    if low.startswith("окно "):
        return "agent", s[5:].strip(), False
    if (re.search(r"штаб|субагент|ночной цикл", low) or re.fullmatch(r"[a-z0-9][a-z0-9_./-]*", low)
            or low == "antigravity"):
        return "agent", s, False
    if re.search(r"[,+;]|\s/\s", s):                        # несколько адресатов в одном поле — не выбираем за человека
        return "unknown", s, True
    if low in known:
        return "contact", s, False
    if re.search(r"\((telegram|whatsapp|max)\)|[\w.+-]+@[\w-]+\.\w+", low):
        return "contact", s, True
    return "unknown", s, True


class PersonBook:
    """Люди, встреченные при переносе: ``ref`` отдаёт один и тот же ``id`` на одно имя."""

    def __init__(self, members: list[dict] | None = None, known: set[str] | None = None):
        self.known = {" ".join(str(x).split()).lower() for x in known or () if str(x).strip()}
        self.items: dict[str, dict] = {OWNER: {"id": OWNER, "name": "владелец", "kind": "owner", "uid": "", "count": 0,
                                                "confirm": False}}
        for m in members or []:                                    # участники с входом (people.json): только id и имя
            uid = str(m.get("uid") or m.get("id") or m.get("username") or m.get("name") or "")
            if uid:
                self.items[_pid("member", uid)] = {"id": _pid("member", uid), "name": str(m.get("name") or uid)[:80],
                                                   "kind": "member", "uid": uid, "count": 0, "confirm": False,
                                                   "role": str(m.get("role") or "")}

    def ref(self, name: str, kind: str | None = None) -> str | None:
        if not str(name or "").strip():
            return None
        if kind:                                                   # вид известен из источника (кто поставил задачу)
            k, nm, confirm = kind, " ".join(str(name).split()), False
        else:
            k, nm, confirm = guess_person(name, self.known)
        if k == "unknown":
            return None
        if k == "owner":
            self.items[OWNER]["count"] += 1
            return OWNER
        pid = _pid(k, nm.lower())
        p = self.items.setdefault(pid, {"id": pid, "name": nm[:80], "kind": k, "uid": "", "count": 0,
                                        "confirm": confirm})
        p["count"] += 1
        return pid


# ---------- перенос: старая запись → поручение ----------

def _drop_none(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def from_task(t: dict, people: PersonBook) -> tuple[dict, list[dict]]:
    """Задача ``tasks.json`` → (поручение, история). Список владельца: исполнитель — он; «ждёт владельца» — ``waiting``
    с ``waiting_on`` = владелец. История: известны только создание и закрытие — остальное в старой записи не велось."""
    status = TASK_STATUS.get(t.get("status"), "new")
    by = None if t.get("team_to") else people.ref(t.get("by"), "owner" if t.get("by") == "owner" else "agent")
    if t.get("team_to"):                  # отчёт об ошибке: писал человек из чата, а не агент — автор не определён
        src = "error_report"
    elif t.get("chat") or t.get("sid"):
        src = "chat"
    else:
        src = "manual" if t.get("by") == "owner" else "agent"
    created = float(t.get("created") or 0)
    rec = {"id": "t-" + str(t["id"]), "title": str(t.get("title") or ""), "next": t.get("next") or "",
           "done_when": "", "status": status, "waiting_on": OWNER if status == "waiting" else None,
           "owner_action": "answer" if status == "waiting" else None,
           "by": by, "assignee": OWNER, "project": t.get("proj") or "", "scope": t.get("scope") or "",
           "space": "", "priority": priority_of(t.get("urgent"), t.get("important")),
           "urgent": t.get("urgent"), "important": t.get("important"),                   # D1: исходные значения
           "wait_reason": "owner_input" if status == "waiting" else None,
           "origin": origin_of(t.get("by"), "task", error=bool(t.get("team_to"))), "executor": "owner",
           "due": t.get("due") or None, "defer_until": None, "remind_at": t.get("remind_at") or None,
           "tz": t.get("tz") or "", "reminded_at": t.get("reminded_at"),
           "source": _drop_none({"kind": src, "ext": "task:" + str(t["id"]),
                                 **{v: t.get(k) for k, v in TASK_SOURCE.items()}}),
           "kind": t.get("kind") or "other", "card": _drop_none({k: t[k] for k in TASK_CARD if k in t}),
           "report": _drop_none({k: t[k] for k in TASK_REPORT if k in t}),
           "created": created, "updated": float(t.get("updated") or created),
           "done_at": float(t["done_at"]) if t.get("done_at") else None,
           "legacy": {"from": "task", "rec": t}}
    ev = [{"at": created, "by": by, "kind": "created", "old": "", "new": "",      # статус тогда неизвестен
           "note": rec["title"][:200]}]
    if rec["done_at"]:
        ev.append({"at": rec["done_at"], "by": by, "kind": "status", "old": "", "new": "done", "note": ""})
    return rec, ev


def project_of(name: str, window: str, projects: set[str]) -> str:
    """Проект исполнителя-агента по имени окна («gas-pult-1311» → ``gas-pult``), только если такой проект есть.
    Не нашли — пусто: не угадываем."""
    for cand in (name, window):
        low = str(cand or "").lower().removeprefix("окно ").strip()
        hit = [p for p in projects if low == p or low.startswith(p + "-")]
        if hit:
            return max(hit, key=len)
    return ""


def from_track(t: dict, people: PersonBook, projects: set[str] | None = None) -> tuple[dict, list[dict]]:
    """Поручение ``track`` → (поручение, история). Журнал ``log`` — событиями как есть. «Кто поручил» в ``track``
    не пишется — пусто (спорный пункт предпросмотра). ``watch``/``pr``/``window`` остаются в ``track`` — их читает
    ``track-watch``, пока команда ``track`` пишет свой файл."""
    state = str(t.get("state") or "передана")
    status, owner_ball = TRACK_STATUS.get(state, ("new", False))
    kind, name, _ = guess_person(t.get("to"), people.known)
    assignee = people.ref(t.get("to"))
    created, upd = ts(t.get("created")), ts(t.get("updated") or t.get("created"))
    rec = {"id": "r-" + str(t["id"]), "title": str(t.get("what") or ""), "next": "", "done_when": "",
           "status": status, "owner_action": "answer" if owner_ball else None,
           "waiting_on": OWNER if owner_ball else None, "by": None, "assignee": assignee,
           "wait_reason": WAIT_REASON.get(state), "urgent": None, "important": None,
           "review": "done_unconfirmed" if state == "готово" else None,                   # D2: приёмку никто не отмечал
           "origin": origin_of(t.get("by"), "track"), "executor": kind,
           "project": project_of(name, t.get("window"), projects or set()) if kind == "agent" else "", "scope": "",
           "space": "", "priority": None, "due": None, "defer_until": None, "remind_at": None, "tz": "",
           "reminded_at": None,
           "source": _drop_none({"kind": "track", "ext": "track:" + str(t["id"]), "window": t.get("window"),
                                 "link": t.get("pr")}),
           "kind": "other", "card": {}, "report": {},
           "track": _drop_none({k: t.get(k) for k in TRACK_EXT} | {"state": state}),
           "created": created, "updated": upd, "done_at": upd if status == "done" else None,
           "legacy": {"from": "track", "rec": t}}
    ev, prev = [], ""
    for x in t.get("log") or []:
        if isinstance(x, dict):
            st = str(x.get("state") or "")
            ev.append({"at": ts(x.get("at")), "by": people.ref(x.get("by"), "agent"),
                       "kind": "created" if not ev else "status", "old": prev, "new": st,
                       "note": str(x.get("note") or "")[:500]})
            prev = st
    return rec, ev


def origin_of(by, source: str, error: bool = False) -> str:
    """Откуда поручение: ``human`` — поставил человек (в источнике так записано явно), ``system`` — агент, штаб или
    отчёт об ошибке из чата, ``unknown`` — в источнике не сказано (D3: владельца не подставляем). Кто исполняет —
    отдельное поле ``executor`` (вид человека); происхождение его не определяет."""
    if error:
        return "system"
    s = " ".join(str(by or "").split()).lower()
    if not s:
        return "unknown"
    if s == "owner" or "владел" in s:
        return "human"
    return "system"


def new_assignment(title: str, *, by: str | None = None, assignee: str | None = OWNER, space: str = "",
                   now: float | None = None, source: dict | None = None, **fields) -> dict:
    """Новое поручение (заметка → поручение, голос, «Новый чат»): те же поля, что у перенесённых. ``fields`` —
    ``status``, ``priority``, ``due``, ``next``, ``done_when``, ``project`` …; неверное значение — ValueError."""
    if not " ".join(str(title or "").split()):
        raise ValueError("нужен заголовок поручения")
    now = time.time() if now is None else now
    rid = "a-" + secrets.token_hex(4)
    rec = {"id": rid, "title": " ".join(str(title).split())[:200], "next": "", "done_when": "", "status": "new",
           "owner_action": None, "waiting_on": None, "by": by, "assignee": assignee, "project": "", "scope": "",
           "space": space,
           "priority": None, "due": None, "defer_until": None, "remind_at": None, "tz": "", "reminded_at": None,
           "kind": "other", "card": {}, "report": {}, "created": now, "updated": now, "done_at": None}
    rec.update(fields)
    rec["source"] = {"kind": "manual", "ext": "new:" + rid, **(source or {})}
    if rec["status"] not in STATUSES or rec["priority"] not in (None, *PRIORITIES):
        raise ValueError("статус или приоритет неверен")
    if rec["source"]["kind"] not in SRC_KINDS:
        raise ValueError("источник: " + ", ".join(SRC_KINDS))
    return rec


def mapped_fields(src: dict, kind: str) -> dict[str, str]:
    """Куда ушло каждое поле старой записи: ``col`` · ``card`` · ``report`` · ``source`` · ``track`` · ``events`` ·
    ``legacy`` (только в исходной копии)."""
    out = {}
    for k in src:
        if kind == "task":
            out[k] = ("col" if k in TASK_COL else "source" if k in TASK_SOURCE else "card" if k in TASK_CARD
                      else "report" if k in TASK_REPORT else "legacy")
        else:
            out[k] = ("events" if k == "log" else "col" if k in TRACK_COL else "track" if k in TRACK_EXT
                      else "legacy")
    return out


# ---------- план и отчёт предпросмотра ----------

SEGMENTS = ("orders", "system", "sort")
SEGMENT_TITLES = {"orders": "Поручения (люди и свои дела)", "system": "Система (агенты, отчёты)",
                  "sort": "Разобрать"}


def known_people(tracks: list[dict], members: list[dict] | None = None, confirmed: list[str] | None = None) -> set[str]:
    """Имена, про которые есть доказательство «это человек»: участники пульта, подтверждённые владельцем и те,
    кому уже писали в Telegram (``watch`` = ``tg:…``)."""
    out = {str(m.get("name") or "") for m in members or []} | {str(x) for x in confirmed or []}
    out |= {recipient(t.get("to")) for t in tracks
            if isinstance(t, dict) and str(t.get("watch") or "").startswith("tg:")}
    return {" ".join(x.split()).lower() for x in out if x.strip()}


def segment_of(rec: dict, kinds: dict[str, str], need_project: bool = True) -> None:
    """Проставить сегмент и причины «Разобрать» (адресат неизвестен, проект неясен)."""
    missing = {"адресат": not rec.get("assignee"), "проект": need_project and not rec.get("project")}
    why = [w for w, bad in missing.items() if bad]
    if why:
        rec["sort_why"] = why
    rec["segment"] = view_of(rec, kinds)


def plan(tasks: list[dict], tracks: list[dict], members: list[dict] | None = None, *,
         confirmed: list[str] | None = None, projects: set[str] | None = None) -> dict:
    """Что получится при переносе — ничего не записывает. ``records`` — поручения, ``events`` — {id поручения: история},
    ``persons`` — люди, ``report`` — цифры и спорные места для владельца."""
    people = PersonBook(members, known_people(tracks, members, confirmed))
    recs, events, seen = [], {}, set()
    for rows, conv in ((tasks, from_task), (tracks, from_track)):
        for t in rows:
            if not isinstance(t, dict) or not t.get("id"):
                continue
            r, ev = conv(t, people) if conv is from_task else conv(t, people, projects)
            if r["id"] in seen:                              # одинаковый id в одном списке — не затираем молча
                raise ValueError(f"повторяющийся id {r['id']}")
            seen.add(r["id"])
            recs.append(r)
            events[r["id"]] = ev
    kinds = {p["id"]: p["kind"] for p in people.items.values()}
    other, loose, strict_list = [], [], []        # варианты для владельца (D14) — только цифры, в записи не идут
    for r in recs:
        alt2 = dict(r)
        segment_of(alt2, kinds, need_project=False)
        loose.append(alt2)
        strict = dict(r)                                     # прежний строгий вариант — только для отчёта
        segment_of(strict, kinds)
        strict_list.append(strict)
        old = r["legacy"]["rec"]
        src = project_of(old.get("by"), old.get("window"), (projects or set()) - {"shtap"})   # штаб — не проект
        alt = {**r, "project": r["project"] or src}
        segment_of(alt, kinds)
        other.append(alt)
        segment_of(r, kinds, need_project=False)             # D14: проект не определяет вид записи
    return {"records": recs, "events": events, "persons": list(people.items.values()),
            "report": _report(tasks, tracks, recs, events, people) | {"views": _views(strict_list, kinds),
                                                                  "views_by_window": _views(other, kinds),
                                                                  "views_any_project": _views(loose, kinds)}}


def _count(xs) -> dict:
    out: dict = {}
    for x in xs:
        out[str(x)] = out.get(str(x), 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def _report(tasks, tracks, recs, events, people) -> dict:
    ok_t = [t for t in tasks if isinstance(t, dict) and t.get("id")]
    ok_r = [t for t in tracks if isinstance(t, dict) and t.get("id")]
    open_t = [t for t in ok_t if t.get("status") != "done"]
    open_r = [t for t in ok_r if t.get("state") != "закрыта"]
    fields = {}
    for kind, rows in (("task", ok_t), ("track", ok_r)):
        cnt: dict = {}
        for t in rows:
            for k, where in mapped_fields(t, kind).items():
                c = cnt.setdefault(k, {"count": 0, "to": where})
                c["count"] += 1
        fields[kind] = dict(sorted(cnt.items(), key=lambda kv: (-kv[1]["count"], kv[0])))
    legacy_only = {kind: {k: v["count"] for k, v in f.items() if v["to"] == "legacy"} for kind, f in fields.items()}
    pr_re = re.compile(r"github\.com/[\w.-]+/[\w.-]+/pull/\d+")
    pr_t = {m.group(0) for t in ok_t if (m := pr_re.search(str(t.get("link") or "")))}
    pr_r = {"github.com/" + str(t["pr"]).replace("#", "/pull/") for t in ok_r if t.get("pr")}
    quad = _count((t.get("urgent"), t.get("important")) for t in open_t if t.get("urgent") is not None
                  or t.get("important") is not None)
    disputed = [
        {"id": "D1", "what": "Приоритет: «срочно» всегда становится «сейчас», в том числе «срочно, но не важно»",
         "count": sum(1 for t in open_t if t.get("urgent") is True and t.get("important") is False),
         "keeps": "оба старых значения — в legacy"},
        {"id": "D2", "what": "Поручения «готово» (исполнитель закончил) → «выполнено»; в панели «Поручения» они сейчас "
                             "считаются открытыми, пока их не закроют", "count":
         sum(1 for t in ok_r if t.get("state") == "готово"), "keeps": "состояние «готово» — в track.state и в истории"},
        {"id": "D3", "what": "«Кто поручил» в tracks не записан — пусто, а не «владелец»", "count": len(ok_r),
         "keeps": "поле заполнится у новых поручений"},
        {"id": "D4", "what": "«ответ получен» / «нужно решение» / «провал» → «ждём» владельца (мяч у него)",
         "count": sum(1 for t in ok_r if t.get("state") in ("ответ_получен", "нужно_решение", "провал")),
         "keeps": "состояние — в track.state"},
        {"id": "D5", "what": "Отчёты об ошибке из чата (кто прислал — в team_to) остаются в пространстве владельца: "
                             "пространство отправителя в записи не хранилось", "count":
         sum(1 for t in ok_t if t.get("team_to")), "keeps": "отчёт и адрес ответа — в report"},
        {"id": "D6", "what": "Адресат без доказательства, что это человек, окно или проект, — контакт не заводится, "
                             "запись в «Разобрать»", "count":
         sum(1 for r in recs if "адресат" in r.get("sort_why", [])), "keeps": "имя — в исходной записи"},
    ]
    return {
        "source": {"tasks": len(ok_t), "tasks_open": len(open_t), "tracks": len(ok_r), "tracks_open": len(open_r),
                   "log_entries": sum(len([x for x in t.get("log") or [] if isinstance(x, dict)]) for t in ok_r)},
        "target": {"assignments": len(recs), "persons": len(people.items),
                   "events": sum(len(v) for v in events.values())},
        "by_status": _count(r["status"] for r in recs), "by_source": _count(r["source"]["kind"] for r in recs),
        "by_priority": _count(r["priority"] or "не задан" for r in recs if r["status"] != "done"),
        "open_by_origin": {"tasks": len(open_t), "tracks": len(open_r)},
        "open": {"with_due": sum(1 for t in open_t if t.get("due")),
                 "rated": sum(1 for t in open_t if t.get("urgent") is not None or t.get("important") is not None),
                 "with_project": sum(1 for t in open_t if t.get("proj")),
                 "with_chat": sum(1 for t in open_t if t.get("chat") or t.get("sid")),
                 "with_link": sum(1 for t in open_t if t.get("link")),
                 "waiting_owner": sum(1 for t in open_t if t.get("status") == "waiting"),
                 "quadrants": quad},
        "fields": fields, "legacy_only": legacy_only, "disputed": disputed, "shared_prs": sorted(pr_t & pr_r),
        "persons": [{k: p[k] for k in ("id", "kind", "count", "confirm")} for p in people.items.values()],
        "segments": _segments(recs, {p["id"]: p["kind"] for p in people.items.values()}),
        "views": _views(recs, {p["id"]: p["kind"] for p in people.items.values()}),
    }


def _segments(recs: list[dict], kinds: dict[str, str]) -> dict:
    """Кому адресовано и известен ли проект — чтобы было видно, из-за чего запись в «Разобрать»."""
    who = {k: {"all": 0, "open": 0, "with_project": 0} for k in (*PERSON_KINDS, "unknown")}
    for r in recs:
        d = who[kinds.get(r.get("assignee"), "unknown")]
        d["all"] += 1
        d["open"] += r["status"] not in ("done", "cancelled")
        d["with_project"] += bool(r.get("project"))
    why = _count(" и ".join(r["sort_why"]) for r in recs if r.get("sort_why"))
    return {"by_addressee": who, "sort_why": why}


def _views(recs: list[dict], kinds: dict[str, str]) -> dict:
    """Сколько записей в каждом сегменте (всего, открытых, ждут владельца): сумма равна числу записей."""
    out = {v: {"all": 0, "open": 0, "owner_ball": 0} for v in SEGMENTS}
    for r in recs:
        d = out[view_of(r, kinds)]
        d["all"] += 1
        if r["status"] not in ("done", "cancelled"):
            d["open"] += 1
            d["owner_ball"] += r.get("waiting_on") == OWNER
    return out


# ---------- запись, проверка, откат (только на копии в шаге 1) ----------

def _j(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


COLS = ("id", "title", "status", "assignee", "waiting_on", "by", "project", "space", "priority", "due", "remind_at")


def apply(con: sqlite3.Connection, pl: dict, batch: str) -> dict:
    """Записать план одной транзакцией под номером партии. Уже перенесённое (по ``ext``) не трогается и не дублируется.
    Вернёт {assignments, persons, events, skipped}."""
    ensure(con)
    n = {"assignments": 0, "persons": 0, "events": 0, "skipped": 0}
    try:
        con.execute("BEGIN IMMEDIATE")
        for p in pl["persons"]:
            cur = con.execute("INSERT OR IGNORE INTO persons (id, name, kind, uid, space, batch, data) "
                              "VALUES (?, ?, ?, ?, '', ?, ?)",
                              (p["id"], p["name"], p["kind"], p.get("uid") or "", batch,
                               _j({k: p[k] for k in ("count", "confirm", "role") if k in p})))
            n["persons"] += cur.rowcount
        for r in pl["records"]:
            cur = con.execute(
                "INSERT OR IGNORE INTO assignments (id, title, status, assignee, waiting_on, by_person, project, space,"
                " priority, due, remind_at, src_kind, ext, created, updated, done_at, batch, data, segment)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (r["id"], r["title"], r["status"], r["assignee"], r["waiting_on"], r["by"], r["project"], r["space"],
                 r["priority"], r["due"], r["remind_at"], r["source"]["kind"], r["source"]["ext"], r["created"],
                 r["updated"], r["done_at"], batch, _j(r), r.get("segment", "")))
            if not cur.rowcount:
                n["skipped"] += 1
                continue
            n["assignments"] += 1
            for e in pl["events"].get(r["id"], []):
                con.execute("INSERT INTO assignment_events (assignment_id, at, by_person, kind, old, new, note, batch)"
                            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (r["id"], e["at"], e["by"], e["kind"], e["old"], e["new"], e["note"], batch))
                n["events"] += 1
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    return n


def verify(con: sqlite3.Connection, tasks: list[dict], tracks: list[dict], batch: str | None = None) -> list[str]:
    """Пустой список — всё на месте. Проверки: каждая старая запись есть ровно один раз; исходная запись в ``legacy``
    совпадает с ней (поле не потеряно); статус и пространство допустимы; владелец видит ровно столько, сколько в базе
    (ничего не скрыто); у каждого поручения есть история."""
    bad: list[str] = []
    rows = {r[0]: json.loads(r[1]) for r in con.execute(
        "SELECT ext, data FROM assignments" + (" WHERE batch = ?" if batch else ""), (batch,) if batch else ())}
    for kind, src in (("task", tasks), ("track", tracks)):
        for t in src:
            if not isinstance(t, dict) or not t.get("id"):
                continue
            ext = f"{kind}:{t['id']}"
            rec = rows.get(ext)
            if rec is None:
                bad.append(f"потеряна запись {ext}")
            elif rec["legacy"]["rec"] != t:
                bad.append(f"исходная запись {ext} в legacy не совпадает")
    total = con.execute("SELECT count(*) FROM assignments" + (" WHERE batch = ?" if batch else ""),
                        (batch,) if batch else ()).fetchone()[0]
    if total != len(rows):
        bad.append(f"повтор ext: строк {total}, разных {len(rows)}")
    marks = ",".join("?" * len(STATUSES))
    if bad_st := con.execute(f"SELECT count(*) FROM assignments WHERE status NOT IN ({marks})", STATUSES).fetchone()[0]:
        bad.append(f"недопустимый статус у {bad_st} записей")
    owner_sees = sum(1 for r in rows.values() if visible(r, {"role": "owner"}))
    if owner_sees != len(rows):
        bad.append(f"владельцу видно {owner_sees} из {len(rows)}")
    stranger = {"role": "focus", "space": "новое", "person": "p-new"}
    if seen := sum(1 for r in rows.values() if visible(r, stranger)):
        bad.append(f"новое пространство клиента видит {seen} записей вместо 0")
    no_hist = con.execute("SELECT count(*) FROM assignments a WHERE NOT EXISTS (SELECT 1 FROM assignment_events e "
                          "WHERE e.assignment_id = a.id)" + (" AND a.batch = ?" if batch else ""),
                          (batch,) if batch else ()).fetchone()[0]
    if no_hist:
        bad.append(f"у {no_hist} поручений нет истории")
    return bad


def rollback(con: sqlite3.Connection, batch: str) -> dict:
    """Одна команда отката: убрать всё, что принесла партия. Старые списки не трогались — возвращать нечего."""
    try:
        con.execute("BEGIN IMMEDIATE")
        out = {}
        from gas_pult import taskcontact
        for t in (*taskcontact.TABLES, "assignment_events", "assignments", "persons"):
            out[t] = con.execute(f"DELETE FROM {t} WHERE batch = ?", (batch,)).rowcount
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    return out


def fingerprint(con: sqlite3.Connection) -> str:
    """Отпечаток старых данных (всё, кроме новых таблиц): до и после пробного прогона должен совпасть."""
    h = hashlib.sha256()
    for t in ("kv", "collections", "meta", "audit", "outbox_messages"):
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone():
            for row in con.execute(f"SELECT * FROM {t} ORDER BY 1, 2"):
                h.update(_j(list(row)).encode())
    return h.hexdigest()


# ---------- видимость ----------

OWNER_VIEW = {"role": "owner"}


def visible(rec: dict, viewer: dict) -> bool:
    """Видит ли ``viewer`` ({role, space, person}) запись. Владелец — всё. Участник и человек по фокус-ссылке — записи
    своего пространства и те, где он исполнитель или его ждут. Остальные роли и неизвестное — нет."""
    role = viewer.get("role")
    if role == "owner":
        return True
    if role not in ("member", "focus", "token"):
        return False
    space, person = str(viewer.get("space") or ""), str(viewer.get("person") or "")
    if space and rec.get("space") == space:
        return True
    return bool(person) and person in (rec.get("assignee"), rec.get("waiting_on"))


def public(rec: dict) -> dict:
    """Что отдаётся не владельцу: без команд, адресов, ссылок на окна и исходной записи."""
    keys = ("id", "title", "status", "assignee", "waiting_on", "project", "priority", "due", "remind_at", "created",
            "updated", "done_at")
    return {k: rec.get(k) for k in keys}


def view_of(rec: dict, kinds: dict[str, str]) -> str:
    """В каком виде запись: ``orders`` — «Поручения» (люди и свои дела), ``system`` — «Система» (отчёты об ошибках и
    задачи агентов) или ``sort`` — «Разобрать» (адресат неизвестен или проект неясен). ``kinds`` — {id человека:
    вид}. Вид ничего не скрывает: каждая запись попадает ровно в один из трёх; из «Системы» не удаляют — закрывают
    и возвращают."""
    if rec.get("sort_why"):
        return "sort"
    src = rec.get("source", {}).get("kind")
    assignee, by = kinds.get(rec.get("assignee")), kinds.get(rec.get("by"))
    origin = rec.get("origin")
    if origin == "human":                                # поручил человек: исполняет агент — всё равно «Поручения»
        return "orders"
    if src == "error_report" or origin == "system" or "agent" in (assignee, by):
        return "system"
    if src == "track" and assignee == "owner":          # штаб или агент прислал владельцу — задача агента, не человека
        return "system"
    return "orders"


def view_for(recs: list[dict], viewer: dict) -> list[dict]:
    return [r if viewer.get("role") == "owner" else public(r) for r in recs if visible(r, viewer)]


# ---------- ответ на поручение, отправленное в чат (из orders.py ветки «Мои поручения») ----------

LOST_AFTER = 600        # с: столько ждём, пока поручение появится в журнале чата


def _norm(s: str) -> str:
    return " ".join(str(s or "").lower().split())


def _stamp(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def reply_state(order: dict, items: list[dict], status: str, now: float | None = None) -> dict:
    """{state, answer} поручения, ушедшего в чат: ``order`` — {text, at}; ``items`` — переписка чата; ``status`` — окна
    (busy, dialog, idle, sleep, «» — нет). Ответ ищем после этого поручения и до следующего сообщения человека; не нашли
    в журнале — «lost» («не вижу»), а не «готово». sent · work · ask (ждёт выбора или вопрос в ответе) · done · lost."""
    now = time.time() if now is None else now
    key = _norm(order.get("text"))[:120]
    at = next((i for i in range(len(items) - 1, -1, -1) if items[i].get("role") == "user"
               and key and key in _norm(items[i].get("text"))
               and (not (t := _stamp(items[i].get("ts"))) or t >= order["at"] - 120)), None)
    if at is None:
        return {"state": "sent" if now - order["at"] < LOST_AFTER or status == "busy" else "lost", "answer": ""}
    nxt = next((i for i in range(at + 1, len(items)) if items[i].get("role") == "user"), None)
    said = [str(x.get("text") or "").strip() for x in items[at + 1:nxt] if x.get("role") == "assistant"]
    answer = next((x for x in reversed(said) if x), "")
    if nxt is None and status == "dialog":
        return {"state": "ask", "answer": answer}
    if nxt is None and (status == "busy" or not answer):
        return {"state": "work", "answer": ""}
    asks = nxt is None and answer.rstrip(" *_`)»\"").endswith("?")
    return {"state": "ask" if asks else "done", "answer": answer}


# ---------- пробный прогон на копии ----------

def is_live(path: str | os.PathLike) -> bool:
    """Боевой ли это файл: база пульта в каталоге данных или ``tracks.json`` команды ``track``."""
    from gas_pult import config, tracks
    p = Path(path)
    for live in (config.data_dir() / "pult.sqlite3", config.data_dir() / "tasks.json", tracks.path()):
        try:
            if p.exists() and live.exists() and os.path.samefile(p, live):
                return True
        except OSError:
            pass
    return False


def load_tasks(con: sqlite3.Connection) -> list[dict]:
    """Задачи из базы-копии (режим sqlite): коллекция ``tasks.json`` в ``kv``."""
    return [json.loads(r[0]) for r in con.execute("SELECT json FROM kv WHERE collection = 'tasks.json' ORDER BY key")]


def load_members(con: sqlite3.Connection) -> list[dict]:
    """Участники с входом (``people.json``): ключ записи — их ``uid``."""
    rows = [(k, json.loads(j)) for k, j in con.execute(
        "SELECT key, json FROM kv WHERE collection = 'people.json' ORDER BY key")]
    return [{**r, "uid": str(k)} for k, r in rows if isinstance(r, dict)]


def trial(db_copy: str, tracks_copy: str, *, confirmed: list[str] | None = None, projects: set[str] | None = None,
          names_out: str | None = None) -> dict:
    """Пробный прогон: копия копии → план → запись → проверка → откат → проверка, что старые данные не изменились.
    Файлы ``db_copy`` и ``tracks_copy`` открываются только на чтение; боевые файлы — отказ."""
    for p in (db_copy, tracks_copy):
        if is_live(p):
            raise PermissionError(f"{p}: это боевой файл — шаг 1 работает только с копиями")
    src = sqlite3.connect(Path(db_copy).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        tasks, members = load_tasks(src), load_members(src)
        tracks = json.loads(Path(tracks_copy).read_text(encoding="utf-8")).get("tasks") or []
        pl = plan(tasks, tracks, members, confirmed=confirmed, projects=projects)
        if names_out:
            write_private(names_out, "".join(f"{p['kind']}\t{p['count']}\t{p['name']}\n" for p in pl["persons"]))
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d) / "trial.sqlite3"
            dst = sqlite3.connect(tmp, isolation_level=None)
            src.backup(dst)
            before, batch = fingerprint(dst), "trial-" + time.strftime("%Y%m%d%H%M%S")
            applied = apply(dst, pl, batch)
            from gas_pult import taskcontact
            new_tables = {t: dst.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in taskcontact.TABLES}
            problems = verify(dst, tasks, tracks, batch)
            again = apply(dst, pl, batch)                        # повтор не должен ничего добавить
            rolled = rollback(dst, batch)
            left = sum(dst.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                       for t in (*taskcontact.TABLES, "assignments", "assignment_events", "persons"))
            restored = fingerprint(dst) == before and left == 0
            dst.close()
    finally:
        src.close()
    return {**pl["report"], "trial": {"applied": applied, "new_tables": new_tables, "problems": problems,
                                      "rerun_added": again["assignments"],
                                      "rerun_skipped": again["skipped"], "rolled_back": rolled,
                                      "restored": restored}}


def write_private(path: str, text: str) -> None:
    """Файл только для владельца: права 0600 с момента создания."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o600)


def markdown(rep: dict) -> str:
    """Таблица предпросмотра для владельца: только числа и правила, без заголовков задач."""
    s, t, tr = rep["source"], rep["target"], rep["trial"]
    out = ["## Предпросмотр переноса (на копии; боевые данные не менялись)", "",
           "| | Было | Станет |", "|---|---|---|",
           f"| Задачи владельца (`tasks`) | {s['tasks']} (открыто {s['tasks_open']}) | поручения `t-…` |",
           f"| Поручения штаба (`tracks`) | {s['tracks']} (открыто {s['tracks_open']}) | поручения `r-…` |",
           f"| Всего поручений | {s['tasks'] + s['tracks']} | {t['assignments']} |",
           f"| Люди | — | {t['persons']} |",
           f"| История | журнал tracks ({s['log_entries']}) + создание и закрытие задач | {t['events']} событий |",
           "",
           "**Статусы:** " + ", ".join(f"{STATUS_TITLES.get(k, k)} {v}" for k, v in rep["by_status"].items()),
           "", "**Приоритет открытых:** " + ", ".join(f"{PRIORITY_TITLES.get(k, k)} {v}"
                                                     for k, v in rep["by_priority"].items()), "",
           "### Спорное — нужно ваше «да» или поправка", "",
           "| № | Что | Записей | Что сохраняется |", "|---|---|---|---|"]
    out += [f"| {d['id']} | {d['what']} | {d['count']} | {d['keeps']} |" for d in rep["disputed"]]
    v = rep["views"]
    out += ["", "### Сегменты: ничего не удалено и не скрыто", "",
            "| Сегмент | Записей | Открыто | Ждут владельца |", "|---|---|---|---|"]
    out += [f"| {SEGMENT_TITLES[k]} | {v[k]['all']} | {v[k]['open']} | {v[k]['owner_ball']} |" for k in SEGMENTS]
    seg = rep["segments"]
    who = {"owner": "владелец", "member": "участник пульта", "contact": "человек", "agent": "окно или агент",
           "unknown": "неизвестно"}
    out += ["", "| Адресат | Записей | Открыто | Проект ясен |", "|---|---|---|---|"]
    out += [f"| {who[k]} | {d['all']} | {d['open']} | {d['with_project']} |"
            for k, d in seg["by_addressee"].items() if d["all"]]
    out += ["", "**Почему «Разобрать»:** " + (", ".join(f"{k} — {v}" for k, v in seg["sort_why"].items()) or "пусто"),
            "", "### D14. Откуда брать проект, если он не записан — решить вам", "",
            "Применён строгий вариант (не угадываем). Б — проектом считать проект окна, откуда ушла запись (окна штаба "
            "не считаются). В — проект не обязателен: в «Разобрать» только неизвестный адресат.", "",
            "| Сегмент | Строгий | Б: по окну | В: без проекта |", "|---|---|---|---|"]
    out += [f"| {SEGMENT_TITLES[k]} | {v[k]['all']} | {rep['views_by_window'][k]['all']} "
            f"| {rep['views_any_project'][k]['all']} |" for k in SEGMENTS]
    out += ["", "**Пространство клиента:** начинается пустым — новому пространству не видно ни одной записи."]
    out += ["", "### Поля, у которых нет своего места (живут только в `legacy`)", ""]
    for kind, name in (("task", "tasks"), ("track", "tracks")):
        lo = rep["legacy_only"][kind]
        out.append(f"- `{name}`: " + (", ".join(f"`{k}` ({v})" for k, v in lo.items()) or "нет"))
    out += ["", "### Пробный прогон на копии", "",
            f"- Записано: поручений {tr['applied']['assignments']}, людей {tr['applied']['persons']}, "
            f"событий {tr['applied']['events']}",
            "- Проверка «ничего не потеряно»: " + ("**пройдена**" if not tr["problems"] else "**НЕ пройдена**: "
                                                   + "; ".join(tr["problems"])),
            "- Таблицы шага 1б (обращения, события календаря, заметки) созданы пустыми: "
            + ", ".join(f"{k} {v}" for k, v in tr["new_tables"].items()),
            f"- Повторный прогон добавил: {tr['rerun_added']} (пропущено как уже перенесённые: {tr['rerun_skipped']})",
            f"- Откат одной командой убрал: {tr['rolled_back']}; старые данные совпали с исходными: "
            + ("да" if tr["restored"] else "**НЕТ**")]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m gas_pult.taskcore", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pv = sub.add_parser("preview", help="пробный прогон на копии, боевые файлы не открываются")
    pv.add_argument("--db", required=True, help="копия pult.sqlite3")
    pv.add_argument("--tracks", required=True, help="копия tracks.json")
    pv.add_argument("--projects", help="папка проектов: имена подпапок — известные проекты")
    pv.add_argument("--people", help="имена людей, подтверждённые владельцем: по одному в строке")
    pv.add_argument("--names", help="записать имена найденных людей в этот локальный файл (0600)")
    pv.add_argument("--out", help="записать таблицу предпросмотра в файл (по умолчанию — в stdout)")
    pv.add_argument("--json", action="store_true", help="вывести отчёт JSON")
    a = ap.parse_args(argv)
    try:
        rep = trial(a.db, a.tracks, names_out=a.names,
                    confirmed=Path(a.people).read_text(encoding="utf-8").splitlines() if a.people else None,
                    projects={p.name.lower() for p in Path(a.projects).iterdir() if p.is_dir()} if a.projects else None)
    except PermissionError as e:
        print(e, file=sys.stderr)
        return 2
    text = json.dumps(rep, ensure_ascii=False, indent=1) if a.json else markdown(rep)
    if a.out:
        write_private(a.out, text)
    else:
        print(text)
    return 0 if not rep["trial"]["problems"] and rep["trial"]["restored"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
