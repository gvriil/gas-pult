"""Устройства ссылки на пространство («Сеансы» ссылки, владелец 19.12): список (название, первый раз, последний раз) и
«Отозвать устройство» — ссылка остаётся, место освобождается; чужую ссылку не видно; «последний раз» пишется редко."""

import time

import pytest
from test_focus_space import device, open_link
from test_tenant_testers import MEMBER, OWNER, call, world  # noqa: F401 — world: фикстура

from gas_pult import focus


def devices(w, rid, who=OWNER):
    return call(w, f"/api/focus/devices?id={rid}", who=who)


def test_owner_sees_devices_of_link_and_no_secrets(world):  # noqa: F811
    w = world
    d, ck = device(w, devices=2)
    code, out = devices(w, d["id"])
    assert code == 200 and len(out["devices"]) == 1
    dev = out["devices"][0]
    assert len(dev["id"]) == 16 and dev["first"] > 0 and dev["last"] >= dev["first"] and dev["device"]
    secret = ck.split("=", 1)[1].partition(".")[2]
    assert secret not in str(out) and focus._h(secret) not in str(out)          # ни секрета, ни полного хэша
    code2, _, _ = open_link(w, d)
    assert code2 == 200
    assert len(devices(w, d["id"])[1]["devices"]) == 2


def test_drop_one_device_link_stays_and_slot_is_free(world):  # noqa: F811
    w = world
    d, _ = device(w, devices=1)
    _, out = devices(w, d["id"])
    dev_id = out["devices"][0]["id"]
    code, after = call(w, "/api/focus/device/drop", {"id": d["id"], "dev": dev_id}, who=OWNER)
    assert code == 200 and after["devices"] == []
    assert focus.Focus.live(w["p"].focus._load()[d["id"]])                       # ссылка жива
    assert call(w, "/api/focus/device/drop", {"id": d["id"], "dev": dev_id}, who=OWNER)[0] == 404
    assert call(w, "/api/focus/device/drop", {"id": d["id"], "dev": "x"}, who=OWNER)[0] == 404
    code2, _, ck2 = open_link(w, d)                                              # место свободно — новое устройство
    assert code2 == 200 and ck2


def test_dropped_device_cookie_stops_working(world):  # noqa: F811
    w = world
    d, ck = device(w)
    dev_id = devices(w, d["id"])[1]["devices"][0]["id"]
    call(w, "/api/focus/device/drop", {"id": d["id"], "dev": dev_id}, who=OWNER)
    with pytest.raises(focus.Gone):
        w["p"].focus.by_cookie(ck.split("=", 1)[1])


def test_other_person_cannot_see_or_drop_foreign_link(world):  # noqa: F811
    w = world
    d, _ = device(w)
    dev_id = devices(w, d["id"])[1]["devices"][0]["id"]
    assert devices(w, d["id"], who=MEMBER)[0] in (400, 403, 404)
    assert call(w, "/api/focus/device/drop", {"id": d["id"], "dev": dev_id}, who=MEMBER)[0] in (400, 403, 404)
    assert len(devices(w, d["id"])[1]["devices"]) == 1                          # устройство на месте


def test_last_seen_is_written_rarely(world):  # noqa: F811
    w = world
    d, ck = device(w)
    f = w["p"].focus
    cookie = ck.split("=", 1)[1]
    f.by_cookie(cookie)                                                         # свежее устройство — без записи
    assert "last" not in next(iter(f._load()[d["id"]]["devs"].values()))
    h = focus._h(cookie.partition(".")[2])
    with f._locked():
        data = f._load()
        data[d["id"]]["devs"][h]["opened"] = int(time.time()) - f.SEEN_EVERY - 5
        f._save(data)
    f.by_cookie(cookie)
    last = f._load()[d["id"]]["devs"][h]["last"]
    assert abs(last - time.time()) < 5
    f.by_cookie(cookie)                                                         # сразу ещё раз — без новой записи
    assert f._load()[d["id"]]["devs"][h]["last"] == last
    assert f.devices_of(d["id"])[0]["last"] == last
