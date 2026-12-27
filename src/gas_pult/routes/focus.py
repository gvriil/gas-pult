"""Маршруты области «Фокус-ссылки» (MONOLITH-PLAN §3.2, шаг 7): «Фокус-ссылка» из меню сессии и проекта,
«Ссылка на пространство» (GAS-38), «Отправить себе в Telegram», QR, «Браузер» для ссылки, список и отзыв.

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Две ветки ``/api/focus/new`` — одна функция (``if path == P and X`` → ``if X``). Права (``access.py``:
``OWNER_ONLY`` — все пути области) проверены до вызова — ``H.permit``. Свой компьютер гостя по фокус-ссылке
(``/api/focus/bridge*``) — ``Panel.focus_bridge`` (``panel/focus.py``) из ``H.focus_do``: этих путей нет вне ссылки;
вход по ссылке ``/api/focus/open`` и возврат в свой чат ``/api/focus/back*`` — до входа, в ``do_GET``/``do_POST``;
«Сохранить вход» ``/api/focus/auth*`` — с устройства по ссылке (``H.focus_do``). Таблицы и подписи —
``routes/__init__.py``.
"""

from gas_pult import focus, qr


def own_link(self, rid):
    """Не владелец — только ссылка, которую выпустил он сам; чужая и несуществующая — одинаково «ссылки нет»."""
    person = self.person()
    if person is not None and not self.panel.focus.owns(rid, person):
        raise LookupError("ссылки нет — обновите список")


def focus_list(self, q: dict):
    """GET /api/focus/list — «Настройки» → «Фокус-ссылки»: действующие и истёкшие за 30 дней (продлить), без токенов;
    не владельцу — только свои"""
    panel = self.panel
    return {"links": panel.focus.listing(expired=True, by=self.person())}


def focus_new(self, b: dict):
    """POST /api/focus/new — «Ссылка на пространство» (GAS-38); «Фокус-ссылка» из меню сессии"""
    panel = self.panel
    if b.get("space"):   # «Ссылка на пространство» (GAS-38) — владельцу
        if self.person() is not None:
            raise focus.Denied("ссылку на пространство выпускает владелец", "owner_only")
        return panel.focus_space(str(b["space"]), self.terms_uid(), str(b.get("base", "")),
                                 str(b.get("ttl") or "7d"), int(b.get("max", 3) or 0),
                                 str(b.get("rights") or "full"), str(b.get("name") or ""),
                                 str(b.get("audience") or "client"), str(b.get("recipient") or ""))
    return panel.focus_new(str(b.get("w", "")), self.terms_uid(), str(b.get("base", "")),
                           str(b.get("proj") or ""), str(b.get("mode") or ""), self.person())


def focus_send(self, b: dict):
    """POST /api/focus/send — «Отправить себе в Telegram»"""
    panel = self.panel
    return panel.focus_send(str(b.get("url", "")), self.terms_uid())


def focus_qr(self, b: dict):
    """POST /api/focus/qr — QR — POST: адрес с токеном не попадает в журнал прокси"""
    panel = self.panel
    panel.focus_token(str(b.get("url", "")))
    return ("image/png", qr.png_of(str(b["url"])))


def focus_browser(self, b: dict):
    """POST /api/focus/browser — фокус-ссылка: разрешить подключить свой браузер"""
    panel = self.panel
    return {"ok": panel.focus.set_browser(str(b.get("id", "")), bool(b.get("on", True)))}


def focus_auto(self, b: dict):
    """POST /api/focus/auto — ссылка на проект: новые окна владельца в папке видны человеку (вкл/выкл)"""
    panel = self.panel
    return {"ok": panel.focus.set_auto_adopt(str(b.get("id", "")), bool(b.get("on", True)))}


def focus_revoke(self, b: dict):
    """POST /api/focus/revoke"""
    panel = self.panel
    own_link(self, b.get("id", ""))
    return {"ok": panel.focus.revoke(str(b.get("id", ""))), "links": panel.focus.listing(by=self.person())}


def focus_extend(self, b: dict):
    """POST /api/focus/extend — «Продлить»: та же ссылка и вся её история, срок +1, 7 или 30 дней"""
    panel = self.panel
    own_link(self, b.get("id", ""))
    return panel.focus.extend(str(b.get("id", "")), int(b.get("days") or 7))


def focus_forever(self, b: dict):
    """POST /api/focus/forever — «Без срока» у ссылки на проект или чат (вкл/выкл)"""
    panel = self.panel
    return panel.focus.set_forever(str(b.get("id", "")), b.get("on", True) is not False)


def focus_asks(self, q: dict):
    """GET /api/focus/asks — запрос доступа «Попросить доступ» и его ссылка (кнопка в сообщении владельцу)"""
    panel = self.panel
    return panel.focus.ask_get(str(q.get("id", "")))


def focus_ask_allow(self, b: dict):
    """POST /api/focus/ask/allow — «Пустить»: владелец одним нажатием разрешает запрос доступа (id запроса)"""
    return self.panel.focus_ask_allow(str(b.get("id") or ""))


def focus_devices(self, q: dict):
    """GET /api/focus/devices — «Сеансы» ссылки: её устройства (название, первый раз, последний раз); свои ссылки"""
    panel = self.panel
    own_link(self, q.get("id", ""))
    return {"devices": panel.focus.devices_of(str(q.get("id", "")))}


def focus_device_drop(self, b: dict):
    """POST /api/focus/device/drop — «Отозвать устройство»: убрать одно устройство ссылки, ссылка остаётся"""
    panel = self.panel
    own_link(self, b.get("id", ""))
    if not panel.focus.drop_device(str(b.get("id", "")), str(b.get("dev", ""))):
        raise LookupError("такого устройства уже нет")
    return {"devices": panel.focus.devices_of(str(b.get("id", "")))}


def focus_device(self, b: dict):
    """POST /api/focus/device — «Добавить устройство»: одноразовая ссылка той же записи на 15 минут и QR.
    С устройства по фокус-ссылке тот же путь обрабатывает ``H.focus_do`` — только своя запись."""
    panel = self.panel
    own_link(self, b.get("id", ""))
    return panel.focus_device(str(b.get("id", "")), str(b.get("base", "")))


def _slink(self):
    """Запись ссылки на пространство того устройства, что спрашивает; иначе отказ (путь общий с фокус-ссылкой чата)."""
    rec = self.active_focus()
    if not rec or rec.get("mode") != focus.SPACE:
        raise focus.Denied("«Сохранить вход» — только с устройства, открытого по ссылке")
    return rec


def slink_auth_info(self, q: dict):
    """GET /api/focus/auth — ссылка на пространство: какие способы сохранить вход есть и что уже сохранено"""
    return self.panel.focus_auth_info(_slink(self))


def slink_auth_tg_poll(self, q: dict):
    """GET /api/focus/auth/tg — ссылка на пространство: ждать подтверждения в Telegram (id)"""
    return self.panel.focus_tg_poll(_slink(self), q.get("id", ""))


def slink_auth_tg(self, b: dict):
    """POST /api/focus/auth/tg — ссылка на пространство: «Сохранить вход» через Telegram, ссылка на бота"""
    return self.panel.focus_tg_start(*self.client(), focus_id=_slink(self)["id"])


def slink_auth_email(self, b: dict):
    """POST /api/focus/auth/email — ссылка на пространство: «Сохранить вход» по почте, отправить код (email)"""
    return self.panel.focus_email_bind(_slink(self), b.get("email"), self.client_ip())


def slink_auth_email_verify(self, b: dict):
    """POST /api/focus/auth/email/verify — ссылка на пространство: проверить код и записать адрес (email, code)"""
    return self.panel.focus_email_confirm(_slink(self), b.get("email"), b.get("code"))


def slink_auth_key(self, b: dict):
    """POST /api/focus/auth/key — ссылка на пространство: «Сохранить вход» по Face ID / ключу, вызов"""
    return self.panel.focus_key_options(_slink(self), self.client_ip())


def slink_auth_key_verify(self, b: dict):
    """POST /api/focus/auth/key/verify — ссылка на пространство: проверить ответ устройства и записать ключ"""
    return self.panel.focus_key_confirm(_slink(self), str(b.get("id") or ""), b.get("credential"), self.client_ip())


GET = {"/api/focus/auth": slink_auth_info, "/api/focus/auth/tg": slink_auth_tg_poll,
       "/api/focus/list": focus_list, "/api/focus/asks": focus_asks, "/api/focus/devices": focus_devices}
POST = {"/api/focus/auth/tg": slink_auth_tg, "/api/focus/auth/email": slink_auth_email,
        "/api/focus/auth/email/verify": slink_auth_email_verify, "/api/focus/auth/key": slink_auth_key,
        "/api/focus/auth/key/verify": slink_auth_key_verify, "/api/focus/ask/allow": focus_ask_allow,
        "/api/focus/new": focus_new, "/api/focus/send": focus_send, "/api/focus/qr": focus_qr,
        "/api/focus/browser": focus_browser, "/api/focus/auto": focus_auto, "/api/focus/revoke": focus_revoke,
        "/api/focus/device/drop": focus_device_drop,
        "/api/focus/extend": focus_extend, "/api/focus/forever": focus_forever,
        "/api/focus/device": focus_device}
