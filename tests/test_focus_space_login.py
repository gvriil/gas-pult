"""«Сохранить вход» у ссылки на пространство (владелец 21.12: «по почте сделай для фокус-ссылки»): почта или ключ,
потом та же панель пространства на новом устройстве без ссылки. Прав сверх ссылки нет; отзыв гасит вход."""

import re
import time

from test_focus_space import BASE, device, issue, open_link, raw, sl  # noqa: F401
from test_tenant_testers import OWNER, call, world  # noqa: F401 — world: фикстура

from gas_pult import focus

SMTP = {"host": "smtp.example.test", "user": "u@example.test", "password": "x", "from": "u@example.test"}


def mail(w):
    p, box = w["p"], []
    p.email.section = dict(SMTP)
    p.email.background = False
    p.email.sender = lambda smtp, msg: box.append(msg)
    return box


def code_of(msg) -> str:
    return re.search(r"\b(\d{6})\b", msg.get_content()).group(1)


def test_space_link_saves_email_and_new_device_opens_the_same_space(world):  # noqa: F811
    w = world
    box = mail(w)
    d, ck = device(w, max=1)
    assert sl(w, "/api/focus/auth", None, ck)[1]["email"] is True
    assert sl(w, "/api/focus/auth/email", {"email": "Ann@Example.test"}, ck)[0] == 200
    code, out = sl(w, "/api/focus/auth/email/verify", {"email": "ann@example.test", "code": code_of(box[-1])}, ck)
    assert code == 200 and out["saved"] == {"email": "a***@example.test"}, out

    # новое устройство: ни ссылки, ни cookie; «max=1» — старое отключится, мест не больше лимита
    w["p"].email.codes.clock = lambda: time.time() + 120
    assert raw(w, "/api/focus/back/email", {"email": "ann@example.test"})[0] == 200
    code, out, sc = raw(w, "/api/focus/back/email/verify", {"email": "ann@example.test", "code": code_of(box[-1])})
    new = sc.split(";", 1)[0]
    assert code == 200 and out["mode"] == "space" and new.startswith(focus.COOKIE + "="), out
    code, meta = sl(w, "/api/meta", None, new)
    assert code == 200 and meta.get("slink"), meta                              # та же панель пространства
    assert sl(w, "/api/people", None, new)[0] == 403                           # прав владельца у ссылки нет
    assert sl(w, "/api/focus/list", None, new)[0] == 403
    assert len(w["p"].focus.devices_of(d["id"])) <= 1                          # лимит устройств записи соблюдён


def test_revoked_space_link_stops_saved_email_login(world):  # noqa: F811
    w = world
    box = mail(w)
    d, ck = device(w)
    sl(w, "/api/focus/auth/email", {"email": "ann@example.test"}, ck)
    sl(w, "/api/focus/auth/email/verify", {"email": "ann@example.test", "code": code_of(box[-1])}, ck)
    assert call(w, "/api/focus/revoke", {"id": d["id"]}, who=OWNER)[0] == 200
    w["p"].email.codes.clock = lambda: time.time() + 120
    raw(w, "/api/focus/back/email", {"email": "ann@example.test"})
    before = len(box)
    code, _, sc = raw(w, "/api/focus/back/email/verify", {"email": "ann@example.test", "code": "000000"})
    assert len(box) == before                                                   # на погасшую ссылку код и не уходит
    assert code in (400, 403, 410) and not sc


def test_space_link_email_does_not_open_another_link(world):  # noqa: F811
    w = world
    box = mail(w)
    d1, ck1 = device(w)
    d2, _ = device(w)
    sl(w, "/api/focus/auth/email", {"email": "ann@example.test"}, ck1)
    sl(w, "/api/focus/auth/email/verify", {"email": "ann@example.test", "code": code_of(box[-1])}, ck1)
    assert w["p"].focus.by_auth("email", "ann@example.test") == d1["id"] != d2["id"]
    assert w["p"].focus.by_auth("email", "eve@example.test") is None


def test_saving_is_only_from_a_link_device(world):  # noqa: F811
    w = world
    mail(w)
    assert call(w, "/api/focus/auth", None, who=OWNER)[0] == 403              # владелец не «устройство ссылки»
    assert sl(w, "/api/focus/auth", None, "")[0] in (401, 403, 410)


def test_meeting_and_demo_links_still_do_not_save_login():
    assert not focus.Focus.may_auth({"mode": focus.DEMO}) and not focus.Focus.may_auth({"mode": focus.MEETING})
    assert focus.Focus.may_auth({"mode": focus.SPACE, "space": "demo"})
    assert not focus.Focus.may_auth({"mode": focus.SPACE, "space": "demo", "owner_link": True})
