"""«Проекты», закрепление, корзина чатов, название чата; «Проекты» пространства.

Часть класса ``webapp.Panel`` (модульный монолит, docs/MONOLITH-PLAN.md п.3.1): методы перенесены как есть, ``self`` —
тот же ``Panel``. ``EFFORTS``, ``effort_flag`` переехали сюда же — ``webapp`` их реэкспортирует.
"""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

from gas_pult import (
    chat_move,
    chat_trash,
    chatlist,
    chatmcp,
    chatmode,
    claude_trust,
    config,
    gate,
    guest_agents,
    handoff,
    harness,
    hints,
    humanize,
    models,
    place,
    projects,
    reminders,
    repos,
    router,
    space_agy,
    space_projects,
    space_sessions,
    spaces,
    tenants,
    tmux,
    transcripts,
    voicecard,
)
from gas_pult import instructions as instr_store
from gas_pult.space_alt import ALT_AGENTS

EFFORTS = ("auto", "low", "medium", "high", "xhigh", "max")   # /effort <уровень> — Claude Code принимает аргументом


def effort_flag(level: str | None) -> str:
    """Усилие чата — флагом запуска ``--effort`` (Claude Code 2.1.328: low, medium, high, xhigh, max). «auto» и пусто —
    без флага: решает Claude Code. Флаг, а не ``/effort`` после запуска: команда в только что запущенное окно
    терялась (владелец 19.11: «усилия не выбираются»)."""
    return f" --effort {level}" if level in EFFORTS and level != "auto" else ""


HINTS = hints.Hints()


class ProjectsPart:
    """«Проекты», закрепление, корзина чатов, название чата (примесь к ``Panel``)."""

    # ---------- «Проекты» (projects.py, docs/PROJECTS.md) ----------
    PROJECT_SYNC = 30                                   # с: как часто сверять проекты с папками и окнами
    _proj_stamp: tuple = ()                             # отметка projects.json, с которой прочитан self._proj

    def project_data(self, wins: list[dict] | None = None, fresh: bool = False) -> dict:
        """Проекты владельца и участников; сверка с папками и окнами (миграция, досоздание) — не чаще раза в 30 с. Файл
        изменил бот или скрипт — перечитываем сразу: иначе полминуты чат после смены модели из бота был «другим»."""
        stamp = self.projects.stamp()                   # до чтения: запишут посреди — перечитаем в следующий раз
        if fresh or time.time() - self._proj[0] > self.PROJECT_SYNC or not self._proj[1]:
            if wins is None:
                wins = self.tmux.windows()
            d = self.projects.sync(self.pult.projects(), wins, self.pult.state().get("add_dirs"))
            self._proj = (time.time(), d)
        elif stamp != self._proj_stamp:
            self._proj = (self._proj[0], self.projects.read())
        self._proj_stamp = stamp
        return self._proj[1]

    def pi_row(self, w: dict, sid: str) -> dict:
        """Окно Pi/OpenCode/Hermes/Codex/Antigravity: статус хода, модель и контекст — из журнала агента."""
        h = harness.of(w)
        home = self.pult.home_of(w) if getattr(h, "PER_USER", False) else None      # Antigravity: свой вход у каждого
        f = h.journal(w["path"], home=home, sid=sid)
        st, u = h.status(f), h.usage(f)
        busy = st["phase"] in ("started", "working", "thinking")
        return {"status": "busy" if busy else "idle", "usage": u,
                "model": f"{u['provider']}/{u['model']}".strip("/") if u["model"] else getattr(h, "MODEL", ""),
                "context": None if u["used"] is None else max(0, round(100 - u["used"]))}

    def chat_title(self, d: dict, path: str, home, sid: str, h: harness.Harness | None = None) -> str:
        """Название чата окна: своё (``projects.json``) → ``summary`` журнала → первое сообщение человека.
        Журнал — через адаптер агента окна (R13): у Claude Code — ``title_of``, у Pi/OpenCode/Hermes — первое сообщение
        человека из их ленты. Модель или агента меняли — по журналам всех сессий чата: у новой сессии журнала ещё нет, а
        начнётся он с «Продолжай», и чат терял имя (стенд 17.12)."""
        if (own := ((d.get("sessions") or {}).get(sid) or {}).get("title")) if sid else None:
            return str(own)
        h = h or harness.of(None)
        if sid and len(sids := projects.chain(d, sid)) > 1:
            files = [f for s in sids if (f := transcripts.current(path, home, s))]
            first = "" if files and files[0].stem == sids[0] else self.talks.first(sids)
            if t := chatlist.title_over(files, first):
                return t
        f = h.journal(path, home, sid)
        if not f:                                        # журнал стёрли — с чего начинали, знает своя история
            return chatlist.title_over([], self.talks.first([sid])) if sid else ""
        if h.name == harness.DEFAULT:
            return projects.title_of(f)
        first = next((m["text"] for m in h.history(path, 200, home=home, sid=sid)[0]
                      if m.get("role") == "user" and not str(m.get("text") or "").startswith(handoff.MARK)), "")
        return projects.short(transcripts.shown(str(first)))        # без пометки «кто пишет»

    def project_of(self, d: dict, w: dict) -> str:
        """Проект окна: окно пространства — его папка ``home/projects/<имя>`` (``s:<пространство>:<имя>``, GAS-38)."""
        if slug := w.get("space"):
            f = space_projects.folder_of(slug, w.get("path", ""))
            return space_projects.pid_of(slug, f) if f else ""
        return self.projects.of_path(d, w.get("path", "")) or ""

    def claude_homes(self) -> list:
        """Папки Claude Code, где могут лежать журналы сессий проекта: владельца (None) и участников."""
        out: list = [None]
        base = self.cfg.data / "people"
        with contextlib.suppress(OSError):
            out += sorted(x / "claude" for x in base.iterdir() if (x / "claude" / "projects").is_dir())
        return out

    def project_public(self, p: dict, who: str | None = "owner") -> dict:
        """Поля проекта для API (без личных путей: путь — с ``~``). ``pinned`` — закреплён ли у ``who``."""
        at = int(projects.pins_of(self.project_data(), who)[0].get(p["id"]) or 0)
        keys = ("id", "name", "path", "paths", "origin", "created", "profile", "model", "effort", "integrations",
                "repos", "pinned", "archived", "share")
        return {**{k: p.get(k) for k in keys},
                "folder": os.path.basename((p.get("path") or "").rstrip("/")) or ("~" if p.get("path") else ""),
                "no_folder": not p.get("path"),
                "own": who == "owner" or str(p.get("by") or "") == str(who),    # «мой»: создан этим человеком
                "pinned": bool(at), "pinned_at": at, "kept_chats": bool(p.get("kept_chats")),
                "deleted": bool(p.get("deleted_at")), "deleted_at": int(p.get("deleted_at") or 0)}

    def projects_list(self, ss: list[dict], q: str = "", archived: bool = False,
                      who: str | None = "owner") -> list[dict]:
        """Список проектов для главной: счётчики окон (ждут ответа / работают / всего), чатов в журналах, последняя
        активность и название последнего чата. ``ss`` — готовые сессии: статусы не считаем заново."""
        d = self.project_data()
        meta = d.get("sessions") or {}
        homes = self.claude_homes()
        by: dict[str, list[dict]] = {}
        for x in ss:
            if x.get("project"):
                by.setdefault(x["project"], []).append(x)
        q = " ".join(str(q or "").lower().split())
        out = []
        for pid, p in d["projects"].items():
            mine = by.get(pid, [])
            folders = self.projects.folders_of(p)
            if not mine and folders and not any(os.path.isdir(f) for f in folders):
                continue                                  # папку удалили — проект не показываем (запись остаётся)
            is_hidden = bool(p.get("archived")) or bool(p.get("deleted_at"))
            if is_hidden != archived:
                continue
            # один чат — один журнал, последний; скрытые не считаем
            st = projects.stats([fs[-1] for s, fs in chatlist.by_chat(d, sorted(
                projects.session_files(folders, homes), key=chatlist.age)).items()
                if not (meta.get(s) or {}).get("hidden")])
            last = max([st["last"] or 0, *[int(x.get("changed") or 0) for x in mine]]) or None
            lf = st["last_file"]
            win = next((x for x in mine if lf and x.get("sid") == lf.stem), None)
            item = {**self.project_public(p, who),
                    "windows": len(mine),
                    "waiting": sum(x["status"] == "dialog" for x in mine),
                    "busy": sum(x["status"] == "busy" for x in mine),
                    "chats": st["total"], "last": last,
                    "last_title": (str((meta.get(lf.stem) or {}).get("title") or "") or projects.title_of(lf))
                    if lf else "",
                    "last_window": (win or {}).get("name", ""),   # последний чат открыт в окне — его имя (добавлено)
                    "sessions": [x["id"] for x in mine]}
            if q and not any(q in str(v).lower() for v in (item["name"], item["folder"], item["last_title"],
                                                            *[x.get("name", "") for x in mine])):
                continue
            out.append(item)
        # закреплённые — сверху, последний закреплённый первым; остальные — как раньше
        out.sort(key=lambda x: (not x["pinned"], -x["pinned_at"], not x["waiting"], -(x["last"] or 0),
                                x["name"].lower()))
        return out

    def project(self, pid: str) -> dict:
        p = self.project_data()["projects"].get(str(pid or ""))
        if not p:
            raise LookupError("проекта нет — обновите список")
        return p

    def route(self, text: str, uid=None) -> dict:
        """Подсказка модели для первого сообщения нового чата (router.py): только среди готовых профилей."""
        ready = {p["id"] for p in models.public(self.pult.state(), None if uid is None else self.countries(uid))
                 if (not p.get("needs_key") or p.get("key")) and not p.get("not_ready") and not p.get("no_balance")
                 and p.get("allowed") is not False}
        return {"route": router.route(text, ready)}

    def voice_card(self, text: str, tz: str = "", model: bool = True) -> dict:
        """Сказанное → карточка (``voicecard.py``); время — в поясе человека: телефона, иначе брифинга.
        ``model=False`` (человек пространства): только разбор по словам — сказанное не уходит в модель владельца."""
        try:
            now = datetime.now(reminders.zone(tz or reminders.default_tz(self.cfg.data)))
        except (ValueError, LookupError, OSError):
            now = datetime.now().astimezone()
        exe = shutil.which("claude", path=os.pathsep.join((os.path.expanduser("~/.local/bin"),
                                                          os.environ.get("PATH", "")))) if model else None
        run = (lambda q: place.ask(q, self.cfg.data / "place", exe, system=voicecard.SYSTEM)) if exe else None
        return voicecard.make(text, now.replace(tzinfo=None), run)

    def next_hint(self, w: dict) -> str:
        """Подсказка следующего сообщения — одна функция для всех агентов (``hints.py``)."""
        native, h = self.tmux.hint(w["id"]) or "", harness.of(w)
        if native or h.name == harness.DEFAULT:
            return native
        with contextlib.suppress(OSError, ValueError, LookupError, RuntimeError):
            text = h.last_answer(w["path"], self.pult.home_of(w), w.get("sid") or "")
            own = not w.get("space") and not w.get("focus") and guest_agents.own(w, self.cfg.owners)
            exe = shutil.which("claude", path=os.pathsep.join((os.path.expanduser("~/.local/bin"),
                                                              os.environ.get("PATH", "")))) if own else None
            ok = exe and (tmux.free_mb() or hints.LOW_MB) >= hints.LOW_MB
            run = (lambda q: place.ask(q, self.cfg.data / "place", exe, system=hints.SYSTEM)) if ok else None
            return HINTS.get(text, run)
        return ""

    def place(self, text: str, ss: list[dict], uid=None) -> dict:
        """«Одно окно» (place.py): до трёх мест для поручения — проект, открытый чат — и подсказка исполнителя, модели
        и усилия. Только предлагает. Модель спрашиваем, если Claude готов и разрешён в стране владельца."""
        text = " ".join(str(text or "").split())[:place.TEXT_MAX]
        if not text:
            raise ValueError("напишите поручение")
        rows = []
        for p in sorted(self.projects_list(ss), key=lambda x: -(x["last"] or 0)):
            chats = sorted((x for x in ss if x.get("project") == p["id"] and not str(x["id"]).startswith("t:")),
                           key=lambda x: -int(x.get("changed") or 0))
            rows.append({"id": p["id"], "name": p["name"],
                         "about": place.about(projects.untilde(p["path"], self.pult.home)) if p.get("path") else "",
                         "chats": [{"w": x["id"], "title": str(x.get("title") or x.get("name") or "")[:80]}
                                   for x in chats[:place.CHATS_MAX]]})
        ready = {p["id"] for p in models.public(self.pult.state(), None if uid is None else self.countries(uid))
                 if not p.get("not_ready") and p.get("allowed") is not False}
        exe = shutil.which("claude", path=os.pathsep.join((os.path.expanduser("~/.local/bin"),
                                                          os.environ.get("PATH", "")))) if "claude" in ready else None
        run = (lambda q: place.ask(q, self.cfg.data / "place", exe)) if exe else None
        out = place.suggest(text, rows, run)
        r = self.route(text, uid)["route"]
        return {**out, "route": {**r, "effort": place.EFFORT.get(r["type"], "")} if r else None}

    def project_session(self, pid: str, profile: str = "", person: int | None = None, uid=None,
                        model: str = "", mcp_off: list | None = None, effort: str = "",
                        guest: bool | dict = False, allowed_agents: set[str] | None = None,
                        focus_rec: dict | None = None, mode: str = "") -> dict:
        """«Новая сессия в проекте»: ещё одно окно в главной папке проекта, даже если там уже работает чат — у каждого
        свой журнал (``--session-id``). Поставщик и модель — по умолчанию проекта, если не выбраны. ``guest`` —
        открывает человек по ссылке (у тестового профиля — её запись), ``allowed_agents`` — что ссылке открыто."""
        p = self.project(pid)
        if not p.get("path"):
            raise ValueError("у проекта нет папки — привяжите её: «⋯» → «Привязать к папке»")
        path = projects.untilde(p["path"], self.pult.home)
        if not os.path.isdir(path):
            raise ValueError("папки проекта нет на сервере")
        profile = profile or p.get("profile") or ""
        if guest and (no := gate.why(profile, rec=guest if isinstance(guest, dict) else
                                     {"agents": list(allowed_agents or ())})):
            raise ValueError(no)
        if uid is not None:
            self.check(profile, uid)
        out = self.open_in(path, profile, person, uid, model=router.valid_model(model) or p.get("model") or "",
                           mcp_off=chatmcp.norm(mcp_off) if mcp_off else None,
                           effort=effort if effort in EFFORTS else "", guest=guest, focus_rec=focus_rec,
                           mode=chatmode.check(mode) if mode else "")
        return {**out, "project": p["id"]}

    INSTR_MAX = 20000

    def project_new(self, name: str, folder: str = "", instructions: str = "", profile: str = "", model: str = "",
                    person: int | None = None, no_folder: bool = False) -> dict:
        """«Новый проект» (панель чатов → «Проекты» → «+»): папка в первом корне проектов с ``git init`` — как «Новая
        папка» (``Pult.make_folder``), ``CLAUDE.md`` из инструкций, запись в ``projects.json`` с поставщиком и моделью
        по умолчанию. Окно не открываем: чат запустится при первой отправке (``/api/project/session``). Папка уже
        есть — отказ, на диске ничего не трогаем."""
        name = " ".join(str(name or "").split())[:projects.NAME_MAX]
        if not name:
            raise ValueError("назовите проект")
        if no_folder:                                    # проект без папки: id случайный, папку привяжут позже
            if str(instructions or "").strip():
                raise ValueError("инструкции хранятся в папке проекта — сначала привяжите папку")
            if profile and profile not in models.BY_ID:
                raise ValueError("такого поставщика нет")
            pid = self.projects.create_folderless(name, by=person, profile=profile, model=model)
            self._proj = (0.0, {})
            return {"id": pid, "name": name, "folder": "", "path": "", "no_folder": True}
        folder = str(folder or "").strip().lower() or projects.folder_of(name)
        if not projects.FOLDER_OK.match(folder):
            raise ValueError("имя папки: латиница в нижнем регистре, цифры, дефис (2–41 знак), без «/» и «..»")
        if profile and profile not in models.BY_ID:
            raise ValueError("такого поставщика нет")
        if model and model not in self.cfg.models:
            raise ValueError("такой модели нет в настройках (models)")
        instructions = str(instructions or "").strip()
        if len(instructions) > self.INSTR_MAX:
            raise ValueError(f"инструкции длиннее {self.INSTR_MAX} знаков — сократите")
        root = self.pult.module_root()
        try:
            path = self.pult.make_folder(folder)
        except FileExistsError:
            raise ValueError(f"папка «{folder}» уже есть в {projects.tilde(str(root), self.pult.home)} — выберите "
                             "другое название или имя папки") from None
        if instructions:
            (path / "CLAUDE.md").write_text(instructions + "\n", encoding="utf-8")
        claude_trust.ensure(path, self.cfg.roots(),                  # доверенная заранее — без вопроса (25.11)
                            self.pult.claude_dir(person) if person is not None else None)
        pid = self.projects.create(str(path), name, by=person, profile=profile, model=model)
        self._proj = (0.0, {})
        return {"id": pid, "name": name, "folder": path.name, "path": projects.tilde(str(path), self.pult.home)}

    # ---------- «Привязать к папке» / «Отвязать»: id не меняется, чаты не теряются (docs/PROJECT_IDS.md) ----------
    def project_bind(self, pid: str, folder: str = "", create: bool = False, apply: bool = False) -> dict:
        """Предпросмотр (``apply=False``) и привязка проекта к папке: ``folder`` — имя папки в корне проектов; пусто —
        «Отвязать». Прежняя главная папка остаётся в ``paths`` проекта — её чаты по-прежнему в проекте. Папка уже у
        другого проекта — отказ. ``create`` — создать папку (с ``git init``, как при создании проекта)."""
        p = self.project(pid)
        d = self.project_data()
        name = str(folder or "").strip().lower()
        real, exists = "", False
        if name:
            if not projects.FOLDER_OK.match(name):
                raise ValueError("имя папки: латиница в нижнем регистре, цифры, дефис (2–41 знак), без «/» и «..»")
            roots = self.cfg.roots() if self.cfg.project_roots else [Path(self.pult.home) / "projects"]
            found = next((r / name for r in roots if (r / name).is_dir()), None)
            exists = found is not None
            if not exists and not create:
                raise ValueError(f"папки «{name}» нет — выберите существующую или отметьте «создать папку»")
            real = os.path.realpath(found if found else self.pult.module_root() / name)
        other = self.projects.by_path(d, real) if real else None
        conflict = d["projects"][other]["name"] if other not in (None, p["id"]) else ""
        homes = self.claude_homes()
        before = projects.stats(projects.session_files(self.projects.folders_of(p), homes))["total"]
        kept = [x for x in [p.get("path"), *(p.get("paths") or [])] if x and x != projects.tilde(real, self.pult.home)]
        after_folders = ([real] if real else []) + [projects.untilde(x, self.pult.home) for x in kept]
        after = projects.stats(projects.session_files(after_folders, homes))["total"] if after_folders else 0
        out = {"id": p["id"], "name": p["name"], "from": p.get("path") or "",
               "to": projects.tilde(real, self.pult.home) if real else "", "create": bool(real and not exists),
               "conflict": conflict, "chats_before": before, "chats_after": after, "chats_lost": max(0, before - after),
               "kept_folders": kept, "applied": False}
        if not apply:
            return out
        if conflict:
            raise ValueError(f"эта папка уже у проекта «{conflict}» — проекты не сливаются")
        if real and not exists:
            self.pult.make_folder(name)
        self.projects.set_folder(p["id"], real)
        self._proj = (0.0, {})
        return {**out, "applied": True}

    def own_project(self, pid: str, person: int | None = None) -> dict:
        """Проект ``pid``; не владельцу — только свой: создан этим человеком (``by`` в projects.json). Чужой, владельца
        (``by`` пусто — все прежние) и несуществующий отвечают одинаково: «проекта нет»."""
        p = self.project(pid)
        if person is not None and str(p.get("by") or "") != str(person):
            raise LookupError("проекта нет — обновите список")
        return p

    def project_update(self, pid: str, name=None, archived=None, deleted=None, kept=None,
                       person: int | None = None) -> dict:
        """Меню проекта «⋯» (GAS-24 + Корзина v2): название, архив и мягкое удаление — только в ``projects.json``.
        ``person`` — не владелец: только название своего проекта; архив и удаление — владельцу."""
        p = self.own_project(pid, person)
        if person is not None and (archived is not None or deleted is not None or kept is not None):
            raise ValueError("архив и удаление проекта — у владельца")
        if name is not None:
            name = " ".join(str(name).split())[:projects.TITLE_MAX]
            if not name:
                raise ValueError("название пустое")
        rec = self.projects.set_project(
            p["id"],
            name=name,
            archived=None if archived is None else bool(archived),
            deleted=None if deleted is None else bool(deleted),
            kept=kept,
        )
        self._proj = (0.0, {})
        back = self.project_restore_chats(p["id"]) if deleted is False else 0   # вернули проект — и его чаты из корзины
        return {"id": p["id"], "name": rec.get("name"), "archived": bool(rec.get("archived")),
                "deleted": bool(rec.get("deleted_at")), **({"chats_restored": back} if back else {})}

    ABOUT_MAX = 2000

    # ---------- «Инструкции»: описание и файлы-контекст по уровням (instr_store.py; уровень проекта — здесь) ----------
    def instr_project(self, pid: str, person: int | None = None) -> tuple[dict, Path | None]:
        p = self.own_project(pid, person)
        root = Path(projects.untilde(p["path"], self.pult.home)) if p.get("path") else None
        return p, root if root and root.is_dir() else None

    def instr_apply(self, p: dict, root: Path | None) -> list[str]:
        """Собрать инструкции проекта и положить блоком в ``CLAUDE.md`` и ``GEMINI.md`` его папки: Claude Code и
        Antigravity прочтут их при запуске чата. Описание проекта — сам ``CLAUDE.md`` (в ``GEMINI.md`` копируется)."""
        if root is None:
            return []
        data = self.cfg.data
        own = ""
        with contextlib.suppress(OSError):
            own = instr_store.split_own((root / "CLAUDE.md").read_text(encoding="utf-8", errors="replace"))
        blocks = {"CLAUDE.md": instr_store.compose(data, [("project", p["id"])], project_text=""),
                  "GEMINI.md": instr_store.compose(data, [("project", p["id"])], project_text=own)}
        return instr_store.apply_folder(root, blocks)

    def instr_get(self, level: str, pid: str, person: int | None = None) -> dict:
        if level != "project":
            raise ValueError("пока доступны инструкции проекта")
        p, root = self.instr_project(pid, person)
        return {**instr_store.get(self.cfg.data, "project", p["id"]), "level": "project", "id": p["id"],
                "has_folder": root is not None, "limits": {"files": instr_store.FILES_MAX,
                                                           "file_mb": instr_store.FILE_RAW // 1048576}}

    def instr_file_add(self, level: str, pid: str, name: str, raw: bytes, person: int | None = None) -> dict:
        if level != "project":
            raise ValueError("пока доступны инструкции проекта")
        p, root = self.instr_project(pid, person)
        rec = instr_store.add_file(self.cfg.data, "project", p["id"], name, raw)
        return {"file": rec, "applied": self.instr_apply(p, root), **self.instr_get(level, pid, person)}

    def instr_file_remove(self, level: str, pid: str, fid: str, person: int | None = None) -> dict:
        if level != "project":
            raise ValueError("пока доступны инструкции проекта")
        p, root = self.instr_project(pid, person)
        instr_store.remove_file(self.cfg.data, "project", p["id"], fid)
        return {"applied": self.instr_apply(p, root), **self.instr_get(level, pid, person)}

    def project_about(self, pid: str, about=None, instructions=None, person: int | None = None) -> dict:
        """«О проекте и инструкции» после создания: описание — в ``projects.json`` (``about``), инструкции — в
        ``CLAUDE.md`` главной папки. Прежний ``CLAUDE.md`` перед заменой — копией в
        ``<данные>/backups/project-instructions`` (откат — вернуть файл оттуда).
        Пустые инструкции — файл не стираем, а очищаем. ``person`` — не владелец: только свой проект."""
        p = self.own_project(pid, person)
        root = Path(projects.untilde(p["path"], self.pult.home)) if p.get("path") else None
        if about is not None:
            about = str(about).strip()
            if len(about) > self.ABOUT_MAX:
                raise ValueError(f"описание длиннее {self.ABOUT_MAX} знаков — сократите")
        saved = False
        if instructions is not None and root is None:
            raise ValueError("у проекта нет папки на диске — инструкции сохранить некуда: привяжите папку")
        if instructions is not None:
            text = str(instructions).replace("\r\n", "\n").strip()
            if len(text) > self.INSTR_MAX:
                raise ValueError(f"инструкции длиннее {self.INSTR_MAX} знаков — сократите")
            f = root / "CLAUDE.md"
            old = ""
            with contextlib.suppress(OSError):
                old = f.read_text(encoding="utf-8", errors="replace")
            new = text + "\n" if text else ""
            if new != old:
                if root is None or not root.is_dir():
                    raise ValueError("у проекта нет папки на диске — инструкции сохранить некуда: привяжите папку")
                if old.strip():
                    bak = self.cfg.data / "backups" / "project-instructions" / p["id"]
                    bak.mkdir(parents=True, exist_ok=True, mode=0o700)
                    config.write_private(bak / f"{time.strftime('%Y%m%d-%H%M%S')}.md", old)
                tmp = f.with_name(f".CLAUDE.md.{os.getpid()}.part")
                tmp.write_text(new, encoding="utf-8")
                os.replace(tmp, f)
                saved = True
        if about is not None:
            self.projects.set_project(p["id"], about=about)
        self._proj = (0.0, {})
        if saved:                                       # CLAUDE.md изменился — копия описания в GEMINI.md тоже
            with contextlib.suppress(OSError):
                self.instr_apply(p, root)
        return {"id": p["id"], "saved": saved or about is not None}

    # ---------- «Закрепить» проект, сессию и чат — свои у каждого человека (projects.json → pins[кто]) ----------
    def pin_key(self, w: dict, sid: str = "") -> str:
        """Ключ закрепления окна: id сессии Claude Code (переживает перезапуск с продолжением и «Продолжить»);
        старое окно без метки — его папка."""
        if sid := transcripts.valid_sid(sid or w.get("sid")):
            return "sid:" + sid
        return "path:" + projects.tilde(os.path.realpath(w.get("path") or ""), self.pult.home)

    def pinned_of(self, d: dict, w: dict, sid: str = "", who: str | None = "owner") -> int:
        return int(projects.pins_of(d, who)[1].get(self.pin_key(w, sid)) or 0)

    def pin(self, who: str, on: bool, project: str = "", wid: str = "", pid: str = "", sid: str = "") -> dict:
        """«Закрепить» / «Открепить»: проект (``project``), окно сессии (``wid``) или завершённый чат (``pid`` +
        ``sid``). Свои у каждого человека (``who``); хранится на сервере — одинаково на телефоне и в браузере."""
        if str(project or pid).startswith("s:"):
            raise ValueError("закрепить проект или чат проекта пространства пока нельзя — закрепляется открытый чат")
        if project:
            self.project(project)
            ts = self.projects.set_pin(who, on, pid=project)
        elif wid:
            # окно владельца или своего пространства (0015: один адрес): ``tmux.window`` видит человеку только своё —
            # тестировщику его пространство, владельцу окна всех (``all_spaces``); закрепление хранится у человека
            with self.tmux.all_spaces() if who == "owner" else contextlib.nullcontext():
                w = self.tmux.window(wid)
            if not w or not (harness.is_agent(w) or w.get("stopped")):
                raise LookupError("окна уже нет")
            ts = self.projects.set_pin(who, on, key=self.pin_key(w))
        else:
            ts = self.projects.set_pin(who, on, key="sid:" + self.closed_chat(self.project(pid), sid).sid)
        self._proj = (0.0, {})
        return {"pinned": ts}

    def project_files(self, p: dict, person: int | None = None, member_only: bool = False) -> list[Path]:
        homes = [self.my_claude(person)] if member_only and person is not None else self.claude_homes()
        return projects.session_files(self.projects.folders_of(p), homes)

    def open_sids(self, p: dict) -> tuple[dict, set]:
        """Окна проекта: id сессии → окно; журналы окон без метки (последний журнал их папки) — тоже заняты."""
        d = self.project_data()
        by_sid, legacy = {}, set()
        for w in self.tmux.windows():
            if w.get("space") or not (harness.is_agent(w) or w.get("mark")):
                continue
            if self.projects.of_path(d, w.get("path", "")) != p["id"]:
                continue
            if sid := str(w.get("prev") or "") or transcripts.valid_sid(w.get("sid")):
                by_sid[sid] = w                          # prev — у нового агента своей сессии ещё нет, чат прежний
            elif f := harness.of(w).journal(w["path"], self.pult.home_of(w)):     # R13: журнал — у агента окна
                legacy.add(str(f))
        return by_sid, legacy

    def keep_days(self) -> int:
        """Сколько дней Claude Code хранит журналы (``cleanupPeriodDays`` владельца, по умолчанию 30). Только читаем."""
        with contextlib.suppress(OSError, ValueError, TypeError):
            v = json.loads((Path.home() / ".claude" / "settings.json").read_text()).get("cleanupPeriodDays")
            if isinstance(v, int) and v > 0:
                return v
        return 30

    def my_claude(self, person: int | None) -> Path:
        """Папка Claude Code того, кто спрашивает (не создаётся): владелец — ``~/.claude``."""
        if person is None:
            return transcripts.CLAUDE_PROJECTS.parent
        return self.cfg.data / "people" / str(person) / "claude"

    def set_title(self, w: dict, title) -> dict:
        """Своё название чата окна (GAS-13 п.3; фокус-пользователь 19.11: «мне нужно переименовать вторую часть»):
        хранится в ``projects.json`` по id разговора, автоматика его не перетирает; пустое — снова авто (summary
        журнала). Имя окна tmux не меняется."""
        h = harness.of(w)
        raw_sid = self.follow_sid(w, self.tmux.windows(), self.pult.home_of(w))
        if h.name in harness.JOURNAL_ONLY:
            sid = raw_sid if raw_sid and 2 <= len(raw_sid) <= 128 and "/" not in raw_sid and ".." not in raw_sid else ""
        else:
            sid = transcripts.valid_sid(raw_sid)
        if not sid:
            raise ValueError("у этой сессии ещё нет разговора — напишите первое сообщение, потом переименуйте")
        title = " ".join(str(title or "").split())[:projects.TITLE_MAX]
        pd = self.project_data()
        self.projects.set_chat(sid, self.project_of(pd, w), title=title)
        self._proj = (0.0, {})
        return {"title": title or self.chat_title(self.project_data(fresh=True), w["path"], self.pult.home_of(w), sid,
                                                  h),
                "own": bool(title)}

    def sid_owner(self, sid, skip: str = "", wins: list[dict] | None = None, running: bool = False) -> dict | None:
        """Другое окно (не ``skip``), где этот разговор: id у живого процесса Claude или метка остановленного окна.
        ``running`` — только окна, где Claude сейчас работает. Два процесса на один журнал пишут вперемешку: ответы
        одного окна видны в другом (#178) — поэтому второй раз один разговор не запускаем и журнал не уносим."""
        sid = transcripts.valid_sid(sid)
        if not sid:
            return None
        for x in self.tmux.windows() if wins is None else wins:
            if x["id"] == skip or x.get("space") or transcripts.valid_sid(x.get("sid")) != sid:
                continue
            if harness.is_agent(x) or (x.get("stopped") and not running):
                return x
        return None

    def busy_sid(self, sid, skip: str = ""):
        """Разговор уже идёт в другом окне — понятный отказ вместо второго процесса на тот же журнал."""
        if o := self.sid_owner(sid, skip, running=True):
            raise ValueError(f"этот разговор уже открыт в окне «{o['name']}» — откройте его там; второй запуск "
                             "смешал бы ответы двух окон")

    # ---------- «Удалить» сессию или чат: окно закрыто, журнал — в корзину пульта (chat_trash.py) ----------
    def session_window(self, wid: str) -> dict:
        """Окно сессии пульта для «Завершить»/«Удалить»: с Claude или остановленное (Claude вышел, осталась
        оболочка). Остальные окна tmux владельца (просто терминалы) не трогаем."""
        w = self.tmux.window(str(wid or ""))
        if not w or not (harness.is_agent(w) or w.get("stopped")):
            raise LookupError("окна уже нет")
        return w

    def window_journal(self, w: dict) -> Path | None:
        """Журнал окна: по метке ``@gas_pult_sid``; старое окно без метки — последний журнал папки, но только если
        других окон Claude в этой папке нет (иначе можно унести чужой разговор)."""
        home, h = self.pult.home_of(w), harness.of(w)          # R13: журнал — у агента окна (Pi, OpenCode, Hermes)
        if sid := transcripts.valid_sid(w.get("sid")):
            return h.journal(w["path"], home, sid)
        real = os.path.realpath(w["path"])
        if any(x["id"] != w["id"] and (harness.is_agent(x) or x.get("stopped"))
               and os.path.realpath(x.get("path", "")) == real for x in self.tmux.windows()):
            return None
        return h.journal(w["path"], home)

    # ---------- «Перенести в проект…»: чат продолжается в папке другого проекта (chat_move.py) ----------
    MOVE_SPACE = ("В пространстве перенос чата пока недоступен: журналы чатов там пишет только пользователь "
                  "пространства, а пульт может лишь открывать окна. Начните новый чат в нужном проекте.")

    @property
    def moves(self) -> chat_move.Pending:
        return chat_move.Pending(self.cfg.data / chat_move.FILE)

    def chat_move(self, wid: str, pid: str, uid=None, defer: bool = True) -> dict:
        """«Перенести в проект…» окна ``wid`` в проект ``pid``. Идёт ход — не прерываем: ``defer`` — перенос встаёт
        в очередь (``move_tick`` сделает его, когда окно освободится), иначе — отказ «чат занят» (CLI ждёт сам)."""
        w, p, f = self.move_check(wid, pid)
        if self.turn_busy(w):
            if not defer:
                raise chat_move.Busy("чат сейчас отвечает — перенесу, когда закончит")
            self.moves.add(w["id"], p["id"], "" if uid is None else str(uid))
            self.events.event("chat_move", w=w["id"], project=p["id"], state="pending")
            return {"pending": True, "id": w["id"], "project": p["id"], "project_name": p["name"],
                    "text": "Перенесу, как только закончит"}
        return self.move_now(w, p, f, uid)

    def move_check(self, wid: str, pid: str) -> tuple[dict, dict, Path]:
        """Окно, проект и журнал для переноса — или понятный отказ до любых изменений."""
        w = self.session_window(wid)
        if w.get("space"):
            raise ValueError(self.MOVE_SPACE)
        if (w.get("mark") in harness.JOURNAL_ONLY) or harness.of(w).name != harness.DEFAULT:
            raise ValueError("переносить можно только чаты Claude Code — у этого агента журнал в другом месте")
        p = self.project(pid)
        if p.get("space"):
            raise ValueError(self.MOVE_SPACE)
        if not p.get("path"):
            raise ValueError("у проекта нет папки — привяжите её: «⋯» → «Привязать к папке»")
        folder = os.path.realpath(projects.untilde(p["path"], self.pult.home))
        if not os.path.isdir(folder):
            raise LookupError("папки проекта нет — обновите список")
        if folder == os.path.realpath(w["path"]):
            raise ValueError("чат уже в этом проекте")
        sid = transcripts.valid_sid(self.follow_sid(w, self.tmux.windows(), self.pult.home_of(w)))
        if not sid:
            raise ValueError("у чата ещё нет разговора — напишите первое сообщение, потом переносите")
        w["sid"] = sid
        f = self.window_journal(w)
        if not f or not f.is_file():
            raise LookupError("журнала чата ещё нет — напишите первое сообщение, потом переносите")
        if o := self.sid_owner(sid, w["id"]):
            raise ValueError(f"этот разговор открыт ещё и в окне «{o['name']}» — закройте его, потом переносите")
        return w, p, f

    def turn_busy(self, w: dict) -> bool:
        """Идёт ход — тем же признаком, что строка статуса панели (``Pult.activity``). Остановленное окно — свободно."""
        if w.get("stopped"):
            return False
        try:
            return chat_move.busy(self.pult.activity(w))
        except (OSError, RuntimeError, LookupError):
            return False

    def move_now(self, w: dict, p: dict, f: Path, uid=None) -> dict:
        """Перенос: окно закрыть, журнал скопировать в папку журналов новой папки, окно открыть там с ``--resume``
        (модель, поставщик, усилие — как у перезапуска), старый журнал — в корзину чатов, название и закрепление —
        за чатом (они по id разговора)."""
        folder = os.path.realpath(projects.untilde(p["path"], self.pult.home))
        home, sid = self.pult.home_of(w), f.stem
        d = self.project_data(fresh=True)
        old_pid = self.project_of(d, w) or ""
        title = str(((d.get("sessions") or {}).get(sid) or {}).get("title") or "")
        copied: list[Path] = []

        def closed():                                   # Claude вышел и дописал журнал — теперь копируем
            copied.append(chat_move.copy_journal(f, transcripts.project_dir(folder, home)))

        base = os.path.basename(folder) if folder != os.path.realpath(self.pult.home) else "home"
        out = self.restart(w, w.get("profile") or w.get("mark") or "claude", True, uid, path=folder,
                           wname=self.free_wname(base), closed=closed)
        if out.get("failed"):
            self.events.event("chat_move", w=w["id"], to=out["id"], project=p["id"], state="failed")
            raise chat_move.Failed(f"не перенёс: {out['failed']} — чат продолжается на прежнем месте", out["id"])
        trash = None
        with contextlib.suppress(OSError, LookupError):
            trash = chat_trash.put(self.cfg.data, f, (title or projects.title_of(copied[0]) or w.get("name", ""))
                                   + f" (до переноса в «{p['name']}»)", old_pid)
        self.projects.set_chat(sid, p["id"], hidden=False)
        self.focus_follow(w, out["id"], sid, p["id"])
        self._proj = (0.0, {})
        self.events.event("chat_move", w=w["id"], to=out["id"], project=p["id"], src=old_pid, state="done")
        print(f"перенос чата: окно {w['id']} → {out['id']}, проект {old_pid or '—'} → {p['id']}", flush=True)
        return {"id": out["id"], "sid": sid, "project": p["id"], "project_name": p["name"], "moved": True,
                "trash": trash, **{k: out[k] for k in ("model", "draft") if out.get(k)}}

    def move_tick(self, now: float | None = None) -> list[str]:
        """Из фонового цикла панели: отложенные переносы, чьё окно освободилось. Окна нет или ждёт дольше
        ``PENDING_TTL`` — запись убираем. Возвращает id новых окон."""
        now = time.time() if now is None else now
        done = []
        for wid, rec in self.moves.read().items():
            w = self.tmux.window(wid)
            if not w or now - int(rec.get("at") or 0) > chat_move.PENDING_TTL:
                self.moves.take(wid)
                continue
            if self.turn_busy(w):
                continue
            if self.moves.take(wid) is None:            # уже забрал другой (CLI с --wait или второй цикл)
                continue
            try:
                ww, p, f = self.move_check(wid, rec.get("project", ""))
                by = rec.get("by")
                done.append(self.move_now(ww, p, f, int(by) if str(by or "").isdigit() else None)["id"])
            except (ValueError, LookupError, OSError, RuntimeError) as e:
                print(f"перенос чата {wid}: {e}", flush=True)
        return done

    def move_pending(self, wid: str) -> dict | None:
        """Ждёт ли окно переноса — для «⋯» чата (показать «Перенесу, как только закончит»)."""
        rec = self.moves.get(wid)
        if not rec:
            return None
        p = self.project_data().get("projects", {}).get(rec.get("project"))
        return {"project": rec.get("project"), "project_name": (p or {}).get("name", "")}

    def move_api(self, b: dict, uid=None, person: int | None = None) -> dict:
        """``/api/chat/move``: ``{w, project}`` — перенести; ``{w, cancel: true}`` — отменить отложенный перенос.
        Не удалось после закрытия окна — ответ с ``failed`` и id окна на прежнем месте (панель откроет его)."""
        wid = str(b.get("w") or "")
        if person is not None and str(self.session_window(wid).get("by") or "") != str(person):
            raise LookupError("окна уже нет")                # не владелец: только свой чат; чужого для него нет
        if b.get("cancel") is True:
            self.session_window(wid)
            return {"cancelled": self.moves.take(wid) is not None}
        try:
            return self.chat_move(wid, str(b.get("project") or ""), uid)
        except chat_move.Failed as e:
            return {"failed": str(e), "id": e.wid}

    INSTR_MAX = 20000                                   # знаков CLAUDE.md в ответе: больше — обрезаем с пометкой
    FILES_MAX = 200

    def project_info(self, pid: str, who: str | None = "owner") -> dict:
        """Проект: настройки, инструкции (``CLAUDE.md`` главной папки), файлы проекта, окна."""
        d = self.project_data()
        p = d["projects"].get(str(pid or ""))
        if not p:
            raise LookupError("проекта нет — обновите список")
        root = Path(projects.untilde(p["path"], self.pult.home)) if p.get("path") else None
        text, cut = "", False
        with contextlib.suppress(OSError, TypeError):
            raw = (root / "CLAUDE.md").read_text(encoding="utf-8", errors="replace")
            text, cut = raw[:self.INSTR_MAX], len(raw) > self.INSTR_MAX
        files = []
        fdir = root / (p.get("files") or "files") if root else None
        with contextlib.suppress(OSError, AttributeError):
            for f in sorted(fdir.iterdir(), key=lambda x: x.name.lower()):
                if f.is_file() and not f.name.startswith("."):
                    st = f.stat()
                    files.append({"name": f.name, "size": st.st_size, "mtime": int(st.st_mtime)})
                if len(files) >= self.FILES_MAX:
                    break
        homes = self.claude_homes()
        st = projects.stats(projects.session_files(self.projects.folders_of(p), homes))
        wins = [w["id"] for w in self.tmux.windows() if not w.get("space") and (harness.is_agent(w) or
                                                                               w.get("mark"))
                and self.projects.of_path(d, w.get("path", "")) == p["id"]]
        return {**self.project_public(p, who), "instructions": text, "instructions_cut": cut,
                "has_instructions": bool(text), "about": str(p.get("about") or ""), "files": files,
                "files_dir": p.get("files") or "files",
                "chats": st["total"], "last": st["last"], "windows": wins}

    # ---------- «Проекты» пространства (GAS-38 п.1, space_projects.py): папки home/projects/<имя> ----------
    def sp_windows(self, slug: str) -> list[dict]:
        """Окна пространства — и владельцу, и тестировщику (без ограничения запроса)."""
        return self.tmux.space(slug).windows()

    def space_projects_list(self, slug: str, ss: list[dict], q: str = "") -> list[dict]:
        """Проекты пространства для главной — в тех же полях, что ``projects_list`` у владельца. ``ss`` — готовые
        сессии (свои окна пространства уже с полем ``project``)."""
        if not tenants.enabled():
            return []
        title = (tenants.load(slug) or {}).get("title") or slug
        root = space_sessions.projects(slug)
        q = " ".join(str(q or "").lower().split())
        out = []
        for row in space_projects.listing(slug):
            pid = space_projects.pid_of(slug, row["folder"])
            mine = [x for x in ss if x.get("project") == pid]
            st = space_projects.stats(slug, root / row["folder"])
            lf = st["last_file"]
            win = next((x for x in mine if lf and x.get("sid") == lf.stem), None)
            item = {**space_projects.public(slug, row["folder"], title),
                    "windows": len(mine), "waiting": sum(x["status"] == "dialog" for x in mine),
                    "busy": sum(x["status"] == "busy" for x in mine), "chats": st["total"],
                    "last": max([st["last"] or 0, row["changed"], *[int(x.get("changed") or 0) for x in mine]]) or None,
                    "last_title": projects.title_of(lf) if lf else "", "last_window": (win or {}).get("name", ""),
                    "sessions": [x["id"] for x in mine]}
            if q and not any(q in str(v).lower() for v in (item["name"], item["last_title"],
                                                            *[x.get("name", "") for x in mine])):
                continue
            out.append(item)
        out.sort(key=lambda x: (not x["waiting"], -(x["last"] or 0), x["name"].lower()))
        return out

    def owner_space_projects(self, ss: list[dict]) -> list[dict]:
        """Владельцу и админу — проекты всех готовых пространств (группа «Пространства»). Сбой одного пространства
        (tmux, диск) не мешает остальным."""
        out, slugs = [], getattr(self.tmux, "_slugs", None)      # готовые пространства (spaces.Routed)
        for slug in slugs() if slugs else []:
            try:
                out += [{**x, "name": f"{x['space_title']} · {x['name']}"}   # чьё пространство — в названии
                        for x in self.space_projects_list(slug, ss)]
            except (RuntimeError, OSError, ValueError) as e:
                print(f"пространство {slug}: проекты не прочитались: {e}", file=sys.stderr, flush=True)
        return out

    def space_project_info(self, pid: str, allowed: str | None) -> dict:
        slug, folder, path = space_projects.parse(pid, allowed)
        if folder not in {x["folder"] for x in space_projects.listing(slug)}:
            raise LookupError(space_projects.NOT_FOUND)
        text = space_projects.instructions(slug, path)
        st = space_projects.stats(slug, path)
        wins = [w["id"] for w in self.sp_windows(slug) if space_projects.folder_of(slug, w.get("path", "")) == folder
                and (harness.is_agent(w) or w.get("mark"))]
        title = (tenants.load(slug) or {}).get("title") or slug
        return {**space_projects.public(slug, folder, title), "instructions": text[:self.INSTR_MAX],
                "instructions_cut": len(text) > self.INSTR_MAX, "has_instructions": bool(text), "files": [],
                "files_dir": "", "chats": st["total"], "last": st["last"], "windows": wins}

    def space_project_chats(self, pid: str, allowed: str | None, q: str = "", before: float | None = None) -> dict:
        """Завершённые чаты проекта пространства — как ``project_chats``: журналы без окна, новые сверху, страницами."""
        slug, folder, path = space_projects.parse(pid, allowed)
        if folder not in {x["folder"] for x in space_projects.listing(slug)}:
            raise LookupError(space_projects.NOT_FOUND)
        by_sid, legacy = space_projects.open_sids(slug, path, self.sp_windows(slug))
        files = []
        for f in space_projects.chat_files(slug, path):
            with contextlib.suppress(OSError):
                if f.stem not in by_sid and str(f) not in legacy:
                    files.append((projects.last_said(f), f.stat().st_mtime, f))
        files.sort(key=lambda x: (-x[0], -x[1]))
        q = " ".join(str(q or "").lower().split())
        out, scanned, t0, cut = [], 0, time.time(), False
        for at, mt, f in files:
            if before is not None and (at or int(mt)) >= before:
                continue
            title = projects.title_of(f)
            if not title:
                continue
            if q and q not in title.lower():
                if scanned >= self.SEARCH_FILES or time.time() - t0 > self.SEARCH_SECS:
                    cut = True
                    continue
                scanned += 1
                if not projects.contains(f, q):
                    continue
            out.append({"sid": f.stem, "title": title, "mtime": int(mt), "msgs": projects.prompts(f), "mine": True,
                        "pinned": 0, "last": at or int(mt)})
            if len(out) >= self.CHATS_PAGE:
                break
        more = bool(out) and len(out) >= self.CHATS_PAGE
        return {"chats": out, "more": more, "before": out[-1]["last"] if more else None, "cut": cut,
                "keep_days": self.keep_days(), "active": len(by_sid) + len(legacy)}

    def space_project_history(self, pid: str, allowed: str | None, sid: str, before: int | None = None) -> dict:
        slug, _folder, path = space_projects.parse(pid, allowed)
        f = space_projects.chat_file(slug, path, sid)
        items, more = transcripts.history("", 30, before, file=f)
        humanize.mark_errors(items, raw=False)   # ошибка — простыми словами; пространство — не владелец (17.12)
        return {"items": items, "more": more, "title": projects.title_of(f), "sid": f.stem}

    def space_project_open(self, slug: str, folder: str, path: Path, args: str, sid: str, uid=None,
                           profile: str = "") -> str:
        """Окно пространства в папке проекта; метка разговора — чтобы чат знал свой журнал. Поставщик — открытый
        человеку ``uid`` («Люди» → «Поставщики», ``space_profile``)."""
        if folder not in {x["folder"] for x in space_projects.listing(slug, fresh=True)}:
            raise LookupError(space_projects.NOT_FOUND)
        prof = profile or (self.space_profile(slug, uid) if uid is not None else "")
        if prof in ALT_AGENTS:                           # открыт только Gemini или Codex: его окно, новый разговор
            raw = ALT_AGENTS[prof].new_window(slug, folder, str(path))
            self.space_claude_check(slug, raw)
            return raw
        args = (repos.flags(self.pult.state(), str(path)) + " " + args).strip()   # подключённые репозитории
        raw = tenants.new_window(slug, folder, str(path), args=args, **({"profile": prof} if prof else {}))
        with contextlib.suppress(RuntimeError, OSError):
            tenants.tmux_of(slug).set_sid(raw, sid)
        self.space_claude_check(slug, raw)
        return raw

    def space_project_session(self, pid: str, allowed: str | None, effort: str = "", uid=None,
                              focus_rec: dict | None = None, profile: str = "", model: str = "",
                              mode: str = "") -> dict:
        """«Новый чат в проекте»: ещё одно окно пространства в ЭТОЙ папке, свой журнал (``--session-id``)."""
        if not tenants.enabled():
            raise ValueError("демо-пространство ещё не готово — владелец пульта включит его")
        slug, folder, path = space_projects.parse(pid, allowed)
        self._verify_paid_launch(self._space_profile(slug), uid, focus_rec=focus_rec, tenant_slug=slug)
        pick, model = self.space_pick(slug, uid, profile, model)  # из профилей пространства
        prof = pick or (self.space_profile(slug, uid) if uid is not None else "")
        mode = chatmode.require("antigravity" if prof == space_agy.MARK else prof, mode) if mode else ""
        sid = str(uuid.uuid4())
        if mode != "normal" and mode:                    # режим — до запуска: tenants.with_mode читает его по sid
            self.projects.set_mode(sid, mode)
        self.projects.set_owner(sid, uid)                # чей чат — по нему берутся личные сведения (PR2b)
        flag = f" --model {shlex.quote(model)}" if model else ""
        args = f"--session-id {sid}{effort_flag(effort)}{flag}"
        raw = self.space_project_open(slug, folder, path, args, sid, uid=uid, profile=pick)
        return {"id": spaces.wid_of(slug, raw), "sid": sid, "project": pid}

    def space_project_resume(self, pid: str, allowed: str | None, sid: str, uid=None,
                             focus_rec: dict | None = None) -> dict:
        """«Продолжить» завершённый чат проекта пространства (``--resume``); уже открыт — его окно."""
        slug, folder, path = space_projects.parse(pid, allowed)
        f = space_projects.chat_file(slug, path, sid)
        by_sid, legacy = space_projects.open_sids(slug, path, self.sp_windows(slug))
        if w := by_sid.get(f.stem):
            return {"id": w["id"], "existing": True, "sid": f.stem}
        if str(f) in legacy:
            raise ValueError("этот чат уже открыт — откройте его в списке активных")
        self._verify_paid_launch(self._space_profile(slug), uid, focus_rec=focus_rec, tenant_slug=slug)
        raw = self.space_project_open(slug, folder, path, f"--resume {f.stem}", f.stem, uid=uid)
        return {"id": spaces.wid_of(slug, raw), "sid": f.stem, "project": pid}

    def space_project_new(self, slug: str, name: str, instructions: str = "") -> dict:
        """«Новый проект» тестировщика: папка ``home/projects/<название>``; чат — при первой отправке."""
        if not tenants.enabled():
            raise ValueError("демо-пространство ещё не готово — владелец пульта включит его")
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("назовите проект")
        path = space_projects.create(slug, name, instructions)
        return {"id": space_projects.pid_of(slug, path.name), "name": path.name, "folder": path.name,
                "path": "projects/" + path.name}
