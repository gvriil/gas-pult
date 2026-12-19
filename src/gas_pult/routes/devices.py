"""Маршруты «Активные сеансы» (``devices.py``, владелец 19.12): список входов человека, завершить один, завершить все
кроме этого. Свои — любому вошедшему (в том числе наблюдателю и участнику пространства); чужие (``uid``) — владельцу и
админу (админу — только участников и наблюдателей, как в «Людях»). Права до вызова — ``H.permit``
(``access.DEVICES_OWN``). Подписи и таблицы — ``routes/__init__.py``."""

from gas_pult import devices, webauth


def _target(self, raw) -> tuple[int, bool, bool]:
    """(чей список, свой ли он, это владелец-вход кодом)."""
    me = self.terms_uid()
    if raw in (None, "") or (str(raw).lstrip("-").isdigit() and int(raw) == me):
        return me, True, me in (self.panel.cfg.owners or [])
    role = self.who()[1]
    if role not in ("owner", "admin"):
        raise PermissionError("чужие сеансы смотрят владелец и админ")
    if not str(raw).lstrip("-").isdigit():
        raise ValueError("неверный человек")
    uid = int(raw)
    self.panel.admin_may(uid, role)                    # админ — только участников и наблюдателей
    return uid, False, uid in (self.panel.cfg.owners or [])


def devices_get(self, q: dict):
    """GET /api/devices — сеансы, ключи входа и приложения человека (свои; чужие — владельцу и админу)"""
    panel = self.panel
    uid, mine, legacy = _target(self, q.get("uid"))
    person = next((p for p in panel.people.list() if p["id"] == uid), {})
    return devices.listing(panel.auth, panel.keys, uid, self.session() if mine else "", legacy,
                           miniapp=person.get("kind") != "guest")


def devices_end(self, b: dict):
    """POST /api/devices/end — завершить один сеанс по идентификатору из списка"""
    panel = self.panel
    uid, _, legacy = _target(self, b.get("uid"))
    uids = [uid, webauth.LEGACY] if legacy else [uid]
    if not panel.auth.end_session(uids, str(b.get("id", ""))):
        raise LookupError("такого сеанса уже нет")
    return {"ended": 1}


def devices_end_others(self, b: dict):
    """POST /api/devices/end-others — завершить все сеансы человека, кроме этого (у чужого — все)"""
    panel = self.panel
    uid, mine, legacy = _target(self, b.get("uid"))
    uids = [uid, webauth.LEGACY] if legacy else [uid]
    return {"ended": panel.auth.end_others(uids, self.session() if mine else "")}


def devices_counts(self, q: dict):
    """GET /api/devices/counts — сколько сеансов у каждого человека («Пользователи», «Сеансы»); владелец и админ"""
    panel = self.panel
    counts = panel.auth.counts()
    legacy = counts.pop(webauth.LEGACY, 0)            # вход кодом владельцу — первому владельцу
    if legacy and panel.cfg.owners:
        counts[panel.cfg.owners[0]] = counts.get(panel.cfg.owners[0], 0) + legacy
    return {"counts": {str(k): v for k, v in counts.items()}}


GET = {"/api/devices": devices_get, "/api/devices/counts": devices_counts}
POST = {"/api/devices/end": devices_end, "/api/devices/end-others": devices_end_others}
