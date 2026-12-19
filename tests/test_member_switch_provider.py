"""Владелец 19.12: «Другой поставщик…» — всем, кроме наблюдателя. Участник меняет поставщика у СВОЕГО чата (окно с его
``by``), только среди открытых ему «Поставщиков» и без обхода денег (``_verify_paid_launch``). Чужое окно — отказ.
Админу — то же (владелец 19.12 отменил правило 17.11): свой чат — меняет, чужой — только перезапуск без смены."""
import pytest
from test_focus import FX, call, server  # noqa: F401

from gas_pult import access, people, webapp, webauth


def cookie(s, uid, role):
    s["p"].people.add(uid, role, f"u{uid}")
    s["p"].people.accept(uid)
    return f"{webauth.COOKIE}={s['p'].auth.issue(uid)}"


@pytest.fixture
def world(server, monkeypatch):  # noqa: F811
    s = server
    s["wins"].w["@1"]["by"] = "7"            # чат участника 7
    s["wins"].w["@2"]["by"] = ""             # чат владельца
    got = []

    def fake(w, profile, keep=True, uid=None, **kw):
        got.append((w["id"], profile, uid))
        return {"id": w["id"]}
    monkeypatch.setattr(s["p"], "restart", fake)
    s["got"] = got
    return s


def test_restart_is_no_longer_owner_only():
    assert "/api/restart" not in access.OWNER_ONLY and "/api/restart" not in access.ADMIN_OK


def test_member_switches_own_chat(world):
    c = cookie(world, 7, "member")
    code, d, _ = call(world["base"], "/api/restart", {"w": "@1", "profile": "openrouter"}, c)
    assert code == 200 and world["got"] == [("@1", "openrouter", 7)], d      # uid человека доходит до проверок панели


def test_member_cannot_touch_foreign_chat(world):
    c = cookie(world, 7, "member")
    for wid in ("@2",):
        code, d, _ = call(world["base"], "/api/restart", {"w": wid, "profile": "openrouter"}, c)
        assert code == 400 and "только свои" in d["error"], d
    assert world["got"] == []


def test_viewer_cannot_restart(world):
    c = cookie(world, 8, "viewer")
    code, d, _ = call(world["base"], "/api/restart", {"w": "@1", "profile": "openrouter"}, c)
    assert code == 403 and world["got"] == [], d


def test_admin_switches_own_chat_not_foreign(world):
    c = cookie(world, 9, "admin")
    world["wins"].w["@3"] = {"id": "@3", "name": "adm", "path": "/tmp/adm", "by": "9"}
    code, d, _ = call(world["base"], "/api/restart", {"w": "@3", "profile": "openrouter"}, c)
    assert code == 200 and world["got"] == [("@3", "openrouter", 9)], d          # владелец 19.12: админ — как участник
    code, d, _ = call(world["base"], "/api/restart", {"w": "@2", "profile": "openrouter"}, c)
    assert code == 400 and "только у своих" in d["error"], d                      # чужой чат — отказ
    code, d, _ = call(world["base"], "/api/restart", {"w": "@2", "profile": ""}, c)
    assert code == 200, d                                                         # перезапуск без смены — как прежде


def test_owner_still_switches_any_chat(world):
    c = f"{webauth.COOKIE}={world['tok']}"
    code, d, _ = call(world["base"], "/api/restart", {"w": "@2", "profile": "openrouter"}, c)
    assert code == 200, d


def test_closed_provider_and_money_still_refuse_member(world):
    p = world["p"]
    cookie(world, 7, "member")
    p.people.set_providers(7, ["claude"])                      # OpenRouter владелец человеку не открыл
    with pytest.raises(ValueError, match=people.CLOSED_PROVIDER[:20]):
        webapp.Panel.check(p, "openrouter", 7)      # в стенде check подменён — берём настоящий
    with pytest.raises(ValueError, match="Оплаченные модели"):  # открыт, но платных моделей нет — деньги владельца
        p._verify_paid_launch("openrouter", 7)
