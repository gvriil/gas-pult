"""Маршруты области «Проекты и чаты» (MONOLITH-PLAN §3.2, шаг 7): «Проекты» (docs/PROJECTS.md), завершённые чаты и
их переписка, «Новая сессия в проекте» и «Продолжить», корзина чатов, «Новый проект», интеграции посреди чата.

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``, ``build`` — версия страницы (``H.build``). Граница пространств — внутри функций, как в цепочке:
проект пространства (GAS-38) — через ``self.sp``/``self.space()`` (человеку пространства — только его пространство;
две ветки одного пути — одна функция, ``if path == P and X`` → ``if X``; общая ветка проекта пространства
``/api/project/session|resume`` — по своей части в каждой из двух функций). Права (``access.py``: ``SPACE_OK``,
``OWNER_ONLY``, ``ADMIN_OK``, ``BUDGET_PATHS``; ссылка на проект — ``FOCUS_PROJ_*``; через ``/api/v1`` — группа
«sessions»: ``/api/project*``, ``/api/projects``) проверены до вызова — ``H.permit``, ``H.focus_call`` или
``H.v1_call``. ``/api/chat/mcp`` — ``POST_W``: окно ``w`` из тела ищет ``H.post`` до вызова (ветка шла после
``w = self.win(b.get("w"))``). Таблицы и подписи — ``routes/__init__.py``.
"""

import base64
import contextlib
import os
import re
import subprocess
import time

from gas_pult import (
    chatmode,
    ctxsnap,
    fallback,
    focus,
    instr_space,
    msgpin,
    mytasks,
    projects,
    space_projects,
    spaces,
    tracks,
    transcripts,
)


def tasks_info(self, panel, role: str):
    """Счётчики «Задач» для шапки. Владелец — общий список (+ ``trk_red``, T418); участник и админ — свой личный
    (T550, ``mytasks``); наблюдатель и прочие — ``None``. Не словарь (заглушки тестов) — как есть."""
    if role == "owner":
        n = panel.tasks.open_count()
        return {**n, "trk_red": tracks.red_count()} if isinstance(n, dict) else n
    if role in ("admin", "member") and not self.space():
        with contextlib.suppress(PermissionError):
            return mytasks.book(panel.cfg.data, self.terms_uid()).open_count()
    return None


def list_sig(self, role: str = ""):
    """Отпечаток состава для ``respcache``: окна основной сессии tmux и файлы данных пульта. Меняется состав — ответ
    считается заново сразу, не ждёт срока. Окна пространств сюда не входят: их обход стоит ≈0,3 с, как сам расчёт
    списка (замер боя T165 после #718), и кэш бы не работал; их изменения видны не позже ``stale``."""
    panel = self.panel
    wins = tuple((w["id"], w.get("name", ""), w.get("path", ""), w.get("cmd", "")) for w in panel.tmux.windows())
    files = []
    with contextlib.suppress(OSError), os.scandir(panel.cfg.data) as it:
        files = sorted((e.name, e.stat().st_mtime_ns) for e in it if e.name.endswith(".json") and e.is_file())
    return wins, tuple(files)


def projects_list(self, q: dict):
    """GET /api/projects — «Проекты» (docs/PROJECTS.md): список для главной; тестировщику — своего пространства"""
    panel = self.panel
    build = self.build
    if (slug := self.space()):   # тестировщик: проекты своего пространства
        sp, ss = panel.space_info(self.terms_uid()) or {}, panel.sessions(self.pool(), self.pinner())
        return {"projects": panel.space_projects_list(slug, ss, q.get("q", "")) if q.get("archived") != "1"
                else [], "order": projects.order_of(panel.project_data(), self.pinner()), "sessions": ss,
                "now": time.time(), "host": sp.get("title", ""), "build": build, "limits": None,
                "tasks": None, "new_root": "projects", "cost": panel.cost_summary(self.pool()), "fallback": [],
                "space": sp}
    pool, pinner, role = self.pool(), self.pinner(), self.who()[1]
    qs, archived = q.get("q", ""), q.get("archived") == "1"

    def build_list() -> dict:
        moving = [w["id"] for w in panel.pult.moving()]
        with panel.tmux.all_spaces() if role in ("owner", "admin") else contextlib.nullcontext():
            ss = panel.sessions(pool, pinner)
        # всё, что отдаёт /api/sessions, — чтобы главной «Проекты» хватало одного запроса раз в 3 с
        return {"projects": panel.projects_list(ss, qs, archived, pinner),
                "order": projects.order_of(panel.project_data(), pinner),   # свой порядок (20.11)
                "sessions": ss, "moving": moving, "now": time.time(), "host": panel.cfg.host, "build": build,
                "limits": ctxsnap.limits() if role == "owner" else None,
                "tasks": tasks_info(self, panel, role),   # #203; T418: + красные поручения
                "new_root": projects.tilde(str(panel.pult.module_root()), panel.pult.home),   # «Новый проект»
                # проекты пространств — владельцу и админу, в группе «Пространства» (GAS-38, добавлено)
                "space_projects": panel.owner_space_projects(ss) if role in ("owner", "admin") else [],
                "orphans": panel.orphan_projects(ss, pinner) if role == "owner" else [],
                "cost": panel.cost_summary(pool),
                "fallback": [{k: x.get(k) for k in ("ts", "w", "text")}
                             for x in fallback.recent(panel.pult.state())]}
    if self.focused is not None:                # ссылка-фокус — свой разбор прав, общий кэш ей не нужен
        return build_list()
    # один расчёт на все вкладки и людей с тем же видом (respcache.py); «сейчас» — свежее; состав окон и файлов —
    # сразу, остальное — до 45 с назад
    out = panel.resp.get(("projects", qs, archived, pool, pinner, role), build_list, list_sig(self, role))
    return {**out, "now": time.time()}


def project(self, q: dict):
    """GET /api/project"""
    panel = self.panel
    if (sp := self.sp(q.get("id", "")))[0]:      # проект пространства (GAS-38)
        return panel.space_project_info(q.get("id", ""), sp[1])
    return panel.project_info(q.get("id", ""), self.pinner())


def project_sessions(self, q: dict):
    """GET /api/project/sessions — завершённые чаты проекта (журналы без окна)"""
    panel = self.panel
    before = float(q["before"]) if re.fullmatch(r"\d+(\.\d+)?", q.get("before", "")) else None
    if (sp := self.sp(q.get("id", "")))[0]:
        return panel.space_project_chats(q.get("id", ""), sp[1], q.get("q", ""), before)
    kw = {"member_only": True} if self.who()[1] == "member" else {}
    return panel.project_chats(q.get("id", ""), q.get("q", ""), before, self.person(), **kw)


def chat_trash(self, q: dict):
    """GET /api/chat/trash — корзина чатов и скрытые чаты; человеку пространства — корзина его пространства"""
    panel = self.panel
    if self.space() or (q.get("space") and self.who()[1] in ("owner", "admin")):     # корзина пространства — тот же вид
        try:
            return panel.space_chat_trash(self.space_of(q))
        except (subprocess.SubprocessError, OSError) as e:        # пространство не отвечает — понятный отказ
            raise ValueError("корзина пространства сейчас недоступна — попробуйте ещё раз") from e
    return panel.chat_trash_list(self.person())


def project_history(self, q: dict):
    """GET /api/project/history — переписка завершённого чата — без окна"""
    panel = self.panel
    before = int(q["before"]) if q.get("before", "").isdigit() else None
    if (sp := self.sp(q.get("id", "")))[0]:
        return panel.space_project_history(q.get("id", ""), sp[1], q.get("sid", ""), before)
    kw = {"person": self.person(), "member_only": True} if self.who()[1] == "member" else {}
    return panel.project_history(q.get("id", ""), q.get("sid", ""), before, **kw)


def project_session(self, b: dict):
    """POST /api/project/session — «Новая сессия в проекте» — ещё одно окно, свой журнал; проект пространства
    (GAS-38) — окно в его tmux"""
    panel = self.panel
    mode = {"mode": chatmode.check(b["mode"])} if b.get("mode") else {}   # прежний вызов — без mode
    if (sp := self.sp(b.get("id", "")))[0]:
        return panel.space_project_session(str(b.get("id", "")), sp[1], str(b.get("effort") or ""),
                                           uid=self.terms_uid(), focus_rec=self.active_focus(),
                                           profile=str(b.get("profile") or ""), model=str(b.get("model") or ""),
                                           **mode)
    rec, profile = self.focused, str(b.get("profile", ""))
    allow = focus.Focus.allowed_agents(rec) if rec is not None else set()
    guest: bool | dict = rec is not None                           # по ссылке
    if guest and rec.get("only") is not None:                      # тестовый профиль: модель не выбрана — что доступно
        guest = {**rec, "picked": not profile and "auto" in rec["only"]}
        profile = profile or panel.lab_pick(rec)
    return panel.project_session(str(b.get("id", "")), profile, self.person(),
                                 self.terms_uid(), model=str(b.get("model") or ""),
                                 **({"guest": guest} if guest else {}),
                                 **({"allowed_agents": allow} if allow else {}),
                                 mcp_off=b.get("mcp_off") if isinstance(b.get("mcp_off"), list) else None,
                                 effort=str(b.get("effort") or ""),
                                 focus_rec=self.active_focus(), **mode)


def project_resume(self, b: dict):
    """POST /api/project/resume — «Продолжить» завершённый чат (--resume); проект пространства (GAS-38) — окно в его
    tmux"""
    panel = self.panel
    if (sp := self.sp(b.get("id", "")))[0]:         # проект пространства (GAS-38): окно — в его tmux
        return panel.space_project_resume(str(b.get("id", "")), sp[1], str(b.get("sid", "")),
                                          uid=self.terms_uid(), focus_rec=self.active_focus())
    rec = self.focused                              # по ссылке: запись — только у тестового профиля владельца
    guest = {} if rec is None else {"guest": rec if rec.get("only") is not None else True}
    return panel.project_resume(str(b.get("id", "")), str(b.get("sid", "")), self.person(), self.terms_uid(),
                                focus_rec=self.active_focus(), **guest)


def project_update(self, b: dict):
    """POST /api/project/update — меню проекта: название, архив и мягкое удаление (projects.json)"""
    panel = self.panel
    kw = {"deleted": b.get("deleted")} if "deleted" in b else {}
    return panel.project_update(str(b.get("id", "")), b.get("name"), b.get("archived"), person=self.person(), **kw)


def project_delete_preview(self, q: dict):
    """GET /api/project/delete-preview — что затронет удаление проекта: чаты, файлы, окна (ничего не меняет)"""
    panel = self.panel
    return panel.project_delete_preview(q.get("id", ""), q.get("target", ""))


def project_delete(self, b: dict):
    """POST /api/project/delete — удалить проект: mode keep (чаты остаются), all (чаты — в корзину) или move (чаты — в
    проект ``target``); папка цела. Проект пространства (``s:<имя>:<папка>``) — один адрес и для владельца, и для
    участника (0015): папка со всеми чатами уходит в корзину пространства на 30 дней; другие режимы там не бывают"""
    panel = self.panel
    if (sp := self.sp(b.get("id", "")))[0]:
        if str(b.get("mode") or "all") != "all":
            raise ValueError("проект пространства удаляется целиком — папка и чаты в корзину на 30 дней")
        slug, folder, _ = space_projects.parse(b.get("id", ""), sp[1])
        try:
            with panel.tmux.all_spaces() if not self.space() else contextlib.nullcontext():   # владелец — окна всех
                return panel.space_trash(slug, "project", folder)
        finally:
            panel.space_changed(slug)                 # список проектов — свежий сразу, не через 20 с
    return panel.project_delete(str(b.get("id", "")), str(b.get("mode", "")), b.get("force") is True,
                                str(b.get("target") or ""))


def project_purge(self, b: dict):
    """POST /api/project/purge — стереть переписку проекта из корзины навсегда (подтверждение — названием)"""
    panel = self.panel
    return panel.project_purge(str(b.get("id", "")), str(b.get("confirm", "")))


def project_about(self, b: dict):
    """POST /api/project/about — «О проекте и инструкции»: описание и CLAUDE.md (владельцу; прежний файл — в бэкап)"""
    panel = self.panel
    return panel.project_about(str(b.get("id", "")), b.get("about"), b.get("instructions"), self.person())


def project_bind(self, b: dict):
    """POST /api/project/bind — «Привязать к папке» / «Отвязать»; без ``apply`` — только предпросмотр"""
    panel = self.panel
    return panel.project_bind(str(b.get("id", "")), str(b.get("folder") or ""), b.get("create") is True,
                              b.get("apply") is True)


def _instr_space(self, level, key):
    """Уровень «пространство» или проект пространства → где править (слаг; None — владелец/админ, любое)."""
    if not (str(level) == "space" or space_projects.is_space(key)):
        return False, None
    if slug := self.space():
        return True, slug
    if self.who()[1] in ("owner", "admin"):
        return True, None
    raise LookupError(space_projects.NOT_FOUND)


def instr_get(self, q: dict):
    """GET /api/instr — «Инструкции» уровня: описание и файлы (проект; пространство; проект пространства)"""
    panel = self.panel
    if (sp := _instr_space(self, q.get("level", ""), q.get("id", "")))[0]:
        return instr_space.get(panel.cfg.data, q.get("level", ""), q.get("id", ""), sp[1])
    return panel.instr_get(q.get("level", ""), q.get("id", ""), self.person())


def instr_file(self, b: dict):
    """POST /api/instr/file — загрузить файл-контекст уровня (base64 в ``data``; md, txt, pdf, docx…)"""
    panel = self.panel
    try:
        raw = base64.b64decode(str(b.get("data") or ""), validate=True)
    except ValueError:
        raise ValueError("файл не разобрать — выберите его заново") from None
    if (sp := _instr_space(self, b.get("level", ""), b.get("id", "")))[0]:
        return instr_space.file_add(panel.cfg.data, str(b.get("level", "")), str(b.get("id", "")),
                                    str(b.get("name", "")), raw, sp[1])
    return panel.instr_file_add(str(b.get("level", "")), str(b.get("id", "")), str(b.get("name", "")), raw,
                                self.person())


def instr_file_remove(self, b: dict):
    """POST /api/instr/file/remove — убрать файл-контекст уровня"""
    panel = self.panel
    if (sp := _instr_space(self, b.get("level", ""), b.get("id", "")))[0]:
        return instr_space.file_remove(panel.cfg.data, str(b.get("level", "")), str(b.get("id", "")),
                                       str(b.get("file", "")), sp[1])
    return panel.instr_file_remove(str(b.get("level", "")), str(b.get("id", "")), str(b.get("file", "")), self.person())


def instr_text(self, b: dict):
    """POST /api/instr/text — описание уровня «пространство» (проект — в «О проекте и инструкции»)"""
    panel = self.panel
    if (sp := _instr_space(self, b.get("level", ""), b.get("id", "")))[0]:
        return instr_space.set_text(panel.cfg.data, str(b.get("level", "")), str(b.get("id", "")),
                                    b.get("text"), sp[1])
    raise ValueError("описание проекта — в «О проекте и инструкции»")


def project_chat(self, b: dict):
    """POST /api/project/chat — переименовать / скрыть чат проекта"""
    panel = self.panel
    kw = {"person": self.person(), "member_only": True} if self.who()[1] == "member" else {}
    return panel.project_chat(str(b.get("id", "")), str(b.get("sid", "")), b.get("title"),
                              b.get("hidden"), **kw)


def chat_where(self, b: dict) -> tuple[str | None, str]:
    """Где этот чат: (пространство, папка) для чата пространства, иначе (None, "") — чат владельца. Один адрес на
    действие (решение 0015): участник пространства попадает только в своё — окно чужого и чужой проект дают «нет»;
    владелец и админ — в любое пространство: по префиксу окна (``t:<имя>:@N``) или проекта (``s:<имя>:<папка>``)."""
    mine = self.space()
    wid, pid = str(b.get("w") or ""), str(b.get("id") or "")
    if wid:
        slug = spaces.split(wid)[0]
        if mine:
            return mine, ""                       # окно проверит space_trash: чужое — «окна нет»
        return (slug, "") if slug and self.who()[1] in ("owner", "admin") else (None, "")
    if mine or space_projects.is_space(pid):
        slug, folder, _ = space_projects.parse(pid, mine)      # чужое пространство и проект владельца — «проекта нет»
        return slug, folder
    return None, ""


def chat_delete(self, b: dict):
    """POST /api/chat/delete — «Удалить» сессию или чат: окно закрыто, журнал — в корзину. Чат пространства — туда же,
    в его корзину (``space_trash``): один адрес и для владельца, и для участника (0015)"""
    panel = self.panel
    slug, folder = chat_where(self, b)
    if slug:
        try:
            return panel.space_trash(slug, "chat", folder, str(b.get("w") or ""), str(b.get("sid") or ""))
        finally:
            panel.space_changed(slug)
    return panel.chat_delete(str(b.get("w") or ""), str(b.get("id") or ""), str(b.get("sid") or ""),
                             b.get("force") is True, person=self.person())


def chat_move(self, b: dict):
    """POST /api/chat/move — «Перенести в проект…» (chat_move.py)"""
    panel = self.panel
    slug, _ = chat_where(self, {"w": b.get("w")})
    if slug:                                      # чат пространства: один адрес, проект — того же пространства (0015)
        with panel.tmux.all_spaces() if not self.space() else contextlib.nullcontext():
            if b.get("cancel") is True:           # отложенных переносов в пространстве нет: идёт ход — отказ сразу
                w = panel.tmux.window(str(b.get("w") or ""))
                if not w or w.get("space") != slug:
                    raise LookupError("окна уже нет")
                return {"cancelled": False}
            try:
                return panel.space_chat_move(slug, str(b.get("w") or ""), str(b.get("project") or ""), self.terms_uid())
            finally:
                panel.space_changed(slug)
    return panel.move_api(b, self.terms_uid(), self.person())


def chat_restore(self, b: dict):
    """POST /api/chat/restore — «Вернуть» из корзины; в пространстве — из его корзины чатов (участнику — только своей;
    владельцу — ``space``)"""
    panel = self.panel
    if self.space() or (b.get("space") and self.who()[1] in ("owner", "admin")):
        slug = self.space_of(b)
        try:
            return panel.space_chat_restore(slug, str(b.get("id") or ""))
        finally:
            panel.space_changed(slug)
    return panel.chat_restore(str(b.get("id") or ""), self.person())


def project_new(self, b: dict):
    """POST /api/project/new — «Новый проект»: папка, CLAUDE.md, запись; чат — при отправке; тестировщику — папка в
    его пространстве"""
    panel = self.panel
    if (slug := self.space()):   # тестировщик: папка в его пространстве
        return panel.space_project_new(slug, str(b.get("name") or ""), str(b.get("instructions") or ""))
    return panel.project_new(str(b.get("name") or ""), str(b.get("folder") or ""),
                             str(b.get("instructions") or ""), str(b.get("profile") or ""),
                             str(b.get("model") or ""), self.person(), no_folder=b.get("no_folder") is True)


def chat_mcp(self, b: dict, w: dict):
    """POST_W /api/chat/mcp — интеграции посреди чата: запомнить и перезапустить с --resume"""
    panel = self.panel
    return panel.chat_mcp(w, b.get("off"), self.terms_uid())


def chat_pin(self, b: dict, w: dict):
    """POST_W /api/chat/pin — закрепить или открепить сообщение чата (роль, текст, время); без ``on`` — переключить"""
    panel = self.panel
    pin = msgpin.make(b.get("role"), b.get("text"), b.get("ts"))
    sid = transcripts.valid_sid(w.get("sid"))
    pinned = panel.projects.toggle_pin(sid, pin, b.get("on") if isinstance(b.get("on"), bool) else None)
    return {"pinned": pinned, "k": pin["k"], "pins": panel.projects.pins_of(panel.projects.read(), sid)}


def chat_pins(self, q: dict, w: dict):
    """GET_W /api/chat/pins — закреплённые сообщения чата: роль, текст (до 300 знаков), время"""
    panel = self.panel
    sid = transcripts.valid_sid(w.get("sid"))
    return {"pins": panel.projects.pins_of(panel.projects.read(), sid)}


def chat_mode(self, b: dict, w: dict):
    """POST_W /api/chat/mode — режим чата (обычный / временный / только контекст проекта / изолированный): память,
    инструкции и подключения; вступает в силу сразу перезапуском окна с --resume, ничего не стирается"""
    panel = self.panel
    return panel.chat_mode(w, b.get("mode"), self.terms_uid())


def chat_modes(self, q: dict):
    """GET /api/chat/modes — режимы чата для выбора: подписи и поддерживает ли их агент (?profile=)"""
    return chatmode.options(q.get("profile", ""))


GET = {"/api/chat/modes": chat_modes,
       "/api/projects": projects_list, "/api/project": project, "/api/project/sessions": project_sessions,
       "/api/chat/trash": chat_trash, "/api/project/history": project_history,
       "/api/project/delete-preview": project_delete_preview, "/api/instr": instr_get}
POST = {"/api/project/session": project_session, "/api/project/resume": project_resume,
        "/api/project/update": project_update, "/api/project/chat": project_chat, "/api/chat/delete": chat_delete,
        "/api/chat/move": chat_move, "/api/chat/restore": chat_restore, "/api/project/new": project_new,
        "/api/project/delete": project_delete, "/api/project/bind": project_bind,
        "/api/project/about": project_about, "/api/instr/file": instr_file,
        "/api/instr/file/remove": instr_file_remove, "/api/instr/text": instr_text, "/api/project/purge": project_purge}
POST_W = {"/api/chat/mcp": chat_mcp, "/api/chat/mode": chat_mode, "/api/chat/pin": chat_pin}
GET_W = {"/api/chat/pins": chat_pins}
