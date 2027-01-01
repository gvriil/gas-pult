"""Маршруты «Черновики» во «Входящих»: фоновый разбор своего пространства (``digests.py``).

Чьё пространство — по входу (``digests.ws_of``): поля запроса на это не влияют. Открыто там же,
где «Входящие»."""

from gas_pult import digests


def _ws(self) -> str:
    return digests.ws_of(self.who()[1], self.terms_uid(), self.space())


def get(self, q: dict):
    """GET /api/digests — черновики фонового разбора: итоги чатов, обещания без задачи, отчёт; включён ли он"""
    return digests.view(self.panel, _ws(self))


def prefs(self, b: dict):
    """POST /api/digests/prefs — включить или выключить фоновый разбор у себя (on); выключение ничего не стирает"""
    ws, on = _ws(self), b.get("on") is True
    out = digests.switch(self.panel, ws, on)
    self.audit("digest_prefs", ws, res="on" if on else "off")
    return out


def run(self, b: dict):
    """POST /api/digests/run — разобрать сейчас, не дожидаясь очереди"""
    ws = _ws(self)
    if not digests.view(self.panel, ws)["on"]:
        raise ValueError("разбор выключен — сначала включите его")
    digests.start(self.panel, ws)
    return {"ok": True}


def act(self, b: dict):
    """POST /api/digests/act — решение по черновику (id; act: accept, dismiss, restore или task — «В задачи»)"""
    out = digests.act(self.panel, _ws(self), str(b.get("id") or ""), str(b.get("act") or ""))
    self.audit("digest_act", str(b.get("id")), res=str(b.get("act")))
    return out


GET = {"/api/digests": get}
POST = {"/api/digests/prefs": prefs, "/api/digests/run": run, "/api/digests/act": act}
