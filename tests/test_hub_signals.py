"""Признаки контактов для объединения (hub/signals.py, T609 PR 1): приведение номеров и адресов, lid → телефон,
признаки MAX/Telegram/почты, подпись письма, хранение с источником и датой, дубли WhatsApp одной строкой.
Данные выдуманные."""

import json
import time

import pytest

from gas_pult import messengers as M
from gas_pult.hub import feed, signals, store


def test_phone_forms_are_one_number():
    forms = ["+7 (912) 345-67-89", "8 912 345 67 89", "79123456789", "9123456789", "79123456789@s.whatsapp.net",
             "007 912 345 67 89", "+7.912.345.67.89"]
    assert {signals.norm_phone(x) for x in forms} == {"79123456789"}
    assert signals.norm_phone("12345") == "" and signals.norm_phone("") == "" and signals.norm_phone(None) == ""
    assert signals.norm_phone("1" * 20) == ""
    assert signals.norm_phone("+49 151 2345 6789") == "4915123456789"            # не российский — как есть


def test_email_nick_and_shared_boxes():
    assert signals.norm_email("Анна <Anna.K@Example.COM>") == "anna.k@example.com"
    assert signals.norm_email("не адрес") == "" and signals.norm_email("a@b") == ""
    assert signals.shared_email("info@firma.ru") and signals.shared_email("no-reply@x.io")
    assert not signals.shared_email("anna@firma.ru")
    assert signals.norm_nick("@Anna_K") == "anna_k" and signals.norm_nick("https://t.me/Anna_K/") == "anna_k"
    assert signals.norm_nick("ab") == "" and signals.norm_nick("a b c d") == ""


def test_phones_from_a_mail_signature_only_real_numbers():
    text = "С уважением, Анна\nтел. +7 (912) 345-67-89, доб. 12\nМоб: 8-921-000-11-22\nзаказ № 2026-12-27-0042 от 27.12"
    assert signals.phones_in_text(text) == ["79123456789", "79210001122"]
    assert signals.phones_in_text("счёт 1234567 на 25000 руб") == []
    assert signals.phones_in_text("") == []


def wa_dir(tmp_path, lid_pairs=(), bridge_pairs=(), names=None):
    d = tmp_path / "wa"
    (d / "auth").mkdir(parents=True)
    for lid, phone in lid_pairs:
        (d / "auth" / f"lid-mapping-{lid}_reverse.json").write_text(json.dumps(phone))
    if bridge_pairs:
        M.phones_add(d, bridge_pairs)
    if names:
        M.names_add(d, names.items())
    return d


def test_whatsapp_lid_is_resolved_by_mapping_files_and_bridge_pairs(tmp_path):
    d = wa_dir(tmp_path, [("111", "79120000001")], [("222@lid", "79120000002@s.whatsapp.net")],
               {"79120000003@s.whatsapp.net": "Вера", "111@lid": "Анна К."})
    lids = signals.lid_map(d)
    assert lids == {"111@lid": "79120000001", "222@lid": "79120000002"}
    rows = signals.whatsapp_rows(d, ["111@lid", "222@lid", "79120000003@s.whatsapp.net", "999@lid", "9@g.us"])
    got = {(r["chat"], r["kind"]): (r["value"], r["source"]) for r in rows}
    assert got[("111@lid", "phone")] == ("79120000001", "lid-mapping")
    assert got[("222@lid", "phone")] == ("79120000002", "lid-mapping")
    assert got[("79120000003@s.whatsapp.net", "phone")] == ("79120000003", "jid")
    assert got[("111@lid", "name")] == ("Анна К.", "contacts")
    assert not [r for r in rows if r["chat"] in ("999@lid", "9@g.us")]        # неизвестный lid и группа — без признаков
    assert (d / "phones.json").stat().st_mode & 0o777 == 0o600


def test_bridge_and_mail_rows():
    r = signals.bridge_rows("max", [
        {"chat": "42", "phone": "79120000004", "nick": "https://vk.com/vera_k", "name": "Вера К."},
        {"chat": "", "phone": "79120000005"}, {"chat": "43"}])
    assert {(x["kind"], x["value"]) for x in r} == {("phone", "79120000004"), ("nick", "vera_k"), ("name", "Вера К.")}
    m = signals.mail_rows([{"addr": "Anna@Firma.ru", "from": "Анна К."}, {"addr": "anna@firma.ru", "from": "Анна К."},
                           {"addr": "info@firma.ru", "from": "Фирма"}, {"addr": "", "from": "?"}],
                          {"anna@firma.ru": "тел. +7 912 345 67 89"})
    kinds = {(x["chat"], x["kind"], x["value"], x["source"]) for x in m}
    anna, info = "anna@firma.ru", "info@firma.ru"
    assert (anna, "email", anna, "header") in kinds and (anna, "phone", "79123456789", "signature") in kinds
    assert (info, "email", info, "shared") in kinds
    assert sum(1 for x in m if x["chat"] == anna and x["kind"] == "email") == 1               # повтор адреса — один раз


def test_storage_keeps_first_source_and_updates_seen(tmp_path):
    hub = store.Hub(tmp_path / "hub.sqlite3")
    row = signals.row("whatsapp", "111@lid", "phone", "79120000001", "lid-mapping")
    assert hub.signal_put([row, {**row, "kind": "bad"}, {**row, "value": ""}]) == 1
    t0 = hub.signal_rows()[0]
    time.sleep(0.01)
    assert hub.signal_put([{**row, "source": "other"}]) == 0
    t1 = hub.signal_rows()[0]
    assert t1["source"] == "lid-mapping" and t1["first"] == t0["first"] and t1["seen"] > t0["seen"]
    assert len(hub.signal_rows()) == 1


def test_collect_counts_only_and_skips_silent_bridges(tmp_path, monkeypatch):
    hub = store.Hub(tmp_path / "hub.sqlite3")
    d = wa_dir(tmp_path, [("111", "79120000001")])
    monkeypatch.setattr(M, "svc_dir", lambda svc: d)
    monkeypatch.setattr(M, "account", lambda svc: {"connected": True})

    def call(svc, op, **kw):
        if svc == "telegram":
            raise M.BridgeError("мост молчит")
        return {"contacts": [{"chat": "42", "phone": "+7 912 000 00 04", "name": "Вера К."}]}
    res = signals.collect(hub, [{"svc": "whatsapp", "chat": "111@lid"},
                                {"svc": "mail", "addr": "anna@firma.ru", "from": "Анна К."}], call=call)
    assert res["signals"] == len(hub.signal_rows()) and res["by_kind"]["phone"] == 2
    assert {r["svc"] for r in hub.signal_rows()} >= {"maxweb", "whatsapp", "mail"}
    assert "79120000001" not in json.dumps(res) and "anna" not in json.dumps(res)         # наружу — только числа


def test_whatsapp_duplicates_fold_into_one_candidate(tmp_path, monkeypatch):
    d = wa_dir(tmp_path, [("111", "79120000001")])
    monkeypatch.setattr(M, "svc_dir", lambda svc: d)
    items = [{"svc": "whatsapp", "chat": "111@lid", "title": "Анна К.", "ts": 50.0, "group": False},
             {"svc": "whatsapp", "chat": "79120000001@s.whatsapp.net", "title": "Анна К.", "ts": 0.0, "group": False},
             {"svc": "whatsapp", "chat": "79120000009@s.whatsapp.net", "title": "Вера", "ts": 0.0, "group": False},
             {"svc": "max", "chat": "42", "title": "Анна К.", "ts": 1.0, "group": False}]
    out = feed.fold_whatsapp(items)
    assert [x["chat"] for x in out] == ["111@lid", "79120000009@s.whatsapp.net", "42"]
    assert out[0]["also"] == ["79120000001@s.whatsapp.net"] and "79120000001" not in json.dumps(out[0]["chat"])


def test_import_links_the_second_number_to_the_same_person(tmp_path):
    hub = store.Hub(tmp_path / "hub.sqlite3")
    out = hub.import_items([{"svc": "whatsapp", "chat": "111@lid", "name": "Анна К.",
                             "also": ["79120000001@s.whatsapp.net", "9@g.us"]}], confirmed=True)
    assert len(out["created"]) == 1 and not out["skipped"]
    ent = hub.listing()[0]
    assert sorted(c["chat"] for c in ent["channels"]) == ["111@lid", "79120000001@s.whatsapp.net"]


@pytest.mark.parametrize("p,ok", [("hub.sqlite3", True)])
def test_signals_table_is_added_by_migration_3(tmp_path, p, ok):
    import sqlite3
    store.Hub(tmp_path / p).listing()
    con = sqlite3.connect(tmp_path / p)
    assert con.execute("SELECT name FROM sqlite_master WHERE name='signals'").fetchone() and store.SCHEMA_VERSION >= 3


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="нужен node")
def test_real_bridge_saves_phone_behind_lid_from_message_alt_jid(tmp_path, monkeypatch):
    """Настоящий wa_bridge.mjs на подделке Baileys: в сообщении ``remoteJidAlt`` — телефон за внутренним номером; пара
    попадает в phones.json (0600), в host.log — только счётчики."""
    import asyncio
    import shutil

    from test_messengers import OPEN, fake_mods, wa_msg

    from gas_pult.messengers.wa import WhatsApp
    msg = wa_msg("T1", {"conversation": "Привет"}, chat="555@lid")
    msg["key"]["remoteJidAlt"] = "79120000001@s.whatsapp.net"
    monkeypatch.setenv("FAKE_SCRIPT", json.dumps(OPEN))
    monkeypatch.setenv("FAKE_EVENTS", json.dumps([{"type": "notify", "messages": [msg]}]))
    mods = fake_mods(tmp_path)
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")
    M.write_private(d / "account.json", json.dumps({"connected": True, "who": "***"}))
    (d / "auth").mkdir()
    (d / "auth" / "creds.json").write_text("{}")

    async def go():
        w = WhatsApp(d, shutil.which("node"), mods)
        await w._spawn()
        await asyncio.sleep(1.2)
        await w.stop()
    asyncio.run(go())
    assert M.phones_read(d) == {"555@lid": "79120000001@s.whatsapp.net"}
    assert signals.lid_map(d) == {"555@lid": "79120000001"}
    assert (d / "phones.json").stat().st_mode & 0o777 == 0o600


def test_max_contacts_op_returns_phone_and_link_for_private_chats_only():
    import asyncio
    import types

    from gas_pult.messengers.maxweb import MaxWeb
    w = MaxWeb.__new__(MaxWeb)
    w.phones, w.links, w.users, w.loaded = {}, {}, {7: "Вера К.", 8: "Борис"}, time.monotonic()

    async def ready():
        return None
    w._ready = ready
    w._me_id = lambda: 1
    w.client = types.SimpleNamespace(contacts=[types.SimpleNamespace(id=7, phone=79120000004, link="vera_k", names=[]),
                                               types.SimpleNamespace(id=8, phone=None, link=None, names=[])])
    chats = [types.SimpleNamespace(id=100, title=None, participants={1: 0, 7: 0}),
             types.SimpleNamespace(id=101, title=None, participants={1: 0, 8: 0}),
             types.SimpleNamespace(id=102, title="Семья", participants={1: 0, 7: 0, 8: 0})]
    w._all_chats = lambda: chats
    out = asyncio.run(w.contacts())["contacts"]
    assert out == [{"chat": "100", "phone": "79120000004", "nick": "vera_k", "name": "Вера К."},
                   {"chat": "101", "phone": "", "nick": "", "name": "Борис"}]                # группа не отдаётся
    assert signals.bridge_rows("max", out)[0]["value"] == "79120000004"


def test_inbox_names_skip_own_groups_mail_and_whatsapp():
    items = [{"svc": "maxweb", "chat": "42", "from": "Вера К."}, {"svc": "maxweb", "chat": "42", "from": "Вера К."},
             {"svc": "maxweb", "chat": "43", "from": "Вы"}, {"svc": "whatsapp", "chat": "1@lid", "from": "Анна"},
             {"svc": "mail", "chat": "b:1", "from": "Фирма"}, {"svc": "telegram", "chat": "7", "from": "a@b.ru"}]
    assert signals.inbox_names(items) == [signals.row("maxweb", "42", "name", "Вера К.", "inbox")]


def test_mail_bodies_read_only_needed_senders_and_survive_failures():
    calls = []

    def thread(svc, chat, limit):
        calls.append(chat)
        if chat == "b:2":
            raise ValueError("письмо не открылось")
        return {"messages": [{"text": "тел. +7 912 345 67 89"}]}
    items = [{"addr": "anna@firma.ru", "chat": "b:1"}, {"addr": "anna@firma.ru", "chat": "b:9"},
             {"addr": "bad@firma.ru", "chat": "b:2"}, {"addr": "info@firma.ru", "chat": "b:3"},
             {"addr": "", "chat": "b:4"}]
    out = signals.mail_bodies(items, thread=thread)
    assert out == {"anna@firma.ru": "тел. +7 912 345 67 89"} and calls == ["b:1", "b:2"]
    assert signals.mail_bodies(items * 30, limit=1, thread=thread) == {"anna@firma.ru": "тел. +7 912 345 67 89"}
