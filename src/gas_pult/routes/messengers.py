"""Маршруты области «Мессенджеры» (MONOLITH-PLAN §3.2, шаг 7): «как пользователь» — состояние, согласие, вход в
Telegram, привязка Signal / WhatsApp, чаты для модели, «Отключить» (``messengers/panel.py``).

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``). Права
(``access.py``: ``MESSENGERS`` в ``OWNER_ONLY``) проверены до вызова — ``H.permit``. Таблицы и подписи —
``routes/__init__.py``.
"""

from gas_pult import access, mailsetup
from gas_pult import messengers as M
from gas_pult.messengers import panel as messengers_panel
from gas_pult.routes import consent


def scope(self):
    """Свои мосты и ящик на время запроса: участник и админ — ``people/<uid>``, владелец — как раньше, человек
    пространства — папка его пространства (``space_channels.py``)."""
    slug = self.space()
    return M.person(self.panel.cfg.data, M.space_id(slug) if slug else self.person())

# развилка «path.startswith("/api/messengers/") and path in OWNER_ONLY» из цепочки — те же пути
POST_PATHS = tuple(p for p in access.MESSENGERS if p.startswith("/api/messengers/"))


def messengers(self, q: dict):
    """GET /api/messengers — «Мессенджеры»: состояние без секретов (messengers/panel.py)"""
    with scope(self):
        return messengers_panel.get()


def messengers_post(self, path: str, b: dict):
    """POST_P /api/messengers/* — выбор, вход, QR, чаты, «Отключить». «Подключить» (``consent`` с ``accepted``) —
    только после общего согласия на ``messenger:<svc>`` (``consents.py``), иначе 409"""
    with scope(self):
        svc = str(b.get("svc") or "")
        if path == "/api/messengers/consent" and b.get("accepted") is True and svc in M.SERVICES and svc not in M.OFF:
            consent.require(self, "messenger:" + svc)
        return messengers_panel.post(path, b, self.terms_uid())


def mailbox_list(self, q: dict):
    """GET /api/mailbox — подключённые ящики: адрес (маска), состояние, последняя удачная проверка; без паролей"""
    with scope(self):
        return {"boxes": mailsetup.boxes(), "presets": [
            {"id": k, "title": v["title"], "oauth": bool(v.get("oauth"))} for k, v in mailsetup.PRESETS.items()]}


def mailbox_detect(self, b: dict):
    """POST /api/mailbox/detect — по адресу: сервис и где взять пароль; свой домен — выбор поставщика (service)"""
    with scope(self):
        return mailsetup.detect(str(b.get("email") or ""), service=str(b.get("service") or ""))


def mailbox_connect(self, b: dict):
    """POST /api/mailbox/connect — подключить ящик: серверы сами, приём и отправка проверяются раздельно"""
    with scope(self):
        consent.require(self, "connector:mail")
        return mailsetup.connect(str(b.get("email") or ""), str(b.get("password") or ""), str(b.get("host") or ""),
                                 str(b.get("smtp_host") or ""), int(b.get("imap_port") or 993),
                                 int(b.get("smtp_port") or 0), service=str(b.get("service") or ""))


def mailbox_recheck(self, b: dict):
    """POST /api/mailbox/recheck — «Переподключить»: проверить приём и отправку сохранённого ящика ещё раз"""
    with scope(self):
        return mailsetup.recheck(str(b.get("box") or ""))


def mailbox_revoke(self, b: dict):
    """POST /api/mailbox/revoke — «Отозвать»: стереть ящик с сервера"""
    with scope(self):
        return mailsetup.revoke(str(b.get("box") or ""))


GET = {"/api/messengers": messengers, "/api/mailbox": mailbox_list}
POST = {"/api/mailbox/detect": mailbox_detect, "/api/mailbox/connect": mailbox_connect,
        "/api/mailbox/recheck": mailbox_recheck, "/api/mailbox/revoke": mailbox_revoke}
POST_P = {POST_PATHS: messengers_post}
