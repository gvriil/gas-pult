"""Задачи владельца (#203): чек-лист того, что решено и что нет, — с действием и привязкой к чату.

Решение владельца 14.11: «чтобы я понимал, какие задачи не решены и какие решены — выполнить команду, позвонить,
написать … сразу нажать, провалиться туда и продолжить работу … это для меня супер важно, чтобы не теряться».

Хранилище — ``<данные пульта>/tasks.json`` (0600), запись атомарная под файловым замком (``store.locked``): задачи
кладут панель, бот и агенты (``gas-pult task add``) из разных процессов. Чтение и запись — ``store.load`` /
``store.save``: в режиме хранения dual или sqlite задачи живут и в SQLite (docs/STORAGE.md). Задача:

- ``title``; ``status``: todo (не начато) · doing (в работе) · waiting (ждёт владельца) · done (выполнено);
- ``kind`` — тип действия и его поля: command (``cmd``) · call (``phone``) · write (``to``, ``draft``) · meeting
  (``with``, ``when``) · decision (``question``, ``options``) · check (``link``) · other;
- ``next`` — что сделать дальше (обязательно для невыполненных); ``chat`` — окно, ``sid`` — разговор (окно может
  смениться при перезапуске — ищем по разговору); ``link`` — источник (issue, PR, документ);
- ``chat_title`` — название чата на момент постановки (окно закрыли — в карточке всё равно видно, откуда задача);
- ``src`` — из какого сообщения «Входящих» задача: ``<канал>:<чат>:<id сообщения>`` (whatsapp:1@s.whatsapp.net:A1,
  mail:ящик:uid); по нему открывается переписка; имя собеседника отдельно не храним;
- ``by`` — кто поставил (owner / agent / имя окна); ``created``, ``done_at``;
- исполнитель, попытки, контрольная точка, критерии приёмки, артефакты и доказательство — ``taskruns.py``;
- ``rev`` — версия: правка со старой версией (``update(…, {"rev": N})``) не затирает чужую.

Порядок: по матрице Эйзенхауэра (решение владельца 14.11: «по срочности и важности»): поля ``urgent`` и ``important``
(да/нет) → квадрант 1 «Срочно и важно — сделать сейчас», 2 «Важно, не срочно — запланировать», 3 «Срочно, не важно —
быстро или делегировать», 4 «Не срочно и не важно — потом или убрать»; без оценки — «Не разобрано» (после первого).
Срок ``due`` (ГГГГ-ММ-ДД) прошёл — задача считается срочной. Напоминание на время — поля ``remind_at``, ``tz``,
``scope`` и ``reminded_at`` (``reminders.py``). Внутри квадранта: «ждёт владельца», в работе, не начато
(новые сверху); выполненные — в конце.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from gas_pult import reminders, sqlstore, taskruns
from gas_pult import store as jstore

STATUSES = ("todo", "doing", "waiting", "done")
KINDS = {"command": ("cmd",), "call": ("phone",), "write": ("to", "draft"), "meeting": ("with", "when"),
         "decision": ("question", "options"), "check": ("link",), "other": ()}
TITLES = {"command": "Выполнить команду", "call": "Позвонить", "write": "Написать", "meeting": "Встреча",
          "decision": "Решение", "check": "Проверить", "other": "Другое"}
# Статусы — одни слова везде (T578): новая · в работе · ждёт вас · готово
STATUS_TITLES = {"todo": "новая", "doing": "в работе", "waiting": "ждёт вас", "done": "готово"}
ORDER = {"waiting": 0, "doing": 1, "todo": 2, "done": 3}
QUADRANTS = {1: "Срочно и важно — сделать сейчас", 2: "Важно, не срочно — запланировать",
             3: "Срочно, не важно — быстро или делегировать", 4: "Не срочно и не важно — потом или убрать",
             0: "Не разобрано — оцените срочность и важность"}
Q_ORDER = {1: 0, 0: 1, 2: 2, 3: 3, 4: 4}          # «не разобрано» — сразу после срочного и важного
MAX = 500                       # больше — самые старые выполненные уходят
LIMITS = {"title": 200, "next": 300, "cmd": 2000, "phone": 40, "to": 120, "draft": 4000, "with": 200, "when": 80,
          "question": 500, "link": 500, "chat": 20, "sid": 36, "by": 60, "due": 10, "chat_title": 80,
          "src": 200,                   # «Сделать задачей» из «Входящих»: id строки «<канал>:<чат>:<id сообщения>»
          # отчёт об ошибке из чата (teammsg.py): проект, устройство, браузер, текст человека, куда ответить
          "proj": 60, "device": 80, "browser": 80, "text": 2000, "team_to": 300,
          "who": 80,                    # кто отвечает — одно имя (голосом, voicecard.py)
          "shot": 500,                  # снимок экрана к отчёту об ошибке — путь к файлу рядом с отчётом
          # карточка решения (решение владельца 0012, п. 5.2): зачем, что будет при Да / Нет / Позже, цена ожидания,
          # рекомендация агента, риск, можно ли отменить, доказательства (строки: «подпись — адрес»), ответ владельца
          "why": 500, "if_yes": 300, "if_no": 300, "if_later": 300, "wait": 300, "recommend": 400, "risk": 300,
          "undo": 200, "evidence": 2000, "answer": 300, "answer_at": 20,
          "clarify": 400,               # «нужно уточнение»: что пояснить — карточка без «Да» и «Нет», пока не ясно
          "accept": 1000, "proof": 1000,     # «готово, когда…» и чем подтверждён результат (taskruns.py)
          "remind_at": 16, "tz": 64, "scope": 10}     # напоминание на время (reminders.py)
RAW = ("cmd", "draft", "text", "evidence", "accept", "proof")  # строки без схлопывания пробелов и переводов строк


def clean(d: dict) -> dict:
    """Только известные поля, строки — обрезанные; варианты решения — до 8 строк."""
    out = {}
    for k, n in LIMITS.items():
        if k in d and d[k] is not None:
            out[k] = " ".join(str(d[k]).split())[:n] if k not in RAW else str(d[k])[:n].strip()
    for k in ("urgent", "important"):                    # да / нет / не оценено (None)
        if k in d:
            out[k] = yes(d[k])
    if "files" in d:
        out["files"] = [str(x).strip()[:500] for x in (d["files"] or []) if str(x).strip()][:taskruns.MAX_FILES]
    if "options" in d:
        out["options"] = [str(x).strip()[:200] for x in (d["options"] or []) if str(x).strip()][:8]
    return out


def check(t: dict) -> dict:
    if not t.get("title"):
        raise ValueError("нужен заголовок задачи")
    if t.get("kind", "other") not in KINDS:
        raise ValueError("тип: " + ", ".join(KINDS))
    if t.get("status", "todo") not in STATUSES:
        raise ValueError("статус: " + ", ".join(STATUSES))
    if t.get("status") != "done" and not t.get("next"):
        raise ValueError("для невыполненной задачи нужно «что сделать дальше»")
    need = {"command": "cmd", "call": "phone", "decision": "question", "check": "link"}.get(t.get("kind"))
    if need and not t.get(need):
        raise ValueError(f"для типа «{TITLES[t['kind']]}» нужно поле {need}")
    if t.get("due") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(t["due"])):
        raise ValueError("срок: ГГГГ-ММ-ДД")
    if t.get("kind") == "decision" and len(t.get("options") or []) < 2:
        raise ValueError("для решения нужны хотя бы два варианта")
    return reminders.check(t)


def _remind(t: dict, now: float, data: Path | None = None) -> dict:
    """Новое время напоминания: пояс записываем явно, прошедшее время — ошибка (просим уточнить),
    срок ``due`` по умолчанию — день напоминания, «что дальше» — «напомнить …»."""
    if not t.get("remind_at"):
        return t
    t["remind_at"] = reminders.normalize(t["remind_at"])
    t["tz"] = t.get("tz") or reminders.default_tz(data)
    if not reminders.in_future(t, datetime.fromtimestamp(now, UTC)):
        raise ValueError(f"время напоминания уже прошло: {reminders.human(t)} — уточните дату и время")
    t.setdefault("due", t["remind_at"][:10])
    t.setdefault("next", "напомнить " + reminders.short(t))
    return t


def yes(v) -> bool | None:
    """«да/нет» из CLI, панели и JSON: true/yes/да/1 — да; false/no/нет/0 — нет; пусто — не оценено."""
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("1", "y", "yes", "true", "да", "д", "on"):
        return True
    if s in ("0", "n", "no", "false", "нет", "н", "off"):
        return False
    raise ValueError("срочно / важно: yes или no")


def overdue(t: dict, today: str | None = None) -> bool:
    today = today or time.strftime("%Y-%m-%d")
    return bool(t.get("due")) and t.get("status") != "done" and str(t["due"]) < today


def quadrant(t: dict, today: str | None = None) -> int:
    """1–4 по срочности и важности; срок прошёл — срочно; не оценено — 0.

    Важность не указана — тоже 0 («не разобрано»), а не 3/4 «не важно» (пилот, Н5): срочное поручение без оценки
    важности не уходит в «делегировать» само; владелец оценит его сам.
    """
    u, i = t.get("urgent"), t.get("important")
    if overdue(t, today):
        u = True
    if i is None:
        return 0
    return {(True, True): 1, (False, True): 2, (True, False): 3, (False, False): 4}[(bool(u), bool(i))]


# Группы списка (владелец 21.11, ориентир — Things, Todoist, Linear): «Срочно» — срок прошёл, отмечено срочным или
# ждёт ответа владельца; «Сегодня» — срок сегодня или уже в работе; «Позже» — остальное; «Сделано» — выполненные.
GROUPS = {"urgent": "Срочно", "today": "Сегодня", "later": "Позже", "done": "Сделано"}


def group(t: dict, today: str | None = None) -> str:
    today = today or time.strftime("%Y-%m-%d")
    if t.get("status") == "done":
        return "done"
    if overdue(t, today) or t.get("urgent") is True or t.get("status") == "waiting":
        return "urgent"
    if str(t.get("due") or "") == today or t.get("status") == "doing":
        return "today"
    return "later"


def set_quadrant(d: dict, q) -> dict:
    """``--q 1..4`` → срочно и важно."""
    q = int(q)
    if q not in (1, 2, 3, 4):
        raise ValueError("квадрант: 1, 2, 3 или 4")
    return {**d, "urgent": q in (1, 3), "important": q in (1, 2)}


def order(items: list[dict]) -> list[dict]:
    """Выполненные — в конце; остальные — по квадрантам (1, не разобрано, 2, 3, 4), внутри — по статусу и новизне."""
    today = time.strftime("%Y-%m-%d")

    def key(t):
        if t.get("status") == "done":
            return (9, 0, -(t.get("done_at") or t.get("created") or 0))
        return (Q_ORDER[quadrant(t, today)], ORDER.get(t.get("status"), 9), -(t.get("created") or 0))
    return sorted(items, key=key)


class Stale(ValueError):
    """Задачу уже изменили (версия ``rev`` устарела): обработчик отвечает 409, страница обновит список."""


class Tasks:
    def __init__(self, path: Path, clock=time.time):
        self.path, self.clock, self.lock = Path(path), clock, threading.Lock()

    def _locked(self):
        """Замок потоков и процессов — тот же файл ``.tasks.json.lock``, что и до ``store.py``."""
        return jstore.locked(self.path)

    def _load(self) -> list[dict]:
        return [x for x in jstore.load(self.path, list) if isinstance(x, dict) and x.get("id")]

    def _save(self, items: list[dict]):
        done = [x for x in items if x.get("status") == "done"]
        if len(items) > MAX and done:                       # лишнее — самые старые выполненные
            drop = {x["id"] for x in sorted(done, key=lambda x: x.get("done_at") or 0)[:len(items) - MAX]}
            items = [x for x in items if x["id"] not in drop]
        jstore.save(self.path, items, ensure_ascii=False)

    def list(self) -> list[dict]:
        """По порядку; ``q`` — квадрант (0 — не оценено), ``overdue`` — срок прошёл, ``group`` — группа списка."""
        today = time.strftime("%Y-%m-%d")
        return [{**x, "q": quadrant(x, today), "overdue": overdue(x, today), "group": group(x, today)}
                for x in order(self._load())]

    def etag(self) -> str:
        """Версия списка — по содержимому файла (в режиме sqlite — по данным из SQLite): не менялся — 304 без тела."""
        if sqlstore.mode_for(self.path) == "sqlite":
            raw = json.dumps(self._load(), ensure_ascii=False, sort_keys=True).encode()
            return '"' + hashlib.sha256(raw).hexdigest()[:16] + '"'
        try:
            return '"' + hashlib.sha256(self.path.read_bytes()).hexdigest()[:16] + '"'
        except OSError:
            return '"empty"'

    def open_count(self) -> dict:
        """Счётчики открытых задач. Одно правило «срочно» (пилот, Н5): ``urgent`` — группа «Срочно» списка
        (срок прошёл, отмечено срочным или ждёт вас); ``waiting`` («ждут вас») — всегда часть ``urgent``.
        ``command`` — те же числа только для задач «Выполнить команду»: шторка без режима разработчика их не
        показывает, и панель вычитает их, чтобы шапка, навигация и шторка показывали одно число."""
        live = [x for x in self._load() if x.get("status") != "done"]

        def nums(xs):
            return {"open": len(xs), "waiting": sum(x.get("status") == "waiting" for x in xs),
                    "doing": sum(x.get("status") == "doing" for x in xs),   # «в работе» — сводка в полосе (17.11)
                    "urgent": sum(group(x) == "urgent" for x in xs)}       # шапка, навигация, шторка (21.11, Н5)
        n = nums(live)
        return {"open": n["open"], "waiting": n["waiting"], "q1": sum(quadrant(x) == 1 for x in live),
                "doing": n["doing"], "urgent": n["urgent"],
                "command": nums([x for x in live if x.get("kind") == "command"])}

    def add(self, d: dict, by: str = "owner") -> dict:
        if d.get("q"):
            d = set_quadrant(d, d["q"])
        t = clean(d)
        t.update(kind=d.get("kind") or "other", status=d.get("status") or "todo")
        t.setdefault("by", by)
        if t.get("remind_at"):                            # часы — только для напоминания: число вызовов прежнее
            _remind(t, self.clock(), self.path.parent)
        check(t)
        t.update(id=secrets.token_hex(4), created=self.clock())
        t["updated"] = t["created"]                       # последнее изменение — «что зависло» (экран «Штаб»)
        if t["status"] == "done":
            t["done_at"] = t["created"]
        with self._locked():
            items = self._load()
            old = next((x for x in items if reminders.same(x, t)), None) if t.get("remind_at") else None
            if old:                                       # дубль напоминания — вернуть уже поставленное
                return {**old, "dup": True}
            items.append(t)
            self._save(items)
        return t

    def update(self, tid: str, d: dict) -> dict:
        if d.get("q"):
            d = set_quadrant(d, d["q"])
        with self._locked():
            items = self._load()
            t = next((x for x in items if x["id"] == tid), None)
            if not t:
                raise LookupError("задачи уже нет")
            if d.get("rev") is not None and int(d["rev"]) != t.get("rev", 0):
                raise Stale("задачу уже изменили в другом месте — обновите список")
            new, now = {**t, **clean(d)}, self.clock()
            for k in ("kind", "status"):
                if d.get(k):
                    new[k] = d[k]
            if ("remind_at" in d or "tz" in d) and (new.get("remind_at"), new.get("tz")) != \
                    (t.get("remind_at"), t.get("tz")):     # перенос или отмена времени — отправим заново
                new.pop("reminded_at", None)
                if new.get("remind_at"):
                    if "due" not in d:
                        new["due"] = reminders.normalize(new["remind_at"])[:10]
                    _remind(new, now, self.path.parent)
            check(new)
            if new["status"] == "done" and t.get("status") != "done":
                new["done_at"] = now
            if new["status"] != "done":
                new.pop("done_at", None)
            taskruns.settle(new, t.get("status", ""), now)
            new["updated"], new["rev"] = now, t.get("rev", 0) + 1               # отсчёт «без движения» — с этой правки
            if "result" in d:                               # итог «Выполнить»: код и когда — без вывода
                new["result"] = {k: d["result"][k] for k in ("code", "at") if k in d["result"]}
            items[items.index(t)] = new
            self._save(items)
        self._closed(t, new)
        return new

    def _closed(self, was: dict, new: dict):
        if new["status"] == "done" and was.get("status") != "done" and new.get("team_to"):
            try:                                            # отчёт об ошибке закрыт — «Исправлено» человеку в чат
                from gas_pult import teammsg
                teammsg.on_done(self.path.parent, new)
            except (OSError, ValueError) as e:
                print("team_msg:", e, flush=True)

    def act(self, tid: str, what: str, me: dict, **kw) -> dict:
        """Исполнитель ``me`` (``{"who", "chat"}``) взял задачу, отметил сделанное, закончил или оставил её
        (``taskruns.act``). Замок общий для процессов: двое сразу одну задачу не возьмут."""
        with self._locked():
            items = self._load()
            n = next((i for i, x in enumerate(items) if x["id"] == tid), None)
            if n is None:
                raise LookupError("задачи уже нет")
            was, now = items[n], self.clock()
            new = taskruns.act(json.loads(json.dumps(was)), what, me, now, **kw)
            new["updated"], new["rev"] = now, was.get("rev", 0) + 1
            items[n] = new
            self._save(items)
        self._closed(was, new)
        return new

    def mark_reminded(self, ids: list[str], at: float | None = None) -> list[dict]:
        """Отметить напоминания отправленными — под замком и только те, что ещё не отмечены: вернёт именно их.
        Вызывающий шлёт только вернувшиеся — два процесса одно напоминание дважды не пришлют."""
        at, out = at or self.clock(), []
        with self._locked():
            items = self._load()
            for x in items:
                if x["id"] in ids and reminders.pending(x):
                    x["reminded_at"] = at
                    out.append(dict(x))
            if out:
                self._save(items)
        return out

    def remove(self, tid: str, rev=None) -> bool:
        """Убрать задачу. ``rev`` — версия, которую видел человек: устарела — ``Stale`` (задача не удалена)."""
        with self._locked():
            items = self._load()
            keep = [x for x in items if x["id"] != tid]
            if len(keep) == len(items):
                return False
            if rev is not None and int(rev) != next(x for x in items if x["id"] == tid).get("rev", 0):
                raise Stale("задачу уже изменили в другом месте — обновите список")
            self._save(keep)
        return True

    def get(self, tid: str) -> dict | None:
        return next((x for x in self._load() if x["id"] == tid), None)
