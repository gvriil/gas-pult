"""Маршруты области «Интеграции, репозитории, модули» (MONOLITH-PLAN §3.2, шаг 7): интеграции MCP (mcp.py), ключи
календарей (calkeys.py), черновики коннекторов «Ждут вашего Да» (drafts.py), модули и репозитории сессии (39, 43).

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Права (``access.py``: ``MEMBER_ONLY`` — ``/api/mcp*``, ``OWNER_ONLY``, ``DRAFTS``, ``REPOS``, ``CONFIRM``
для ``/api/drafts/yes``; фокус-ссылка — ``FOCUS_*``: ``/api/mcp``, ``/api/mcp/connected``, ``/api/repos*``,
``/api/mcp/finish``; через ``/api/v1`` — только ``/api/drafts``) проверены до вызова — ``H.permit``, ``H.focus_call``
или ``H.v1_call``. ``/api/mcp/finish`` — ``POST_W``: окно ``w`` из тела ищет ``H.post`` до вызова (ветка шла после
``w = self.win(b.get("w"))``). Таблицы и подписи — ``routes/__init__.py``.
"""

import threading

from gas_pult import (
    calkeys,
    connhealth,
    connwatch,
    drafts,
    drive_inbox,
    harness,
    inbox,
    models,
    space_channels,
    space_mcp,
    tenants,
)
from gas_pult.access import OWNER_PRESETS
from gas_pult.mcp import CARDS, CATS, CONNECTORS, CONNECTORS_URL, PRESETS
from gas_pult.routes import consent


def calendar_keys(self, q: dict):
    """GET /api/calendars/keys — что подключено — без значений секретов"""
    return {"calendars": calkeys.status()}


def mcp_list(self, q: dict):
    """GET /api/mcp — ``catalog=1``: только каталог, без опроса ``claude mcp list`` (``servers: null``) — окно
    «Подключения» открывается сразу, статусы догружаются вторым запросом. ``cats`` — разделы, ``cards`` — карточки
    без подключения кнопкой (официальный путь или «не поддерживается»). Фокус-ссылка — ``focus_list``."""
    if self.focused is not None:
        return focus_list(self, q)
    if (slug := self.space()) is not None:        # человек пространства: свои подключения и карточки, без MCP владельца
        return space_list(self, q, slug)
    panel = self.panel
    home = self.home()
    servers = None if q.get("catalog") == "1" else panel.mcp.list(q.get("fresh") == "1", home=home)
    age = getattr(panel.mcp, "age", lambda home=None: None)(home=home) if servers is not None else None
    return {"servers": servers, **({"age": age} if age is not None else {}),   # «проверено N мин назад» (c61216d5)
            "presets": [p for p in PRESETS if not home or p["id"] not in OWNER_PRESETS],
            "connectors": CONNECTORS, "connectors_url": CONNECTORS_URL,
            "personal": home is not None,          # список — свой у человека, не общий с владельцем
            "cats": CATS, "cards": [c for c in CARDS if not home or not c.get("owner")]}


def shared_by_owner(guest: bool) -> list[dict]:
    """«Подключено владельцем»: модели и агенты, которые человек или гость по ссылке получает по ключам владельца.
    Только названия — ни ключей, ни аккаунтов, ни путей (владелец 21.12: гостям — как админу)."""
    out = [{"id": "agent:claude", "title": "Claude Code", "kind": "agent", "by": "owner"}]
    for a in harness.available():
        if a.get("owner_only") or (guest and a.get("no_guest")):
            continue
        out.append({"id": "agent:" + a["id"], "title": a["title"], "kind": "agent", "by": "owner"})
    out += [{"id": "model:" + m["id"], "title": m["title"], "kind": "model", "by": "owner"}
            for m in models.BY_ID.values()]
    return out


def own_catalog(self, q: dict, slug: str, focus: bool) -> dict:
    """Тот же каталог «Подключений», что у владельца и админа (карточки, группы, порядок, «где взять»), но свои
    подключения — в пространстве человека (``space_mcp``: ключи его, пульт значений не отдаёт) и без ресурсов
    владельца: его серверы, коннекторы claude.ai, почта, Telegram, Диск, календарь, заметки, iCloud. ``shared`` —
    что подключено владельцем (названия). Фокус-ссылка без пространства своих подключений не хранит: ``needs_space``."""
    servers: list = []
    if slug and q.get("catalog") != "1":
        try:
            servers = space_mcp.listing(slug)
        except (ValueError, RuntimeError, OSError):
            servers = []
    out = {"servers": servers, "presets": space_mcp.presets() if slug else [], "connectors": CONNECTORS,
           "connectors_url": CONNECTORS_URL, "personal": True, "space": slug or "", "cats": CATS,
           "cards": [c for c in CARDS if not c.get("owner")], "shared": shared_by_owner(focus)}
    if focus:
        out["focus"] = True
    if not slug:
        out["needs_space"] = "Свои подключения хранятся в пространстве: у этой ссылки пространства нет."
    return out


def focus_list(self, q: dict):
    """Фокус-ссылка (правило «Чужой человек в чате — не владелец»): тот же каталог, что у владельца, но ресурсы
    владельца — его серверы, коннекторы claude.ai его аккаунта, почта, Telegram, Диск, ключи — не видны. Своё — в
    пространстве ссылки (``own_catalog``); без пространства — каталог без подключения кнопкой."""
    return own_catalog(self, q, (self.focused or {}).get("space") or "", True)


def space_list(self, q: dict, slug: str):
    """Участник и админ пространства: тот же экран «Подключения» и тот же каталог, свои серверы пространства
    (``space_mcp``), карточки «Связь» и «Данные», которые не только владельцу. Ответ той же формы, что у владельца."""
    return own_catalog(self, q, slug, False)


def _health(self):
    return connhealth.Health(self.panel.cfg.data)


def connhealth_list(self, q: dict):
    """GET /api/connhealth — состояние подключений (проверка работой): карточки и «Требуют внимания: N» (владельцу)"""
    h = _health(self)
    return {"items": h.listing(), "attention": h.attention()}


def connhealth_check(self, b: dict):
    """POST /api/connhealth/check — «Проверить» (id) или «Проверить все»: список подключений + журналы вызовов"""
    panel = self.panel
    items = [c for c in connwatch.collect(("claude",)) if not connwatch.excluded(c, connwatch.excludes())]
    root = drive_inbox.drive_root(panel.cfg.drive_root)
    h = _health(self)
    out = connhealth.run_all(h, [c for c in items if not b.get("id") or f"{c['harness']}:{c['name']}" == b["id"]],
                             fallbacks={"gdrive": connhealth.drive_fallback(root)})
    return {"checked": out, "items": h.listing(), "attention": h.attention()}


def connhealth_reconnect(self, b: dict):
    """POST /api/connhealth/reconnect — «Переподключить»: одно действие «войти» (подсказка, куда нажать)"""
    try:
        return _health(self).reconnect(str(b.get("id") or ""))
    except KeyError:
        raise LookupError("такого подключения нет") from None


def modules_list(self, q: dict):
    """GET /api/modules"""
    panel = self.panel
    return panel.modules_list()


def mcp_connected(self, q: dict):
    """GET /api/mcp/connected"""
    panel = self.panel
    c = next((x for x in CONNECTORS if x["id"] == q.get("id")), None)
    if not c:
        raise LookupError("нет такого сервиса")
    if self.focused is not None:                   # коннекторы claude.ai — аккаунт владельца: по ссылке не видны
        return {"found": False, "ok": False, "state": ""}
    s = panel.mcp.connected(c["match"], self.home())
    return {"found": bool(s), "ok": bool(s and s["ok"]), "state": s["state"] if s else ""}


def drafts_list(self, q: dict):
    """GET /api/drafts — черновики коннекторов «Ждут вашего Да» и итоги после «Да» (drafts.py, ``recent``)"""
    panel = self.panel
    slug = self.drafts_scope()
    tm = tenants.tmux_of(slug) if slug else panel.tmux
    ap = panel.approvals                         # «Да» нажато — ждёт агента (recent), истекло — снова вопрос (Н3, Н4)
    out = drafts.listing(slug, chat_of=lambda pane: drafts.chat_of(tm, pane, slug),
                         approved=lambda svc, pid: ap.pending(slug or "", svc, pid),
                         expired=lambda svc, pid: ap.expired(slug or "", svc, pid))
    if self.channels_on():                       # черновики мессенджеров и почты пространства — в том же списке
        own = space_channels.drafts(panel.cfg, slug)
        out = {"drafts": out["drafts"] + own["drafts"], "recent": own["recent"] + out["recent"]}
    return out


def repos_list(self, q: dict):
    """GET /api/repos — подключённые и что можно добавить (задача 43)"""
    panel = self.panel
    return panel.repo_list(self.repo_win(q))


def mcp_add(self, b: dict):
    """POST /api/mcp/add"""
    panel = self.panel
    home, preset = self.home(), str(b.get("preset", ""))
    if home and preset in OWNER_PRESETS:
        raise ValueError("свою программу на сервере подключает только владелец")
    if any(p["id"] == preset for p in PRESETS):    # неизвестный шаблон — прежняя ошибка 400 ниже
        consent.require(self, "mcp:" + preset)
    return {"result": panel.mcp.add(preset, str(b.get("name", "")), b.get("values") or {}, home=home)}


def mcp_remove(self, b: dict):
    """POST /api/mcp/remove"""
    panel = self.panel
    return {"result": panel.mcp.remove(str(b.get("name", "")), home=self.home())}


def calendar_key(self, b: dict):
    """POST /api/calendars/key — секрет календаря → файл 0600 и проверка (calkeys.py)"""
    kind = str(b.get("kind", ""))
    if kind in calkeys.KINDS:
        consent.require(self, "calendar:" + kind)
    return calkeys.save(kind, b)


def icloud_check(self, b: dict):
    """POST /api/calendars/icloud/check — «Проверить» календарь iCloud (Apple ID, пароль приложения); не сохраняет"""
    return calkeys.icloud_check(b.get("user"), b.get("token"))


def calendar_key_remove(self, b: dict):
    """POST /api/calendars/key/remove"""
    return calkeys.remove(str(b.get("kind", "")))


def mcp_login(self, b: dict):
    """POST /api/mcp/login"""
    panel = self.panel
    return panel.mcp_login(str(b.get("name", "")), self.home())


def drafts_answer(self, path: str, b: dict):
    """POST_P /api/drafts/yes|no|retry — «Да» / «Нет» ровно этому черновику — только своему; «Повторить» после
    «Не удалось» — черновик снова ждёт «Да» (без выполнения)"""
    panel = self.panel
    self.same_origin()
    slug, svc, pid = self.drafts_scope(), str(b.get("svc", "")), str(b.get("id", ""))
    if self.channels_on():                       # черновик канала пространства: «Да» — и панель отправляет сама
        what = path.rsplit("/", 1)[1]
        r = space_channels.answer(panel, slug, what, pid)
        if r is not None:
            self.audit("draft_" + what, pid, space=slug, svc=svc[:24], act="send",
                       res={"yes": "granted", "no": "rejected"}.get(what, "retry"))
            return r
    if path.endswith("/retry"):
        r = drafts.retry(slug, svc, pid)
        panel.approvals.forget(slug or "", svc, pid)
        panel.events.event("draft_retry", "", svc=svc[:24])
        return r
    if path.endswith("/yes"):                   # «Да» — только в памяти панели (approvals.py), не на диске
        p = drafts.peek(slug, svc, pid)
        panel.approvals.grant(slug or "", svc, pid, p["digest"])
        act, res, r = p["action"], "granted", {"ok": True}
        if not slug and (inbox.is_own(panel.cfg.data, svc, pid)    # ответ из «Входящих» или отправка, письмо в
                         or act in inbox.AUTO_SVC.get(svc, ())):   # «Черновики», событие: «Да» исполняет код, не модель
            threading.Thread(target=inbox.run_own, args=(svc, pid), daemon=True).start()   # выполняет панель
            r = {"ok": True, "auto": True}
    else:
        r = drafts.reject(slug, svc, pid)
        act, res = r.pop("action", ""), "rejected"
    # журнал подтверждений (Н9): id черновика, сервис, действие (без содержимого), кто, где, итог
    self.audit("draft_" + path.rsplit("/", 1)[1], pid, space=slug or "", svc=svc[:24], act=act, res=res)
    self.product("yes" if path.endswith("/yes") else "no", via="drafts")
    return r


def module_create(self, b: dict):
    """POST /api/modules/create"""
    panel = self.panel
    return panel.module_create(str(b.get("id", "")), str(b.get("name", "")), str(b.get("profile", "")),
                               self.person(), self.terms_uid(), str(b.get("lang", "")),
                               b.get("again") is True)


def module_schedule(self, path: str, b: dict):
    """POST_P /api/module/schedule|delete — пространство из модуля (задача 39)"""
    panel = self.panel
    w = panel.tmux.window(str(b.get("w") or ""))
    if not w:
        raise LookupError("окна уже нет")
    if path == "/api/module/schedule":
        return panel.set_schedule(w["path"], str(b.get("state", "")), self.terms_uid())
    return panel.module_delete(w, str(b.get("confirm", "")))


def repos_change(self, path: str, b: dict):
    """POST_P /api/repos/add|remove — задача 43: клон и /add-dir; «Отключить»"""
    panel = self.panel
    w = self.repo_win(b)
    if path == "/api/repos/add":
        return panel.repo_add(w, str(b.get("repo", "")))
    return panel.repo_remove(w, str(b.get("path", "")))


def mcp_finish(self, b: dict, w: dict):
    """POST_W /api/mcp/finish"""
    panel = self.panel
    return {"result": panel.mcp_finish(w, str(b.get("url", "")), str(b.get("name", "")), self.home())}


GET = {"/api/connhealth": connhealth_list, "/api/calendars/keys": calendar_keys, "/api/mcp": mcp_list,
       "/api/modules": modules_list,
       "/api/mcp/connected": mcp_connected, "/api/drafts": drafts_list, "/api/repos": repos_list}
POST = {"/api/calendars/icloud/check": icloud_check,
        "/api/mcp/add": mcp_add, "/api/mcp/remove": mcp_remove, "/api/calendars/key": calendar_key,
        "/api/calendars/key/remove": calendar_key_remove, "/api/mcp/login": mcp_login,
        "/api/modules/create": module_create, "/api/connhealth/check": connhealth_check,
        "/api/connhealth/reconnect": connhealth_reconnect}
POST_P = {("/api/drafts/yes", "/api/drafts/no", "/api/drafts/retry"): drafts_answer,
          ("/api/module/schedule", "/api/module/delete"): module_schedule,
          ("/api/repos/add", "/api/repos/remove"): repos_change}
POST_W = {"/api/mcp/finish": mcp_finish}
