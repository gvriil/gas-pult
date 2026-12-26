"""Маршруты «Мессенджера» (``hub/``): люди и агенты, их каналы, чаты без привязки, переписка человека одной лентой.

У владельца и у участника — своя база в своей папке (``messengers.person``): чужие каналы не видны. Отправки здесь нет.
Выключатель — ``hub = false`` в config.toml."""

import threading

from gas_pult import drafts, inbox
from gas_pult import messengers as M
from gas_pult.hub import feed, store
from gas_pult.routes.messengers import scope


def _hub() -> store.Hub:
    return store.Hub(M.root() / "hub.sqlite3")


def _on(self) -> bool:
    return bool(getattr(self.panel.cfg, "hub", True))


def _need(self):
    if not _on(self):
        raise ValueError("модуль «Мессенджер» выключен (hub = false в config.toml)")


def hub_get(self, q: dict):
    """GET /api/hub — «Мессенджер»: огоньки каналов, люди и агенты, чаты без привязки, подсказки (только чтение)"""
    if not _on(self):
        return {"enabled": False}
    if q.get("probe") == "1":                          # кнопка в шапке: только «включено ли», без мостов и почты
        return {"enabled": True}
    with scope(self):
        hub = _hub()
        ents = hub.listing()
        rows = inbox.gather()
        free = feed.unlinked(rows, hub)
        return {"enabled": True, "lights": feed.lights(), "people": [e for e in ents if e["kind"] == "human"],
                "agents": [e for e in ents if e["kind"] == "agent"], "unlinked": free[:100],
                "suggest": feed.suggest(free, ents), "merge_suggest": hub.merge_suggest()}


def hub_feed(self, q: dict):
    """GET /api/hub/feed — переписка человека или агента по его каналам одной лентой (id, limit); только чтение"""
    _need(self)
    with scope(self):
        hub = _hub()
        ent = hub.get(str(q.get("id") or ""))
        return {"entity": ent, **feed.timeline(ent, max(1, min(int(q.get("limit") or 30), 100)))}


def hub_import_get(self, q: dict):
    """GET /api/hub/import — кого импортировать галочками: чаты без привязки и контакты WhatsApp (только чтение)"""
    _need(self)
    with scope(self):
        return {"items": feed.candidates(inbox.gather(), _hub())}


def hub_import(self, b: dict):
    """POST /api/hub/import — импорт отмеченных: каждому чату человек или привязка к ``entity``; confirmed обязателен"""
    _need(self)
    with scope(self):
        items = b.get("items")
        if not isinstance(items, list):
            raise ValueError("отметьте, кого импортировать")
        return _hub().import_items([x for x in items if isinstance(x, dict)], confirmed=b.get("confirmed") is True)


def hub_merge(self, b: dict):
    """POST /api/hub/merge — объединить двух людей с предпросмотром и отменой (act: preview, merge, undo; id, into)"""
    _need(self)
    with scope(self):
        hub, act = _hub(), str(b.get("act") or "preview")
        if act == "preview":
            return hub.merge_preview(str(b.get("into") or ""), str(b.get("id") or ""))
        if act == "merge":
            return hub.merge(str(b.get("into") or ""), str(b.get("id") or ""), confirmed=b.get("confirmed") is True)
        if act == "undo":
            return hub.unmerge(str(b.get("id") or ""))
        raise ValueError("действие: preview, merge, undo")


SEND_MAX = 4000


def hub_send(self, b: dict):
    """POST /api/hub/send — отправить текст человеку по выбранному каналу кнопкой в панели (нажатие и есть «Да»)"""
    _need(self)
    self.same_origin()                      # только со страницы панели: чужой сайт с нашей cookie не пройдёт
    if self.via() != "browser":             # не токен, не фокус-ссылка, не мост: отправляет человек в панели
        raise PermissionError("отправляет только человек из панели")
    with scope(self):
        if M.person_base() is not None:
            raise ValueError("отправка из «Мессенджера» у участника — следующим шагом; пока — «Входящие» и «Да»")
        hub = _hub()
        ent = hub.get(str(b.get("id") or ""))
        ch = next((c for c in ent["channels"] if c["id"] == str(b.get("cid") or "") and c["chat"]), None)
        if ch is None:
            raise LookupError("такого канала у этого человека нет или он без чата — привяжите чат")
        if ch["svc"] not in M.SERVICES:
            raise ValueError("отсюда пока уходят только сообщения мессенджеров; письмо — через «Входящие»")
        text = str(b.get("text") or "").strip()
        if not text:
            raise ValueError("пустое сообщение")
        if len(text) > SEND_MAX:
            raise ValueError(f"длиннее {SEND_MAX} знаков")
        svc = ch["svc"]
        d = inbox.reply({"svc": svc, "chat": ch["chat"], "from": ent["name"]}, text)     # тот же черновик, что у «Да»
        pid = str(d["id"])
        digest = drafts.peek(None, svc, pid)["digest"]
        self.panel.approvals.grant("", svc, pid, digest)                                 # «Да» — этим нажатием
        inbox.mark_own(self.panel.cfg.data, ch["svc"], pid)
        threading.Thread(target=inbox.run_own, args=(ch["svc"], pid), daemon=True).start()
        hub.log_send(ent["id"], ch["id"], ch["svc"], len(text))
        self.audit("hub_send", pid, svc=ch["svc"][:24], n=len(text))                 # без текста
        return {"ok": True, "id": pid, "svc": ch["svc"], "to": ent["name"]}


def hub_entity(self, b: dict):
    """POST /api/hub/entity — завести человека или агента, переименовать, в архив и обратно (act, id, kind, name)"""
    _need(self)
    with scope(self):
        hub, act = _hub(), str(b.get("act") or "create")
        if act == "create":
            return hub.add_entity(str(b.get("kind") or ""), str(b.get("name") or ""), str(b.get("note") or ""))
        eid = str(b.get("id") or "")
        if act == "edit":
            return hub.edit_entity(eid, b.get("name"), b.get("note"))
        if act in ("archive", "restore"):
            return hub.edit_entity(eid, archived=act == "archive")
        raise ValueError("действие: create, edit, archive, restore")


def hub_channel(self, b: dict):
    """POST /api/hub/channel — добавить канал (адрес или чат из ленты, с confirmed) и разъединить (act, id, svc, ...)"""
    _need(self)
    with scope(self):
        hub, act = _hub(), str(b.get("act") or "add")
        if act == "add":
            return hub.add_channel(str(b.get("id") or ""), str(b.get("svc") or ""), value=str(b.get("value") or ""),
                                   chat=str(b.get("chat") or ""), label=str(b.get("label") or ""),
                                   confirmed=b.get("confirmed") is True)
        if act == "unlink":
            return hub.unlink(str(b.get("cid") or ""))
        raise ValueError("действие: add, unlink")


def hub_user(self, b: dict):
    """POST /api/hub/user — связать контакт с пользователем пульта отдельной записью или снять связь (act, id, uid)"""
    _need(self)
    with scope(self):
        hub, act = _hub(), str(b.get("act") or "link")
        if act == "link":
            return hub.link_user(str(b.get("id") or ""), str(b.get("uid") or ""))
        if act == "unlink":
            return hub.unlink_user(str(b.get("id") or ""))
        raise ValueError("действие: link, unlink")


GET = {"/api/hub": hub_get, "/api/hub/feed": hub_feed, "/api/hub/import": hub_import_get}
POST = {"/api/hub/entity": hub_entity, "/api/hub/channel": hub_channel, "/api/hub/user": hub_user,
        "/api/hub/import": hub_import, "/api/hub/merge": hub_merge, "/api/hub/send": hub_send}
