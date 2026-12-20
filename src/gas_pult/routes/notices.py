"""Маршруты «Сообщения панели» (``notices.py``): напоминание всегда видно в самой панели. Свои — по ``terms_uid``;
гостю по ссылке нечего показывать."""

from gas_pult import notices


def notices_get(self, q: dict):
    """GET /api/notices — сообщения панели человеку (напоминания): ``unseen=1`` — только непрочитанные"""
    if self.active_focus() is not None or (uid := self.terms_uid()) is None:
        return {"items": []}
    return {"items": notices.listing(self.panel.cfg.data, uid, unseen=q.get("unseen") == "1")}


def notices_seen(self, b: dict):
    """POST /api/notices/seen — отметить сообщение (``id``) или все прочитанными"""
    if self.active_focus() is not None or (uid := self.terms_uid()) is None:
        return {"seen": 0}
    return {"seen": notices.seen(self.panel.cfg.data, uid, str(b.get("id") or ""))}


GET = {"/api/notices": notices_get}
POST = {"/api/notices/seen": notices_seen}
