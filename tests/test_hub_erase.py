"""«Мессенджер»: стереть человека насовсем (GDPR, ст. 17) — только по кнопке человека, с предпросмотром, копией для
отката и отдельным «стереть копию». Автоматически ничего не стирается (правило 25.11). Данные выдуманные."""

import os
import sqlite3
import stat
import time
import types

import pytest

from gas_pult import inbox
from gas_pult import messengers as M
from gas_pult.hub import feed, store
from gas_pult.routes import hub as routes

PHONE, MAIL, CHAT = "+79990001122", "anna@example.com", "1@s.whatsapp.net"


@pytest.fixture
def hub(tmp_path):
    return store.Hub(tmp_path / "hub.sqlite3")


def dump(hub) -> dict:
    """Все строки базы — чтобы сравнивать «до» и «после»."""
    con = sqlite3.connect(hub.path)
    try:
        out = {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY 1, 2")]
               for t in ("entities", "channels", "user_links", "journal", "signals", "distinct_pairs")}
        for t in ("user_links", "signals"):                                 # сквозной номер n — не данные
            out[t] = sorted(r[1:] for r in out[t])
        return out
    finally:
        con.close()


def world(hub):
    """Анна (телефон, почта, чат WhatsApp, связь с пользователем, объединённая запись); Борис рядом — его не трогаем."""
    a = hub.add_entity("human", "Анна Каренина", "знакомая из клуба")
    hub.add_channel(a["id"], "phone", value=PHONE)
    hub.add_channel(a["id"], "mail", value=MAIL)
    hub.add_channel(a["id"], "whatsapp", chat=CHAT, confirmed=True)
    hub.link_user(a["id"], "777")
    dup = hub.add_entity("human", "Аня К.")
    hub.add_channel(dup["id"], "max", chat="42", confirmed=True)
    hub.merge(a["id"], dup["id"], confirmed=True)
    b = hub.add_entity("human", "Борис")
    hub.add_channel(b["id"], "whatsapp", chat="2@s.whatsapp.net", confirmed=True)
    hub.signal_put([{"svc": "whatsapp", "chat": CHAT, "kind": "phone", "value": PHONE, "source": "chat"},
                    {"svc": "mail", "chat": MAIL, "kind": "name", "value": "Анна К.", "source": "mail"},
                    {"svc": "whatsapp", "chat": "2@s.whatsapp.net", "kind": "name", "value": "Борис",
                     "source": "chat"}])
    hub.distinct_add(["whatsapp|" + CHAT], ["whatsapp|2@s.whatsapp.net"])
    return a, dup, b


def test_preview_shows_everything_and_changes_nothing(hub):
    a, _dup, _b = world(hub)
    before = dump(hub)
    pv = hub.erase_preview(a["id"])
    assert dump(hub) == before and hub.erased_count() == 0
    assert pv["entity"]["name"] == "Анна Каренина" and [x["name"] for x in pv["also"]] == ["Аня К."]
    shown = {(x["svc"], x["value"]) for x in pv["channels"]}
    assert ("phone", PHONE) in shown and ("mail", MAIL) in shown
    assert pv["counts"]["channels"] == 4 and pv["counts"]["signals"] == 2 and pv["counts"]["distinct_pairs"] == 1
    assert pv["counts"]["user_links"] == 1 and pv["counts"]["entities"] == 2
    assert pv["outside"] and "копия" in pv["backup"].lower()


def test_erase_needs_a_confirmed_click(hub):
    a, _dup, _b = world(hub)
    before = dump(hub)
    with pytest.raises(PermissionError):
        hub.erase(a["id"])
    with pytest.raises(PermissionError):
        hub.erase(a["id"], confirmed=False)
    assert dump(hub) == before and hub.erased_count() == 0


def test_erase_removes_the_person_everywhere_and_keeps_the_other(hub):
    a, _dup, b = world(hub)
    out = hub.erase(a["id"], confirmed=True)
    assert out["counts"]["channels"] == 4
    assert [x["name"] for x in hub.listing(True)] == ["Борис"]
    d = dump(hub)
    text = repr(d)
    for secret in (PHONE, MAIL, CHAT, "Каренина", "Аня К.", "'777'", "'42'", "знакомая"):
        assert secret not in text, secret                       # ни в таблицах, ни в журнале, ни в признаках
    assert len(d["channels"]) == 1 and len(d["signals"]) == 1 and d["distinct_pairs"] == []   # остался Борис
    assert any(r[2] == "erase" for r in d["journal"])                       # след: что и когда, без имён и адресов
    assert hub.get(b["id"])["channels"][0]["chat"] == "2@s.whatsapp.net"


def test_backup_is_private_and_listed(hub):
    a, _dup, _b = world(hub)
    out = hub.erase(a["id"], confirmed=True)
    bak = hub.path.with_name(hub.path.name + ".erased")
    f = bak / (out["backup"] + ".json")
    assert stat.S_IMODE(f.stat().st_mode) == 0o600 and stat.S_IMODE(bak.stat().st_mode) == 0o700
    (item,) = hub.erased()
    assert item["id"] == out["backup"] and item["name"] == "Анна Каренина" and item["counts"]["channels"] == 4
    assert hub.erased_count() == 1


def test_restore_puts_everything_back_and_removes_the_copy(hub):
    a, _dup, _b = world(hub)
    before = dump(hub)
    out = hub.erase(a["id"], confirmed=True)
    with pytest.raises(PermissionError):
        hub.erase_restore(out["backup"])
    back = hub.erase_restore(out["backup"], confirmed=True)
    assert back["name"] == "Анна Каренина" and [m["name"] for m in back["merged"]] == ["Аня К."]
    after = dump(hub)
    for t in ("entities", "channels", "user_links", "signals", "distinct_pairs"):
        assert after[t] == before[t], t
    assert {r[2] for r in after["journal"]} >= {"link", "erase", "erase_restore"}
    assert hub.erased_count() == 0
    with pytest.raises(LookupError):
        hub.erase_restore(out["backup"], confirmed=True)                    # копии уже нет


def test_restore_refuses_when_the_chat_is_taken_and_changes_nothing(hub):
    a, _dup, b = world(hub)
    out = hub.erase(a["id"], confirmed=True)
    hub.add_channel(b["id"], "whatsapp", chat=CHAT, confirmed=True)         # тот же чат теперь у Бориса
    before = dump(hub)
    with pytest.raises(ValueError, match="уже привязан"):
        hub.erase_restore(out["backup"], confirmed=True)
    assert dump(hub) == before and hub.erased_count() == 1                  # база и копия на месте


def test_purge_removes_the_copy_for_good_and_needs_a_click(hub):
    a, _dup, _b = world(hub)
    out = hub.erase(a["id"], confirmed=True)
    with pytest.raises(PermissionError):
        hub.erase_purge(out["backup"])
    assert hub.erased_count() == 1
    assert hub.erase_purge(out["backup"], confirmed=True) == {"ok": True}
    assert hub.erased_count() == 0 and hub.erased() == []
    with pytest.raises(LookupError):
        hub.erase_restore(out["backup"], confirmed=True)
    with pytest.raises(ValueError):
        hub.erase_purge("../../etc/passwd", confirmed=True)                 # id копии — только по шаблону


def test_nothing_is_erased_by_itself(hub, monkeypatch):
    """Копия не удаляется по сроку и при обычной работе: ни через год, ни через сто лет."""
    a, _dup, _b = world(hub)
    out = hub.erase(a["id"], confirmed=True)
    future = time.time() + 100 * 365 * 86400
    monkeypatch.setattr(time, "time", lambda: future)
    hub.listing(True)
    hub.add_entity("human", "Вера")
    assert [x["id"] for x in hub.erased()] == [out["backup"]]


def test_backup_failure_erases_nothing(hub):
    a, _dup, _b = world(hub)
    before = dump(hub)
    hub.path.with_name(hub.path.name + ".erased").write_text("файл на месте папки")   # копию записать нельзя
    with pytest.raises(OSError):
        hub.erase(a["id"], confirmed=True)
    assert dump(hub) == before


def test_unknown_person_and_a_second_erase(hub):
    a, _dup, _b = world(hub)
    with pytest.raises(LookupError):
        hub.erase_preview("e-0000000000")
    hub.erase(a["id"], confirmed=True)
    with pytest.raises(LookupError):
        hub.erase(a["id"], confirmed=True)


# ---------- адрес: у каждого человека своя база, всё через одну кнопку ----------
def fake(data, uid=None):
    return types.SimpleNamespace(panel=types.SimpleNamespace(cfg=types.SimpleNamespace(data=data, hub=True)),
                                 person=lambda: uid, space=lambda: None)


@pytest.fixture
def srv(tmp_path, monkeypatch):
    monkeypatch.delenv("GAS_MSG_DIR", raising=False)
    monkeypatch.setattr(inbox, "gather", lambda now=None, mail=True: [])
    monkeypatch.setattr(feed, "lights", lambda states=None: [])
    monkeypatch.setattr(M, "shared_root", lambda: tmp_path / "owner-msg", raising=False)
    return tmp_path


def test_route_acts_preview_erase_list_restore_purge(srv):
    s = fake(srv)
    e = routes.hub_entity(s, {"kind": "human", "name": "Анна"})
    routes.hub_channel(s, {"act": "add", "id": e["id"], "svc": "phone", "value": PHONE})
    pv = routes.hub_entity(s, {"act": "erase_preview", "id": e["id"]})
    assert pv["counts"]["channels"] == 1 and routes.hub_get(s, {})["erased"] == 0
    with pytest.raises(PermissionError):
        routes.hub_entity(s, {"act": "erase", "id": e["id"]})
    out = routes.hub_entity(s, {"act": "erase", "id": e["id"], "confirmed": True})
    assert routes.hub_get(s, {})["people"] == [] and routes.hub_get(s, {})["erased"] == 1
    (item,) = routes.hub_entity(s, {"act": "erased"})["items"]
    assert item["id"] == out["backup"]
    with pytest.raises(PermissionError):
        routes.hub_entity(s, {"act": "erase_restore", "backup": out["backup"]})
    back = routes.hub_entity(s, {"act": "erase_restore", "backup": out["backup"], "confirmed": True})
    assert back["name"] == "Анна" and back["channels"][0]["value"] == PHONE
    out = routes.hub_entity(s, {"act": "erase", "id": e["id"], "confirmed": True})
    assert routes.hub_entity(s, {"act": "erase_purge", "backup": out["backup"], "confirmed": True}) == {"ok": True}
    assert routes.hub_get(s, {})["erased"] == 0


def test_erase_in_one_persons_base_does_not_touch_another(srv):
    owner, member = fake(srv), fake(srv, "777")
    a = routes.hub_entity(owner, {"kind": "human", "name": "Анна"})
    routes.hub_entity(member, {"kind": "human", "name": "Анна"})
    routes.hub_entity(owner, {"act": "erase", "id": a["id"], "confirmed": True})
    assert [p["name"] for p in routes.hub_get(member, {})["people"]] == ["Анна"]
    assert routes.hub_get(member, {})["erased"] == 0 and routes.hub_get(owner, {})["erased"] == 1


def test_no_erase_without_code_path_in_background():
    """Стирание вызывается только из маршрута с confirmed: в hub/ нет циклов и таймеров, которые зовут erase*."""
    import pathlib
    src = pathlib.Path(store.__file__).parent
    for f in src.glob("*.py"):
        if f.name != "store.py":
            t = f.read_text(encoding="utf-8")
            assert "erase(" not in t and "erase_purge(" not in t, f.name
    assert os.path.isfile(store.__file__)


def test_tables_added_by_later_schema_versions_are_erased_and_restored_too(hub):
    """Таблица поздней версии с ``entity_id`` (отправки по кнопке, у них чат адресата) не переживает стирание."""
    a, _dup, b = world(hub)
    con = sqlite3.connect(hub.path)
    con.executemany("INSERT INTO sends (op, entity_id, channel_id, svc, chat, digest, state, created, updated)"
                    " VALUES (?,?,'c','wa',?,'d','done',1,1)",
                    [("o1", a["id"], CHAT), ("o2", b["id"], "2@s.whatsapp.net")])
    con.commit()
    con.close()
    assert hub.erase_preview(a["id"])["counts"]["sends"] == 1
    out = hub.erase(a["id"], confirmed=True)
    con = sqlite3.connect(hub.path)
    assert con.execute("SELECT op FROM sends").fetchall() == [("o2",)]
    con.close()
    hub.erase_restore(out["backup"], confirmed=True)
    con = sqlite3.connect(hub.path)
    assert sorted(r[0] for r in con.execute("SELECT op FROM sends")) == ["o1", "o2"]
    con.close()
