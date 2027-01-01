"""«Проекты» (задача 49, docs/PROJECTS.md): папка со своими инструкциями (``CLAUDE.md``), файлами, интеграциями и
моделью по умолчанию; внутри — много сессий (чатов).

Метаданные — ``<data>/projects.json`` (0600). Источник правды о сессиях — журналы Claude Code, а не этот файл: в нём
только имена, настройки и переименования. Файла нет — пульт строит его сам из папок, окон и ``add_dirs``
(миграция, раздел 2.5): идемпотентно (id — от ``realpath`` папки), ничего на диске не переносит и не удаляет.
Откат — удалить ``projects.json``.

Рабочие копии git worktree (``~/worktrees/*``) — не отдельные проекты, а доп. папки (``paths``) проекта основного
репозитория (вопрос 1 раздела 7 — по рекомендации документа).
"""

from __future__ import annotations

import collections
import contextlib
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path

from gas_pult import chatmcp, chatmode, handoff, harness, jsonl, modules, transcripts
from gas_pult import store as jstore
from gas_pult.config import write_private

# ``realpath`` обходит каждый компонент пути (lstat): ``of_path`` вызывается для каждого окна на каждый запрос списка,
# а проектов с путями — десятки (замер T165: 100 тыс. вызовов на 5 запросов, треть времени ``/api/sessions``).
# Ссылки меняются редко — результат помнится на ``REAL_TTL`` секунд.
REAL_TTL, _REAL = 3.0, {}
_mono = time.monotonic          # свои часы: тесты подменяют ``projects.time`` целиком


def real_cached(path: str, now: float | None = None) -> str:
    """``os.path.realpath`` с памятью на ``REAL_TTL`` секунд (путь тот же — ответ тот же, пока ссылки не менялись)."""
    now = _mono() if now is None else now
    hit = _REAL.get(path)
    if hit and now - hit[0] < REAL_TTL:
        return hit[1]
    if len(_REAL) > 4096:
        _REAL.clear()
    out = os.path.realpath(path)
    _REAL[path] = (now, out)
    return out

VERSION = 1
FILE = "projects.json"
HOME_NAME = "Домашняя"
TITLE_MAX = 60                                      # своё название («Переименовать»)
AUTO_MAX = 40                                       # название, которое пульт придумал сам: короткое, по смыслу


def pid_of(real: str) -> str:
    """Детерминированный id проекта по ``realpath`` папки: повторная миграция даёт те же id."""
    return "p" + hashlib.sha1(real.encode("utf-8", "surrogatepass")).hexdigest()[:10]


NEW_PREFIX = "pr"           # id нового проекта: «pr» + 12 знаков, от папки не зависит (docs/PROJECT_IDS.md)


def tilde(path: str, home: str) -> str:
    """Путь с ``~`` вместо домашней папки: в файле и ответах API — без личных путей."""
    home = home.rstrip("/")
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


def untilde(path: str, home: str) -> str:
    return home.rstrip("/") + path[1:] if path == "~" or path.startswith("~/") else path


def main_repo(folder: str) -> str:
    """Рабочая копия git worktree → папка основного репозитория (по файлу ``.git``: ``gitdir: …/.git/worktrees/x``);
    обычная папка — ""."""
    try:
        text = (Path(folder) / ".git").read_text(encoding="utf-8", errors="replace").strip()
    except (OSError, IsADirectoryError):
        return ""
    m = re.match(r"gitdir:\s*(.+?)/\.git/worktrees/[^/]+/?$", text)
    return os.path.realpath(m.group(1)) if m else ""


# «Новый проект»: имя человека (латиница или кириллица) → имя папки по правилу «Новой папки» (``bot.NAME_OK``):
# латиница в нижнем регистре, цифры, дефис, 2–41 знак; «/», «..» и прочее — дефисами, по краям — без них.
FOLDER_OK = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
NAME_MAX = 80
_LAT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
                 "u", "f", "kh", "ts", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"], strict=True))


def folder_of(name: str) -> str:
    """Имя папки для проекта «name»: «Магазин книг» → ``magazin-knig``, «../x» → ``x``. Не вышло 2 знаков — ""."""
    s = "".join(_LAT.get(ch, ch) for ch in (name or "").strip().lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:41].strip("-")
    return s if FOLDER_OK.match(s) else ""


def empty() -> dict:
    return {"v": VERSION, "projects": {}, "sessions": {}}


def canonical_sid(d: dict, sid: str) -> str:
    """Актуальный id журнала по цепочке ``replaced_by``; цикл не зацикливает. Смен у чата может быть сколько угодно:
    раньше после 32-й он распадался на два. Связь с сессией другого чата — ошибка записи, по ней не идём."""
    cur = str(sid or "").strip()
    if not cur:
        return ""
    meta = d.get("sessions") or {}
    seen = {cur}
    while (nxt := str((meta.get(cur) or {}).get("replaced_by") or "").strip()) and nxt not in seen:
        ours, its = ((meta.get(x) or {}).get("chat_id") for x in (cur, nxt))
        if ours and its and ours != its:
            break
        seen.add(nxt)
        cur = nxt
    return cur


def lead_of(d: dict, sid: str) -> dict:
    """Кто ведёт чат — ``{"profile", "model", "effort", "own"}`` (``Store.set_lead``); не записано — пусто."""
    return dict(((d.get("sessions") or {}).get(canonical_sid(d, sid)) or {}).get("lead") or {})


def chat_id_of(d: dict, sid: str) -> str:
    """Стабильный, не зависящий от поставщика ID чата (сохраняется при переключении поставщика и копии журнала)."""
    sid = str(sid or "").strip()
    if not sid:
        return ""
    return str(((d.get("sessions") or {}).get(sid) or {}).get("chat_id") or "") or sid


def chain(d: dict, sid: str) -> list[str]:
    """Все журналы чата по порядку — от первого к нынешнему. Основа — ``replaced_from`` назад от актуального; журналы с
    тем же номером чата, которых в ней нет (боковая копия, запись о которой переписали), — перед тем, кем они
    заменены, иначе в начало."""
    meta, cur = d.get("sessions") or {}, canonical_sid(d, sid)
    if not cur:
        return []
    cid, out = chat_id_of(d, cur), [cur]
    while (prev := str((meta.get(out[0]) or {}).get("replaced_from") or "")) and prev not in out:
        ours, its = ((meta.get(x) or {}).get("chat_id") for x in (out[0], prev))
        if ours and its and ours != its:                 # связь с сессией другого чата — ошибка записи: чужого не берём
            break
        out.insert(0, prev)
    side = [s for s, r in meta.items() if s not in out and isinstance(r, dict) and r.get("chat_id") == cid]
    if cid not in out and cid not in side and transcripts.valid_sid(cid):
        side.insert(0, cid)                              # номер чата — id первого журнала
    for s in side:
        nxt, seen = s, {s}
        while (nxt := str((meta.get(nxt) or {}).get("replaced_by") or "")) and nxt not in seen and nxt not in out:
            seen.add(nxt)
        out.insert(out.index(nxt) if nxt in out else 0, s)
    return out


def order_of(d: dict, who: str | None) -> dict:
    """Свой порядок групп панели человека: {группа: [id…]} (``Store.set_order``)."""
    return dict((d.get("order") or {}).get(str(who)) or {}) if who else {}


def pins_of(d: dict, who: str | None) -> tuple[dict, dict]:
    """Закрепления человека: (проекты ``{pid: время}``, сессии и чаты ``{ключ: время}``). ``who`` None — пусто."""
    mine = ((d.get("pins") or {}).get(str(who)) or {}) if who else {}
    return mine.get("projects") or {}, mine.get("chats") or {}


def _migrate_pins(d: dict):
    """Прежние общие закрепления (``pinned`` у проекта, плоские ``pins`` ``{ключ: время}``) — в закрепления владельца.
    Идемпотентно; на диск попадает со следующей записью."""
    pins = d.get("pins") if isinstance(d.get("pins"), dict) else {}
    flat = {k: v for k, v in pins.items() if not isinstance(v, dict)}
    olds = {pid: p["pinned"] for pid, p in d["projects"].items() if isinstance(p, dict) and p.get("pinned")}
    if not flat and not olds:
        return
    pins = {k: v for k, v in pins.items() if isinstance(v, dict)}
    owner = pins.setdefault("owner", {})
    for k, v in flat.items():
        if isinstance(v, int) and v > 0:
            owner.setdefault("chats", {}).setdefault(k, v)
    for pid, v in olds.items():
        owner.setdefault("projects", {}).setdefault(pid, v if isinstance(v, int) and v > 1 else 1)
        d["projects"][pid]["pinned"] = False
    d["pins"] = pins


class Store:
    """``projects.json`` под замком. ``home`` — домашняя папка сервера (для ``~``), путь проекта хранится с ``~``."""

    def __init__(self, file: Path, home: str):
        self.file, self.home = file, home.rstrip("/") or "/"

    def read(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return empty()
        if not isinstance(d, dict) or not isinstance(d.get("projects"), dict):
            return empty()
        d.setdefault("sessions", {})
        _migrate_pins(d)
        return d

    def write(self, d: dict):
        write_private(self.file, json.dumps(d, ensure_ascii=False, indent=1) + "\n")

    def stamp(self) -> tuple:
        """Отметка файла. Список пишут панель, бот и скрипты: записал другой процесс — отметка другая."""
        try:
            st = self.file.stat()
            return st.st_ino, st.st_mtime_ns, st.st_size
        except OSError:
            return ()

    def real(self, p: dict) -> str:
        return os.path.realpath(untilde(p["path"], self.home)) if p.get("path") else ""   # проект бывает без папки

    def exists(self) -> bool:
        return self.file.exists()

    # ---------- миграция и досоздание ----------
    def sync(self, folders: list[str], windows: list[dict], add_dirs: dict | None = None) -> dict:
        """Каждая папка из ``folders`` (домашняя и подпапки корней) и каждое окно Claude вне проектов → авто-проект;
        рабочая копия worktree → доп. папка проекта основного репозитория; ``add_dirs`` (#123) → ``repos``.
        Существующие проекты не меняются (имя, архив, настройки — как оставил человек). Пишем, только если что-то
        добавилось. Возвращает данные."""
        with jstore.locked(self.file):
            d = self.read()
            before = json.dumps(d, sort_keys=True)
            home_real = os.path.realpath(self.home)
            later: list[str] = []
            for f in folders:
                if not os.path.isdir(f):
                    continue
                if main_repo(f):
                    later.append(f)                     # worktree — после основных: основной может идти позже
                else:
                    self._add(d, f, home_real)
            for w in windows:
                if w.get("space") or not (harness.is_agent(w) or w.get("mark")) or not w.get("path"):
                    continue
                if self.of_path(d, w["path"]) is None and os.path.isdir(w["path"]):
                    if main_repo(w["path"]):
                        later.append(w["path"])
                    else:
                        self._add(d, w["path"], home_real)
            for f in later:
                self._attach(d, f, home_real)
            for key, dirs in (add_dirs or {}).items():
                pid = self.of_path(d, key)
                if pid and isinstance(dirs, list):
                    p = d["projects"][pid]
                    have = list(p.get("repos") or [])
                    for x in dirs:
                        if isinstance(x, str) and (t := tilde(x, self.home)) not in have:
                            have.append(t)
                    p["repos"] = have
            d["v"] = VERSION
            if json.dumps(d, sort_keys=True) != before or not self.file.exists():
                self.write(d)
            return d

    def new_id(self, d: dict) -> str:
        """Постоянный id нового проекта: случайный, от папки не зависит — её можно сменить; проект бывает без папки."""
        while (pid := NEW_PREFIX + uuid.uuid4().hex[:12]) in d["projects"]:
            pass
        return pid

    def by_path(self, d: dict, real: str) -> str | None:
        """Проект, у которого эта папка — главная или дополнительная (поиск по пути, а не по хэшу в id)."""
        if not real:
            return None
        for pid, p in d["projects"].items():
            for x in filter(None, [p.get("path"), *(p.get("paths") or [])]):
                if real_cached(untilde(x, self.home)) == real:
                    return pid
        return None

    def create(self, folder: str, name: str, by: int | None = None, profile: str = "", model: str = "") -> str:
        """«Новый проект»: запись для только что созданной папки — имя человека, кто создал, поставщик и модель по
        умолчанию (пусто — как у пульта). Id — новый случайный (``pr…``). Проект с этой папкой уже есть — его id,
        запись не трогаем (папку ищем по пути)."""
        with jstore.locked(self.file):
            d = self.read()
            real = os.path.realpath(folder)
            if pid := self.by_path(d, real):
                return pid
            pid = self._add(d, real, os.path.realpath(self.home), pid=self.new_id(d))
            d["projects"][pid].update({"name": (name.strip() or os.path.basename(real))[:NAME_MAX],
                                       "origin": "new", "by": by, "profile": profile, "model": model})
            d["v"] = VERSION
            self.write(d)
            return pid

    def create_folderless(self, name: str, by: int | None = None, profile: str = "", model: str = "") -> str:
        """Проект без папки: живёт в списке, чаты — после «Привязать к папке» (``set_folder``)."""
        with jstore.locked(self.file):
            d = self.read()
            pid = self._add(d, "", os.path.realpath(self.home), pid=self.new_id(d))
            d["projects"][pid].update({"name": (name.strip() or "Проект")[:NAME_MAX], "origin": "new", "by": by,
                                       "profile": profile, "model": model})
            d["v"] = VERSION
            self.write(d)
            return pid

    def _add(self, d: dict, folder: str, home_real: str, pid: str = "") -> str:
        """Запись проекта. Папка уже у какого-то проекта — его id (повторная синхронизация ничего не дублирует);
        найденная автоматически папка (без ``pid``) получает прежний id-хэш (``pid_of``) — стабилен между запусками."""
        real = os.path.realpath(folder) if folder else ""
        if not pid:
            if existing := self.by_path(d, real):
                return existing
            pid = pid_of(real)
        if pid in d["projects"]:
            return pid
        mk = (modules.mark_of(Path(real)) or {}) if real else {}
        name = HOME_NAME if real and real == home_real else (str(mk.get("title") or "") or os.path.basename(real))
        d["projects"][pid] = {
            "id": pid, "name": name[:80], "path": tilde(real, self.home) if real else "", "paths": [],
            "owner": {"kind": "person", "uid": None}, "share": [],
            "origin": f"module:{mk['id']}" if mk.get("id") else "auto",
            "created": int(time.time()), "by": None, "profile": "", "model": "", "effort": "",
            "integrations": [], "files": "files", "repos": [], "pinned": False, "archived": False}
        return pid

    def set_folder(self, pid: str, real: str) -> dict:
        """«Привязать к папке» (``real`` — realpath) или «Отвязать» (пусто): главная папка проекта меняется, id — нет.
        Прежняя главная папка остаётся в ``paths``: её журналы чатов по-прежнему в проекте, ничего не теряется. Папка
        уже у другого проекта — отказ (проекты не сливаем)."""
        with jstore.locked(self.file):
            d = self.read()
            p = d["projects"].get(pid)
            if p is None:
                raise LookupError("проекта нет — обновите список")
            if real and (other := self.by_path(d, real)) not in (None, pid):
                raise ValueError(f"эта папка уже у проекта «{d['projects'][other].get('name', '')}»")
            old = p.get("path") or ""
            new = tilde(real, self.home) if real else ""
            paths = [x for x in (p.get("paths") or []) if x != new]
            if old and old != new and old not in paths:
                paths.append(old)
            p["path"], p["paths"] = new, paths
            self.write(d)
            return p

    def _attach(self, d: dict, folder: str, home_real: str):
        """Рабочая копия → ``paths`` проекта основного репозитория; основного нет среди проектов — свой проект."""
        real = os.path.realpath(folder)
        main = main_repo(real)
        owner = next((pid for pid, p in d["projects"].items() if self.real(p) == main), None)
        if owner is None:
            self._add(d, real, home_real)
            return
        mine = d["projects"].get(pid_of(real))
        if mine and mine.get("origin") == "auto" and pid_of(real) != owner:
            return                                       # уже отдельный проект (прошлая миграция) — не трогаем
        p = d["projects"][owner]
        t = tilde(real, self.home)
        if t not in p.setdefault("paths", []):
            p["paths"].append(t)

    # ---------- окно → проект ----------
    def of_path(self, d: dict, path: str) -> str | None:
        """Проект папки: ``realpath`` внутри ``path`` или ``paths`` проекта — самое длинное совпадение. Домашняя папка —
        только точное совпадение (иначе в неё попало бы всё)."""
        if not path:
            return None
        real = real_cached(path)
        home_real = real_cached(str(self.home))
        best, n = None, -1
        for pid, p in d["projects"].items():
            for x in filter(None, [p.get("path"), *(p.get("paths") or [])]):
                r = real_cached(untilde(x, self.home))
                inside = real == r or (r != home_real and real.startswith(r.rstrip("/") + "/"))
                if inside and len(r) > n:
                    best, n = pid, len(r)
        return best

    def set_chat(self, sid: str, pid: str, title=None, hidden=None) -> dict:
        """Своё название и «скрыт» у чата (``sessions``) — единственное, что пульт хранит о сессии сверх журнала."""
        with jstore.locked(self.file):
            d = self.read()
            rec = dict(d["sessions"].get(sid) or {})
            rec["project"] = pid
            if title is not None:
                rec["title"] = title
                if not title:
                    rec.pop("title")
            if hidden is not None:
                rec["hidden"] = hidden
            d["sessions"][sid] = rec
            self.write(d)
            return rec

    def set_lead(self, sid: str, profile: str, model: str = "", effort: str | None = None, own: bool | None = None):
        """Кто ведёт чат: поставщик (или агент), модель и усилие, с которыми его запустили. Хранится у чата, а не у
        окна: окно закрывают, усыпляют и пересоздают, и модель молча менялась — вели на Kimi, после сна отвечал
        DeepSeek, после «Продолжить» — Claude (стенд 17.12). Пустая модель — «Авто»; ``effort`` None — прежнее.
        ``own`` — так выбрал человек в этом чате; None — как было, пока поставщик тот же."""
        if not sid:
            return
        with jstore.locked(self.file):
            d = self.read()
            rec = dict(d["sessions"].get(sid) or {})
            old, profile = rec.get("lead") or {}, profile or "claude"
            same = old.get("profile") == profile
            effort = effort if effort is not None else old.get("effort", "") if same else ""
            own = own if own is not None else same and bool(old.get("own"))
            new = {k: v for k, v in (("profile", profile), ("model", model), ("effort", effort), ("own", own)) if v}
            if new != old:
                d["sessions"][sid] = {**rec, "lead": new}
                self.write(d)

    def toggle_pin(self, sid: str, pin: dict, on: bool | None = None) -> bool:
        """Закрепить или открепить сообщение чата (``msgpin``): ``on`` не задан — переключить. Возвращает, закреплено ли
        оно теперь. Лишнее сверх ``msgpin.MAX`` — отказ, а не молчаливое вытеснение."""
        from gas_pult import msgpin
        if not sid:
            raise ValueError("у чата ещё нет разговора — напишите первое сообщение")
        with jstore.locked(self.file):
            d = self.read()
            rec = dict(d["sessions"].get(sid) or {})
            pins = [x for x in rec.get("pins") or [] if isinstance(x, dict)]
            have = any(x.get("k") == pin["k"] for x in pins)
            want = (not have) if on is None else bool(on)
            if want and not have:
                if len(pins) >= msgpin.MAX:
                    raise ValueError(f"закреплено {msgpin.MAX} сообщений — открепите лишнее")
                pins.append(pin)
            elif not want and have:
                pins = [x for x in pins if x.get("k") != pin["k"]]
            if pins:
                rec["pins"] = pins
            else:
                rec.pop("pins", None)
            if rec != (d["sessions"].get(sid) or {}):
                d["sessions"][sid] = rec
                self.write(d)
        return want

    @staticmethod
    def pins_of(chats: dict, sid: str) -> list[dict]:
        """Закреплённые сообщения чата по ``projects.json``; нет записи — пусто."""
        rec = ((chats or {}).get("sessions") or {}).get(str(sid or "")) or {}
        return [x for x in rec.get("pins") or [] if isinstance(x, dict)]

    def set_owner(self, sid: str, uid):
        """Чей это чат (id человека): по нему запуск берёт личные сведения («Что пульт помнит обо мне»,
        ``personal_memory``). Задаётся один раз при создании чата и идёт за разговором (``supersede``); не задан —
        сведения чату не отдаются. Чужого владельца не перезаписываем."""
        if not sid or uid in (None, ""):
            return
        with jstore.locked(self.file):
            d = self.read()
            rec = dict(d["sessions"].get(sid) or {})
            if rec.get("owner") in (None, ""):
                rec["owner"] = int(uid)
                d["sessions"][sid] = rec
                self.write(d)

    def set_mode(self, sid: str, mode: str):
        """Режим чата (``chatmode``): память, инструкции, подключения. Хранится у чата — переживает сон, «Продолжить» и
        смену поставщика (``supersede`` переносит его на новую сессию). Обычный — поле убирается."""
        if not sid:
            return
        mode = chatmode.check(mode)
        with jstore.locked(self.file):
            d = self.read()
            rec = dict(d["sessions"].get(sid) or {})
            if mode == chatmode.NORMAL:
                rec.pop("mode", None)
            else:
                rec["mode"] = mode
            if rec != (d["sessions"].get(sid) or {}):
                d["sessions"][sid] = rec
                self.write(d)

    def supersede(self, old_sid: str, new_sid: str, pid: str = "", title: str | None = None) -> dict:
        """Чат перешёл на чистую копию журнала ``new_sid`` (переключение поставщика / дедупликация):
        - старый ``old_sid`` помечается ``replaced_by`` + ``hidden=True`` (файл на диске НЕ удаляется);
        - у обоих сохраняется единый независимый ``chat_id``;
        - название, закрепления ``pins`` и порядок ``order`` переносятся на ``new_sid``."""
        old_sid, new_sid = str(old_sid or "").strip(), str(new_sid or "").strip()
        if not old_sid or not new_sid or old_sid == new_sid:
            return {}
        with jstore.locked(self.file):
            d = self.read()
            sessions = d.setdefault("sessions", {})
            old_rec = dict(sessions.get(old_sid) or {})
            new_rec = dict(sessions.get(new_sid) or {})
            proj = str(pid or new_rec.get("project") or old_rec.get("project") or "")
            cid = str(old_rec.get("chat_id") or new_rec.get("chat_id") or old_sid)

            old_rec["chat_id"] = cid
            old_rec["replaced_by"] = new_sid
            old_rec["hidden"] = True
            if proj:
                old_rec["project"] = proj
            sessions[old_sid] = old_rec

            new_rec["chat_id"] = cid
            new_rec["replaced_from"] = old_sid
            if proj:
                new_rec["project"] = proj
            if title:
                new_rec["title"] = title
            elif old_rec.get("title") and not new_rec.get("title"):
                new_rec["title"] = old_rec["title"]
            if old_rec.get("lead") and not new_rec.get("lead"):
                new_rec["lead"] = old_rec["lead"]
            if old_rec.get("pins") and not new_rec.get("pins"):
                new_rec["pins"] = old_rec["pins"]            # закреплённые сообщения идут за разговором
            if old_rec.get("owner") not in (None, "") and new_rec.get("owner") in (None, ""):
                new_rec["owner"] = old_rec["owner"]          # чей чат — тоже идёт за разговором
            if old_rec.get("mode") and not new_rec.get("mode"):
                new_rec["mode"] = old_rec["mode"]            # режим чата (chatmode) идёт за разговором
            sessions[new_sid] = new_rec

            old_key, new_key = f"sid:{old_sid}", f"sid:{new_sid}"
            for mine in (d.get("pins") or {}).values():
                if not isinstance(mine, dict):
                    continue
                chats = mine.get("chats")
                if isinstance(chats, dict) and old_key in chats:
                    ts = chats.pop(old_key)
                    if isinstance(ts, int):
                        chats[new_key] = max(int(chats.get(new_key) or 0), ts)

            for groups in (d.get("order") or {}).values():
                if not isinstance(groups, dict):
                    continue
                for grp, items in list(groups.items()):
                    if not isinstance(items, list):
                        continue
                    out: list[str] = []
                    for it in items:
                        v = new_key if it == old_key else (new_sid if it == old_sid else it)
                        if v not in out:
                            out.append(v)
                    groups[grp] = out

            self.write(d)
            return new_rec

    def set_project(self, pid: str, name=None, archived=None, deleted=None, kept=None, about=None) -> dict:
        """Название, архив и мягкое удаление (Корзина) — только в ``projects.json``: папку на диске не трогаем."""
        with jstore.locked(self.file):
            d = self.read()
            p = d["projects"].get(pid)
            if p is None:
                raise LookupError("проекта нет — обновите список")
            if name is not None:
                p["name"] = name
            if archived is not None:
                p["archived"] = bool(archived)
            if deleted is not None:
                if deleted:
                    p["deleted_at"] = int(time.time())
                else:
                    p.pop("deleted_at", None)
                    p.pop("kept_chats", None)
            if about is not None:
                if about:
                    p["about"] = about
                else:
                    p.pop("about", None)
            if kept is not None and p.get("deleted_at"):
                p["kept_chats"] = bool(kept)             # «чаты оставить»: завершённые чаты видны вне проекта
            self.write(d)
            return p

    ORDER_GROUP = re.compile(r"^(pins|proj|chats|p:[A-Za-z0-9_.-]{1,64})$")

    def set_order(self, who: str, grp: str, ids: list) -> list[str]:
        """Свой порядок в группе панели (владелец 20.11: «двигать между собой, ставить приоритет»): ``pins`` —
        закреплённые, ``proj`` — проекты, ``chats`` — чаты, ``p:<id проекта>`` — чаты проекта. Свой у каждого
        человека (``who``), на сервере — одинаков на всех устройствах. Пустой список — вернуть порядок по умолчанию."""
        if not self.ORDER_GROUP.match(str(grp or "")):
            raise ValueError("неизвестная группа")
        clean = [str(x)[:200] for x in (ids or []) if str(x).strip()][:500]
        with jstore.locked(self.file):
            d = self.read()
            mine = d.setdefault("order", {}).setdefault(str(who), {})
            if clean:
                mine[grp] = clean
            else:
                mine.pop(grp, None)
            self.write(d)
        return clean

    def set_pin(self, who: str, on: bool, pid: str = "", key: str = "") -> int:
        """«Закрепить» / «Открепить» — свои у каждого человека (``who``: «owner» или Telegram ID участника):
        ``pins[who]["projects"][pid]`` или ``pins[who]["chats"][key]`` (``sid:<id сессии>`` или ``path:<папка с ~>``
        у старого окна без метки). Значение — время закрепления: порядок в группе «Закреплённые». Возвращает его
        или 0."""
        ts = int(time.time()) if on else 0
        with jstore.locked(self.file):
            d = self.read()
            if pid and pid not in d["projects"]:
                raise LookupError("проекта нет — обновите список")
            mine = d.setdefault("pins", {}).setdefault(str(who), {})
            box = mine.setdefault("projects" if pid else "chats", {})
            if ts:
                box[pid or key] = ts
            else:
                box.pop(pid or key, None)
            self.write(d)
            return ts

    def folders_of(self, p: dict) -> list[str]:
        """Все папки проекта (главная и рабочие копии) — полными путями."""
        return [untilde(x, self.home) for x in [p.get("path"), *(p.get("paths") or [])] if x]


# ---------- сессии проекта из журналов Claude Code ----------
_titles: dict[str, tuple[int, int, str]] = {}       # файл журнала → (mtime_ns, размер, название)


def session_files(folders: list[str], homes: list) -> list[Path]:
    """Журналы всех папок проекта во всех папках Claude Code (владелец — None, участники — свои). Запуски
    ``claude -p`` (плановые задания, ``entrypoint`` = ``sdk-cli``) — не чаты проекта: их не показываем."""
    out: list[Path] = []
    seen: set[Path] = set()
    for f in folders:
        for h in homes:
            for x in transcripts.transcripts(f, h):
                if x not in seen and transcripts.inside(x, h) and not transcripts.is_batch(x):   # ссылка наружу — нет
                    seen.add(x)
                    out.append(x)
    return out


def extra_agent_sessions(folders: list[str]) -> list[dict]:
    """Завершённые журналы других агентов (Codex, Antigravity, Pi) для папок проекта (Лагода v2 PR 3)."""
    from gas_pult import harness

    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for folder in folders:
        for name in ("codex", "antigravity", "pi"):
            h = harness.HARNESSES.get(name)
            if not h:
                continue
            try:
                f = h.latest(folder)
            except (OSError, ValueError, RuntimeError):
                continue
            if not f:
                continue
            sid = h.sid_of(f)
            key = (name, sid)
            if key in seen:
                continue
            seen.add(key)
            mtime = 0
            if isinstance(f, Path):
                try:
                    mtime = int(f.stat().st_mtime)
                except OSError:
                    mtime = 0
            title = ""
            try:
                title = h.preview(folder, sid=sid) or h.title
            except (OSError, ValueError, RuntimeError):
                title = h.title
            out.append({"id": sid, "harness": name, "title": str(title)[:TITLE_MAX], "last": mtime, "folder": folder})
    out.sort(key=lambda x: -int(x.get("last") or 0))
    return out


def said(e: dict) -> bool:
    """Настоящее сообщение переписки: запрос человека или ответ Claude с текстом — не служебная запись
    (``ai-title``, ``mode``, ``queue-operation``…), не субагент, не ответ-заглушка Claude Code (``<synthetic>``)."""
    if e.get("isSidechain"):
        return False
    if e.get("type") == "user":
        return transcripts.is_real_prompt(e)
    if e.get("type") == "assistant":
        msg = e.get("message") or {}
        return bool(transcripts.text_of(msg.get("content")).strip()) and not str(msg.get("model") or "").startswith("<")
    return False


def epoch(ts) -> int:
    """``2026-11-09T16:06:00.123Z`` → секунды; не разобрать — 0."""
    try:
        return int(datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


_tails: dict[str, tuple[int, int, dict]] = {}       # файл → (mtime_ns, размер, {last, ai})


def tail_info(f: Path, step: int = 262144, limit: int = 8 * 1024 * 1024, enough: int = 1024 * 1024) -> dict:
    """С конца журнала: когда было последнее настоящее сообщение (``last``, секунды) и последнее название, которое
    дал чату Claude Code (запись ``ai-title``, ``ai``). Время изменения файла для порядка не годится: «Продолжить»,
    смена режима или закрытие окна дописывают служебные записи — и старый чат прыгал наверх «только что».
    Читается не больше ``limit`` байт с конца; не нашли сообщения в них — время изменения файла (``cut``); сообщение
    нашлось, а названия нет и в ``enough`` байт — дальше не ищем (название — из начала файла).
    Кэш — по времени изменения и размеру."""
    try:
        st = f.stat()
    except OSError:
        return {"last": 0, "ai": "", "cut": False}
    key = str(f)
    old = _tails.get(key)
    if old and old[0] == st.st_mtime_ns and old[1] == st.st_size:
        return old[2]
    last, ai, pos, buf, read = 0, "", st.st_size, b"", 0
    try:
        with open(f, "rb") as fh:
            while pos > 0 and read < limit and not (last and (ai or read >= enough)):
                start = max(0, pos - step)
                fh.seek(start)
                buf = fh.read(pos - start) + buf
                read += pos - start
                pos = start
                lines = buf.split(b"\n")
                buf, lines = (lines[0], lines[1:]) if pos > 0 else (b"", lines)   # первая строка куска — обрывок
                for raw in reversed(lines):
                    if not ai and b'"ai-title"' in raw:
                        with contextlib.suppress(ValueError):
                            e = json.loads(raw)
                            if e.get("type") == "ai-title":
                                ai = " ".join(str(e.get("aiTitle") or "").split())
                    elif not last and (b'"user"' in raw or b'"assistant"' in raw):
                        try:
                            e = json.loads(raw)
                        except ValueError:
                            continue
                        if said(e):
                            last = epoch(e.get("timestamp"))
                    if last and ai:
                        break
    except OSError:
        return {"last": 0, "ai": "", "cut": False}
    cut = not last and pos > 0
    out = {"last": last or (int(st.st_mtime) if cut else 0), "ai": ai, "cut": cut}
    if len(_tails) > 5000:
        _tails.clear()
    _tails[key] = (st.st_mtime_ns, st.st_size, out)
    return out


def last_said(f: Path) -> int:
    """Когда в чате было последнее настоящее сообщение (секунды); сообщений нет — 0."""
    return tail_info(f)["last"]


def title_of(f: Path, head: int = 262144) -> str:
    """Название чата: последнее название от Claude Code (``ai-title``, как в его списке ``/resume``) → запись
    ``summary`` → первое настоящее сообщение человека (до 60 знаков). Начало файла кэшируется по размеру: журнал
    только дописывается; название Claude Code — с конца (``tail_info``)."""
    try:
        st = f.stat()
    except OSError:
        return ""
    ai = tail_info(f)["ai"]
    if ai and not is_status(ai):
        t = ai
    else:                       # название-статус («Ожидание формулировки задачи») — не название (владелец 19.11)
        h = _head_title(f, st, head)
        good = next((x for x in (h["ai"], h["summary"]) if x and not is_status(x)), "")
        status = ai or h["ai"]                      # Claude Code назвал чат статусом — смысл из сообщений человека
        t = good or ((first_words(h["meaning"]) or status) if status else h["summary"] or first_words(h["meaning"], 6)
                     or h["first"])
    return short(t)


def short(t: str, n: int = AUTO_MAX) -> str:
    """Название, придуманное не человеком: до ``n`` знаков, по границе слова («Проверка пульта: какая ты модель?
    Ответь одной строкой.» → «Проверка пульта: какая ты модель?»). Одно правило для списка, шапки и корзины."""
    t = " ".join(str(t or "").split())
    if len(t) <= n:
        return t
    cut = t[:n - 1]
    if " " in cut and not t[n - 1:n].isspace():
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" .,:;!?—-") + "…"


# Название по смыслу, а не состояние (владелец 19.11: «никаких непонятных автонаименований — по общему смыслу
# присваивать название»; пользователь фокус-ссылки: «Ожидание формулировки задачи» — это не название чата).
# Claude Code сам называет чат (``ai-title``) и переименовывает по ходу — пока задачи нет, получается статус.
STATUS = re.compile(r"^\W*(ожидани|ожида[ею]т|жд[её]т|приветстви|знакомств|начало (разговора|работы|сессии)|"
                    r"нов(ый|ая) (чат|разговор|сессия)|без (темы|названия)|пустой|greeting|waiting|awaiting|"
                    r"new (chat|conversation|session)|untitled|hello|introduction)", re.I)


def is_status(t: str) -> bool:
    return bool(STATUS.match(str(t or "")))


SMALL = frozenset({"и", "в", "во", "на", "с", "со", "к", "ко", "о", "об", "от", "для", "по", "за", "из", "у", "а",
                   "но", "или", "что", "как", "the", "a", "an", "and", "or", "of", "to", "for", "in", "on", "with"})


def first_words(t: str, n: int = 5) -> str:
    """Первое сообщение человека — 3–5 слов, если в нём есть смысл (3 слова и больше): «привет» — не название.
    Предлог или союз в конце обрезаем («…кухни для» → «…кухни»)."""
    w = str(t or "").split()
    if len(w) < 3:
        return ""
    cut = w[:n]
    while len(cut) > 2 and cut[-1].lower().strip(".,:;!?") in SMALL:
        cut.pop()
    out = " ".join(cut).rstrip(".,:;!?")
    return out[:1].upper() + out[1:] + ("…" if len(w) > n else "")


def _head_title(f: Path, st, head: int) -> dict:
    key = str(f)
    old = _titles.get(key)
    if old and (old[0] == st.st_mtime_ns or (old[2] and st.st_size >= old[1])):
        return old[2]                               # журнал только дописывается — начало, а с ним название, то же
    summary, first, ai, meaning = "", "", "", ""
    try:
        with open(f, "rb") as fh:
            chunk = fh.read(head)
    except OSError:
        return {"ai": "", "summary": "", "first": ""}
    for line in chunk.split(b"\n"):
        if b'"summary"' not in line and b'"user"' not in line and b'"ai-title"' not in line:
            continue
        if not (e := jsonl.parse(line)):
            continue
        if e.get("type") == "ai-title" and e.get("aiTitle"):
            if not ai or not is_status(e["aiTitle"]):  # последнее название по смыслу; статус — только если другого нет
                ai = str(e["aiTitle"])
        elif e.get("type") == "summary" and e.get("summary"):
            summary = str(e["summary"])
        elif not meaning and e.get("type") == "user" and not e.get("isSidechain") and transcripts.is_real_prompt(e):
            text = transcripts.shown(transcripts.PASTED.sub("", transcripts.text_of(e["message"]["content"])).strip())
            if text.startswith(handoff.MARK):              # передача новому агенту — слова пульта
                continue
            first = first or text
            meaning = text if len(text.split()) >= 3 else ""     # первое сообщение со смыслом («привет» — нет)
    t = {k: " ".join(v.split()) for k, v in (("ai", ai), ("summary", summary), ("first", first), ("meaning", meaning))}
    if len(_titles) > 5000:
        _titles.clear()
    _titles[key] = (st.st_mtime_ns, st.st_size, t)
    return t


_prompts: dict[str, tuple[int, int, int]] = {}       # файл → (номер файла, прочитано байт, сообщений человека)


def prompts(f: Path) -> int:
    """Сколько настоящих сообщений человека в журнале. Журнал только дописывается — читаем лишь новое: у открытого чата
    на 300 МБ каждый показ списка проектов перечитывал его целиком."""
    try:
        st = f.stat()
    except OSError:
        return 0
    key = str(f)
    ino, at, n = _prompts.get(key, (0, 0, 0))
    if ino != st.st_ino or st.st_size < at:              # другой файл или стал короче — с начала
        at, n = 0, 0
    if st.st_size > at:
        with contextlib.suppress(OSError):
            for raw in jsonl.lines(f, at):
                at += len(raw)
                n += bool(b'"user"' in raw and (e := jsonl.parse(raw)) and e.get("type") == "user"
                          and not e.get("isSidechain") and transcripts.is_real_prompt(e))
        if len(_prompts) > 5000:
            _prompts.clear()
        _prompts[key] = (st.st_ino, at, n)
    return n


ESCAPED = re.compile(r"\\u(04[0-9a-f]{2})")          # кириллица в журнале бывает записана кодами (\u0441…)


def contains(f: Path, q: str, limit: int = 32 * 1024 * 1024) -> bool:
    """Есть ли ``q`` в тексте журнала, без учёта регистра — грубо, по строкам JSON; большие файлы — до ``limit``."""
    q = q.lower()
    words = {q, *(json.dumps(q, ensure_ascii=x)[1:-1] for x in (True, False))}       # как слово записано в JSON
    with contextlib.suppress(OSError), open(f, "rb") as fh:
        for raw in fh:                               # по строке: 32 МБ разом — это 200 МБ памяти на каждый журнал
            text = raw.decode("utf-8", "replace").lower()
            if "\\u04" in text:
                text += ESCAPED.sub(lambda m: chr(int(m[1], 16)).lower(), text)
            if any(w in text for w in words):
                return True
            limit -= len(raw)
            if limit <= 0:
                break
    return False


def stats(files: list[Path]) -> dict:
    """Сколько чатов у проекта, когда в последнем было настоящее сообщение (не время изменения файла) и его журнал.
    Равное время — у кого файл новее."""
    best, lf = (0, 0), None
    for f in files:
        try:
            m = f.stat().st_mtime
        except OSError:
            continue
        k = (last_said(f), m)
        if k[0] and k > best:
            best, lf = k, f
    return {"total": len(files), "last": best[0] or None, "last_file": lf}


# ---------- поиск и безопасное схлопывание копий журналов (без удаления файлов) ----------
_NOISE_TITLE = re.compile(r"^\s*(архив|удалить)\s*[-—:]|-\s*дубль\s*\d*\s*$", re.I)


def _first_prompt_sig(f: Path) -> tuple[str, str, str]:
    """Подпись начала чата: ``(uuid первого сообщения, timestamp до секунды, первые 160 знаков текста)``.
    Копия от ``gateway_copy`` сохраняет точный ``uuid`` и ``timestamp`` первого сообщения; два независимых
    запуска в ту же секунду имеют разные ``uuid`` и никогда не склеиваются."""
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"user"' not in line or '"isSidechain":true' in line.replace(" ", ""):
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("type") == "user" and not e.get("isSidechain") and transcripts.is_real_prompt(e):
                    ts = str(e.get("timestamp") or "")[:19]
                    uid = str(e.get("uuid") or "").strip()
                    text = transcripts.text_of((e.get("message") or {}).get("content")).strip()[:160]
                    if ts and text:
                        return uid, ts, text
    except OSError:
        pass
    return "", "", ""


def _pick_chain_title(items: list[dict], keep_sid: str) -> str:
    """Лучшее пользовательское название в цепочке дублей: сначала чистое у ``keep``, затем чистое (не «Архив -» /
    «Удалить -» / «- Дубль N») у любой копии; если все названия — пометки дублей, вернуть ``""`` (из журнала)."""
    keep_title = next((x["title"] for x in items if x["sid"] == keep_sid and x["title"]), "")
    if keep_title and not _NOISE_TITLE.search(keep_title):
        return keep_title
    clean = [x["title"] for x in items if x["title"] and not _NOISE_TITLE.search(x["title"])]
    if clean:
        return clean[0]
    return ""


def dedup_scan(store: Store, homes: list, open_sids: set[str] | None = None) -> list[dict]:
    """Найти точные цепочки копий журналов (одинаковые ``uuid``, время и текст первого сообщения) по всем проектам.
    Ничего не меняет. Возвращает список планов:
    ``{project, project_name, keep, supersede, title, started, preview}``."""
    d = store.read()
    meta = d.get("sessions") or {}
    active = {str(x) for x in (open_sids or ())}
    out: list[dict] = []
    for pid, p in sorted(d["projects"].items()):
        folders = store.folders_of(p)
        by_sig: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
        for f in session_files(folders, homes):
            sid = f.stem
            rec = meta.get(sid) or {}
            if rec.get("hidden") or rec.get("replaced_by"):
                continue
            sig = _first_prompt_sig(f)
            if not sig[1]:
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            by_sig[sig].append({
                "sid": sid, "last": last_said(f), "size": st.st_size, "mtime": st.st_mtime,
                "open": sid in active, "title": str(rec.get("title") or ""),
            })
        for (_uid, ts, text), items in sorted(by_sig.items()):
            if len(items) < 2:
                continue
            items.sort(key=lambda x: (x["open"], x["last"], x["size"], x["mtime"]), reverse=True)
            keep = items[0]["sid"]
            out.append({
                "project": pid, "project_name": p.get("name") or pid, "keep": keep,
                "supersede": [x["sid"] for x in items[1:]],
                "title": _pick_chain_title(items, keep),
                "started": ts, "preview": " ".join(text.split())[:60],
                "open_keep": items[0]["open"],
            })
    return out


def apply_dedup(data_dir: Path, store: Store, foc, plan: list[dict]) -> dict:
    """Безопасно схлопнуть дубли по плану ``dedup_scan``:
    - снимает бэкап ``projects.json``, ``focus.json``, ``focus_people.json``, ``pult.sqlite3``;
    - помечает старые копии ``replaced_by`` + ``hidden=True``, переносит названия/закрепления/фокус/MCP;
    - файлы ``*.jsonl`` на диске НЕ удаляет."""
    if not plan:
        return {"chains": 0, "hidden": 0, "backup": ""}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = Path(data_dir) / "backup" / f"dedup-{stamp}"
    bdir.mkdir(parents=True, exist_ok=True)
    os.chmod(bdir, 0o700)
    for name in (FILE, "focus.json", "focus_people.json", "pult.sqlite3", "chat-mcp.json"):
        src = Path(data_dir) / name
        if src.is_file():
            dst = bdir / name
            shutil.copy2(src, dst)
            os.chmod(dst, 0o600)
    mcp_file = Path(data_dir) / "chat-mcp.json"
    hidden = 0
    for chain in plan:
        keep, pid, title = chain["keep"], chain["project"], chain.get("title") or ""
        for old_sid in chain["supersede"]:
            store.supersede(old_sid, keep, pid, title=title or None)
            if foc is not None:
                foc.adopt_copy(old_sid, keep)
            if (off := chatmcp.get(mcp_file, old_sid)) and not chatmcp.get(mcp_file, keep):
                chatmcp.put(mcp_file, keep, off)
            hidden += 1
    return {"chains": len(plan), "hidden": hidden, "backup": str(bdir)}
