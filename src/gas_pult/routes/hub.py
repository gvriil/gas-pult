"""Маршруты «Мессенджера» (``hub/``): люди и агенты, их каналы, чаты без привязки, переписка человека одной лентой.

У владельца и у участника — своя база в своей папке (``messengers.person``): чужие каналы не видны. Отправки здесь нет.
Выключатель — ``hub = false`` в config.toml."""

from gas_pult import inbox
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


def hub_matches(self, q: dict):
    """GET /api/hub/matches — «Возможные совпадения»: Точно, Вероятно, возможно тёзки (только чтение, из базы)"""
    _need(self)
    with scope(self):
        from gas_pult.hub import match
        return match.find(_hub())


def hub_signals(self, b: dict):
    """POST /api/hub/signals — собрать признаки контактов (телефон, почта, ник, имя); в ответе только числа"""
    _need(self)
    with scope(self):
        from gas_pult.hub import signals
        rows = inbox.gather()
        return signals.collect(_hub(), rows, bodies=signals.mail_bodies([r for r in rows if r.get("svc") == "mail"]))


def hub_match(self, b: dict):
    """POST /api/hub/match — act: preview | merge | undo | different; пары — [[ключ, ключ]]; merge только с confirmed"""
    _need(self)
    with scope(self):
        from gas_pult.hub import match
        act, hub = str(b.get("act") or ""), _hub()
        pairs = [p for p in (b.get("pairs") or []) if isinstance(p, (list, tuple)) and len(p) == 2]
        if act == "preview":
            return {"items": match.preview(hub, pairs)}
        if act == "merge":
            return match.merge_pairs(hub, pairs, confirmed=b.get("confirmed") is True)
        if act == "undo":
            return match.undo(hub, [o for o in (b.get("undo") or []) if isinstance(o, dict)])
        if act == "different":
            return match.different(hub, pairs)
        raise ValueError("act: preview, merge, undo или different")


GET = {"/api/hub": hub_get, "/api/hub/feed": hub_feed, "/api/hub/import": hub_import_get,
       "/api/hub/matches": hub_matches}
POST = {"/api/hub/entity": hub_entity, "/api/hub/channel": hub_channel, "/api/hub/user": hub_user,
        "/api/hub/import": hub_import, "/api/hub/merge": hub_merge, "/api/hub/signals": hub_signals,
        "/api/hub/match": hub_match}
