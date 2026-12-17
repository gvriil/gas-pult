"""Маршруты «Тестовые профили» (lab.py, docs/OWNER-LAB.md): режим владельца, его профили и их ссылки.

Всё — только владельцу в своём входе (``access.LAB``: ``OWNER_ONLY``, изменения — ещё и ``CONFIRM``); по ссылке, токену
API, участнику и админу — нет. Сами права профиля проверяет ``gate.py`` на каждый запрос по его ссылке.
"""

from gas_pult import focus, lab, projects
from gas_pult.people import has_telegram


def _view(panel) -> dict:
    mine, d = panel.lab, panel.lab.read()
    links: dict = {}
    for x in panel.focus.listing():
        if x.get("profile"):
            links.setdefault(x["profile"], []).append(x)
    ps = panel.project_data()["projects"]
    names = {k: p.get("name") or "" for k, p in ps.items()}
    mine_ps = [(k, p) for k, p in ps.items() if not (p.get("archived") or p.get("deleted_at") or p.get("tenant"))]
    return {"allowed": mine.allowed, "on": mine.on(), "at": d.get("at"),
            "what": [{"id": k, "title": t, "about": lab.ABOUT[k]} for k, t in lab.WHAT.items()],
            "projects": sorted(({"id": k, "name": names[k]} for k, p in mine_ps if names[k]), key=lambda x: x["name"]),
            "people": [{"id": p["id"], "name": p.get("name") or f"@{p.get('username') or p['id']}"}
                       for p in panel.people.list() if has_telegram(p["id"]) and p["id"] not in panel.cfg.owners],
            "profiles": [{**p, "links": [{k: x.get(k) for k in ("id", "proj", "devices", "max", "opened", "device")}
                                         | {"project": names.get(x.get("proj") or "", "")}
                                         for x in links.get(p["id"], [])]} for p in mine.profiles()]}


def lab_get(self, q: dict):
    """GET /api/lab — «Тестовые профили»: включён ли режим, профили владельца, что каждому открыто, их ссылки"""
    return _view(self.panel)


def lab_switch(self, b: dict):
    """POST /api/lab — включить или выключить режим; профили и переписка остаются"""
    panel = self.panel
    if not isinstance(b.get("on"), bool):
        raise ValueError("on — true или false")
    panel.lab.switch(b["on"], self.terms_uid())
    return _view(panel)


def lab_profile(self, b: dict):
    """POST /api/lab/profile — новый профиль или правка: имя, роль, что открыто, аккаунты Telegram, срок, выключен ли"""
    panel = self.panel
    body = {k: b[k] for k in ("name", "role", "open", "tg", "until", "off") if k in b}
    p = panel.lab.put(body, str(b.get("id") or ""))
    return {**_view(panel), "id": p["id"]}


def lab_link(self, b: dict):
    """POST /api/lab/link — ссылка профиля на проект: без срока, до 10 устройств; проекта нет — свой новый"""
    panel = self.panel
    p = panel.lab.profile(str(b.get("id") or ""))
    if not p:
        raise LookupError("профиля нет")
    base = (panel.public_url or str(b.get("base") or "")).rstrip("/")
    if not panel.FOCUS_BASE.match(base):                            # до создания папки: адреса нет — ничего не делаем
        raise ValueError("не знаю адрес панели снаружи — откройте панель по её адресу и повторите")
    pid = str(b.get("proj") or "") or panel.project_new(p["name"], projects.folder_of(f"test {p['name']}"))["id"]
    pr = panel.project(pid)
    f = panel.focus.new({"id": "", "path": pr["path"], "name": pr["name"]}, self.terms_uid(), proj=pr["id"],
                        limit=lab.DEVICES, profile=p["id"])
    return {"url": f"{base}/#focus={f['token']}", "id": f["id"], "exp": f["exp"], "name": pr["name"], "proj": pr["id"],
            "max": focus.Focus.limit_of({"profile": p["id"], "max": lab.DEVICES}), "forever": True}


GET = {"/api/lab": lab_get}
POST = {"/api/lab": lab_switch, "/api/lab/profile": lab_profile, "/api/lab/link": lab_link}
