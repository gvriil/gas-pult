"""Маршруты области «Пространства» (MONOLITH-PLAN §3.2, шаг 7): пространства и их бюджет (задача 35), закрытые сессии
пространства и корзина, свои интеграции пространства (GAS-38 (в)), файлы папки сессии, «Поставить задачу»,
«Подключиться» владельца к окну пространства.

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Граница пространств — внутри функций, как в цепочке: чьё пространство — ``self.space_of`` (человеку
пространства — только его, владельцу и админу — из запроса), ``self.space()``, окно — ``self.space_win`` (человеку
пространства — только окно его пространства). Права (``access.py``: ``SPACE_OK``, ``OWNER_ONLY``, ``ADMIN_OK``,
``BUDGET_PATHS``; фокус-ссылка — ``FOCUS_*``: ``/api/space/files|download``, ``/api/space/upload``; «Завершить» по
фокус-ссылке — ``H.focus_do``, не здесь) проверены до вызова — ``H.permit`` или ``H.focus_call``.
``/api/space/upload`` — ``POST_RAW`` (файл, тело читает сама); ``/api/space/connect`` — ``POST_W`` (ветка шла после
``w = self.win(b.get("w"))``). Таблицы и подписи — ``routes/__init__.py``.
"""

import urllib.parse

from gas_pult import adminlog, mcp, space_agy, space_codex, space_files, space_mcp, space_remind, spaces, tenants
from gas_pult.routes import consent


def spaces_list(self, q: dict):
    """GET /api/spaces — владелец: пространства для «Поставить задачу»"""
    panel = self.panel
    st = tenants.status(check=True)
    for x in st.get("tenants", []):            # и запас каждого на период (задача 35)
        x["budget"] = panel.space_budget(x["slug"])
    return st


def space_sessions(self, q: dict):
    """GET /api/space/sessions — закрытые сессии пространства и корзина"""
    panel = self.panel
    return panel.space_list(self.space_of(q))


def space_mcp_list(self, q: dict):
    """GET /api/space/mcp — свои интеграции пространства (GAS-38 (в)): без ключей"""
    slug = self.space_of(q)                      # тестировщику — своё; владельцу и админу — по ``space``
    return {"servers": space_mcp.listing(slug), "space": slug,
            "presets": space_mcp.presets() if self.space() else []}


def space_files_get(self, path: str, q: dict):
    """GET_P /api/space/files|download — файлы папки сессии пространства"""
    slug, w = self.space_win(q)
    folder = space_files.folder_of(slug, w)
    if path == "/api/space/files":
        return space_files.listing(slug, folder)
    name, data = space_files.get(slug, folder, q.get("f", ""))
    disp = "attachment; filename*=UTF-8''" + urllib.parse.quote(name)
    return ("application/octet-stream", data, {"Content-Disposition": disp})


def space_upload(self):
    """POST /api/space/upload — файл — в папку сессии пространства (от его пользователя)"""
    slug, w = self.space_win(dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query)))
    name = urllib.parse.unquote(self.headers.get("X-File-Name", "file"))
    return {"name": space_files.put(slug, space_files.folder_of(slug, w), name, self.body())}


def space_budget_add(self, b: dict):
    """POST /api/space/budget/add — владелец: «+ добавить» к запасу пространства"""
    panel = self.panel
    return panel.budget_add(tenants.check_slug(str(b.get("space", ""))), float(b.get("usd") or 0),
                            self.terms_uid())


def space_close(self, b: dict):
    """POST /api/space/close"""
    panel = self.panel
    r = panel.space_close(self.space_of(b), str(b.get("w", "")), b.get("force") is True)
    if r.get("result") == "closed":
        panel.focus.end_window(str(b.get("w", "")))
    return r


def space_mcp_change(self, path: str, b: dict):
    """POST_P /api/space/mcp/add|remove — только в своём пространстве (GAS-38 (в))"""
    if not (slug := self.space()):
        raise ValueError("интеграции пространства меняет его человек; владелец — pult-tenant mcp")
    if path.endswith("/add"):
        if any(p["id"] == str(b.get("preset", "")) for p in mcp.PRESETS):   # неизвестный шаблон — прежние 400
            consent.require(self, "mcp:" + str(b.get("preset", "")))
        return space_mcp.add(slug, str(b.get("preset", "")), str(b.get("name", "")), b.get("values") or {})
    return space_mcp.remove(slug, str(b.get("name", "")))


def space_remind_add(self, b: dict):
    """POST /api/space/remind — «В напоминание…» у сообщения: напоминание в napomni своего пространства (как у агента);
    текст, время «ГГГГ-ММ-ДД ЧЧ:ММ», пояс из настроек человека, «личное»"""
    if not (slug := self.space()):
        raise ValueError("это напоминание — для человека в пространстве; у владельца — «Задачи»")
    msg = " ".join(str(b.get("text") or "").split())
    out = space_remind.add(slug, msg, str(b.get("at") or ""), str(b.get("tz") or ""), b.get("personal") is True)
    return {"ok": True, "text": out}


def space_resume(self, b: dict):
    """POST /api/space/resume"""
    panel = self.panel
    return panel.space_resume(self.space_of(b), str(b.get("folder", "")),
                              uid=self.terms_uid(), focus_rec=self.active_focus())


def space_delete(self, b: dict):
    """POST /api/space/delete"""
    panel = self.panel
    slug = self.space_of(b)
    try:
        return panel.space_delete(slug, str(b.get("folder", "")), str(b.get("confirm", "")))
    finally:
        panel.space_changed(slug)


def space_restore(self, b: dict):
    """POST /api/space/restore"""
    panel = self.panel
    slug = self.space_of(b)
    try:
        return panel.space_restore(slug, str(b.get("id", "")))
    finally:
        panel.space_changed(slug)


def space_task(self, b: dict):
    """POST /api/space/task"""
    panel = self.panel
    return panel.space_task(str(b.get("space", "")), str(b.get("name", "")), str(b.get("task", "")),
                            uid=self.terms_uid())


def space_connect(self, b: dict, w: dict):
    """POST_W /api/space/connect"""
    panel = self.panel
    return panel.owner_join(w)


def space_models_get(self, q: dict):
    """GET /api/space/models — поставщики и модели пространства для чата ``w``: амбассадор — своего, владелец и
    админ — любого пространства (``SPACE_AMB``)"""
    if not q.get("w") and (slug := self.space()):         # новый чат: выбор из профилей своего пространства
        return self.panel.space_models(slug, None, uid=self.terms_uid())
    slug, w = self.space_win(q)
    return self.panel.space_models(slug, w, uid=self.terms_uid())


def space_model_set(self, b: dict):
    """POST /api/space/model — сменить модель чата пространства (``profile``, ``model``; ``keep`` — тот же разговор,
    ``force`` — остановить фоновые задачи): амбассадор — в своём, владелец — в любом. Админу — нет: модель и расход
    — у владельца"""
    if self.who()[1] == "admin":
        raise ValueError("админ перезапускает сессию без смены модели: модель и расход — у владельца")
    slug, w = self.space_win(b)
    return self.panel.space_model(slug, w, str(b.get("profile") or ""), str(b.get("model") or ""),
                                  b.get("keep", True) is not False, b.get("force") is True, uid=self.terms_uid(),
                                  effort=str(b.get("effort") or ""))


def space_agy_login(self, b: dict):
    """POST /api/space/agy/login — окно «Вход Gemini» в пространстве ``space``: ``agy login --no-browser`` от его
    пользователя (ссылка на экране, код — в поле). Только владелец (шаг 2, владелец 18.12)"""
    slug = tenants.check_slug(str(b.get("space") or ""))
    if slug not in tenants.slugs():
        raise LookupError("нет такого пространства")
    return {"id": spaces.wid_of(slug, space_agy.login_window(slug))}


def space_codex_login(self, b: dict):
    """POST /api/space/codex/login — окно «Вход Codex» в пространстве ``space``: ``codex login --device-auth`` от его
    пользователя в его CODEX_HOME (ссылка и код на экране). Вход владельца не трогаем. Только владелец"""
    slug = tenants.check_slug(str(b.get("space") or ""))
    if slug not in tenants.slugs():
        raise LookupError("нет такого пространства")
    return {"id": spaces.wid_of(slug, space_codex.login_window(slug))}


# ---------- мастер пространства (space_setup.py, владелец 26.12) — всё только владельцу (access.OWNER_ONLY) ----------
def setup_get(self, q: dict):
    """GET /api/spaces/setup — мастер пространства: шаблоны, инструменты, поставщики и ход (``space`` — одного)"""
    m = self.panel.space_setup
    if q.get("space"):
        if not (j := m.job(tenants.check_slug(q["space"]))):
            raise LookupError("мастер это пространство не создавал")
        return {"job": j}
    return {"enabled": tenants.enabled(), "templates": m.templates(), "jobs": m.jobs(), "archived": m.archived(),
            **m.catalog()}


def setup_health(self, q: dict):
    """GET /api/spaces/health — готовность пространства ``space``: что установлено, настроено и требует входа"""
    return self.panel.space_setup.health(str(q.get("space") or ""))


def setup_plan(self, b: dict):
    """POST /api/spaces/setup/plan — предпросмотр: что будет создано, без изменений; ``like`` — настройки по образцу"""
    m = self.panel.space_setup
    return {"like": m.like(str(b["like"]))} if b.get("like") else m.plan(b)


def setup_start(self, b: dict):
    """POST /api/spaces/setup/start — создать пространство по настройкам мастера; ход — в GET /api/spaces/setup"""
    j = self.panel.space_setup.start(b)
    adminlog.log(self.who()[2], "space_create", by=self.who()[2], space=j["slug"], template=j["opts"]["template"],
                 providers=j["opts"]["providers"], budget=j["opts"]["budget"])
    return {"job": j}


def setup_retry(self, b: dict):
    """POST /api/spaces/setup/retry — повторить шаг ``step`` (или с первого незавершённого) без создания заново"""
    return {"job": self.panel.space_setup.retry(str(b.get("space") or ""), str(b.get("step") or ""))}


def setup_invite(self, b: dict):
    """POST /api/spaces/setup/invite — приглашение человеку, чья карточка создана мастером: ссылка, код и QR"""
    return self.panel.space_setup.invite(str(b.get("space") or ""), str(b.get("ttl") or "7d"), int(b.get("uses", 3)),
                                         by=self.terms_uid())


def setup_template(self, b: dict):
    """POST /api/spaces/setup/template — сохранить свой шаблон (``title`` и настройки) или удалить (``drop`` — id)"""
    m = self.panel.space_setup
    if b.get("drop"):
        m.drop_template(str(b["drop"]))
    else:
        m.save_template(str(b.get("title") or ""), b.get("opts") or {})
    return {"templates": m.templates()}


def space_backup(self, b: dict):
    """POST /api/spaces/backup — резервная копия пространства на сервере"""
    r = self.panel.space_setup.backup(str(b.get("space") or ""))
    adminlog.log(self.who()[2], "space_backup", by=self.who()[2], space=str(b.get("space")))
    return r


def space_archive(self, b: dict):
    """POST /api/spaces/archive — в архив: копия и перенос в корзину сервера; ``confirm`` — имя пространства"""
    r = self.panel.space_setup.archive(str(b.get("space") or ""), str(b.get("confirm") or ""))
    adminlog.log(self.who()[2], "space_archive", by=self.who()[2], space=str(b.get("space")))
    return r


def setup_apply(self, b: dict):
    """POST /api/spaces/setup/apply — шаблон к готовому пространству: без ``go`` — «было → станет», с ним — ход"""
    m, slug = self.panel.space_setup, str(b.get("space") or "")
    if b.get("go") is not True:
        return m.plan_apply(slug, b.get("opts") or {})
    j = m.apply(slug, b.get("opts") or {})
    adminlog.log(self.who()[2], "space_apply", by=self.who()[2], space=slug, providers=j["opts"]["providers"],
                 budget=j["opts"]["budget"])
    return {"job": j}


def space_pause(self, b: dict):
    """POST /api/spaces/pause — пауза пространства (``on``) и возобновление: доступ людей, данные остаются"""
    on = b.get("on") is True
    r = self.panel.space_setup.pause(str(b.get("space") or ""), on)
    adminlog.log(self.who()[2], "space_pause" if on else "space_resume", by=self.who()[2], space=str(b.get("space")))
    return r


def space_unarchive(self, b: dict):
    """POST /api/spaces/restore — вернуть пространство из архива с людьми, чатами и правами"""
    r = self.panel.space_setup.restore(str(b.get("space") or ""))
    adminlog.log(self.who()[2], "space_restore", by=self.who()[2], space=str(b.get("space")))
    return r


GET = {"/api/spaces": spaces_list, "/api/space/sessions": space_sessions, "/api/space/mcp": space_mcp_list,
       "/api/space/models": space_models_get, "/api/spaces/setup": setup_get, "/api/spaces/health": setup_health}
GET_P = {("/api/space/files", "/api/space/download"): space_files_get}
POST_RAW = {"/api/space/upload": space_upload}
POST = {"/api/space/budget/add": space_budget_add, "/api/space/close": space_close, "/api/space/resume": space_resume,
        "/api/space/delete": space_delete, "/api/space/remind": space_remind_add,
        "/api/space/restore": space_restore,
        "/api/space/task": space_task,
        "/api/space/model": space_model_set, "/api/space/agy/login": space_agy_login,
        "/api/space/codex/login": space_codex_login,
        "/api/spaces/setup/plan": setup_plan, "/api/spaces/setup/start": setup_start,
        "/api/spaces/setup/retry": setup_retry, "/api/spaces/setup/invite": setup_invite,
        "/api/spaces/setup/template": setup_template, "/api/spaces/backup": space_backup,
        "/api/spaces/archive": space_archive, "/api/spaces/setup/apply": setup_apply,
        "/api/spaces/pause": space_pause, "/api/spaces/restore": space_unarchive}
POST_P = {("/api/space/mcp/add", "/api/space/mcp/remove"): space_mcp_change}
POST_W = {"/api/space/connect": space_connect}
