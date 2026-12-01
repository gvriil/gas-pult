"""Владелец 01.12: чаты не зависят от ссылки. Ключ человека — проект + имя; новая, пересозданная, продлённая ссылка
получает все его чаты; чистка погасших записей их не уносит."""
import time

from gas_pult import focus

P = {"id": "", "name": "GemoGuide", "path": "~/projects/gemoguide"}


def mk(f, name="GemoGuide", proj="p1"):
    return f.new({**P, "name": name}, by=1, proj=proj)


def test_new_link_inherits_all_chats_of_same_person(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a = mk(f)
    for s in ("c1", "c2", "c3"):
        f.add_chat(a["id"], s)
    f.revoke(a["id"])                                           # пересоздание: старую отозвали
    b = mk(f)
    assert focus.Focus.chats(f._load()[b["id"]]) == {"c1", "c2", "c3"}


def test_two_live_links_share_chats_both_ways(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a, b = mk(f), mk(f)
    f.add_chat(a["id"], "x")
    d = f._load()
    assert focus.Focus.chats(d[a["id"]]) == focus.Focus.chats(d[b["id"]]) == {"x"}


def test_other_person_or_project_not_mixed(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a, other_name, other_proj = mk(f), mk(f, "Alex"), mk(f, proj="p2")
    f.add_chat(a["id"], "x")
    d = f._load()
    assert not focus.Focus.chats(d[other_name["id"]]) and not focus.Focus.chats(d[other_proj["id"]])


def test_name_is_case_and_space_insensitive(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a = mk(f)
    f.add_chat(a["id"], "x")
    b = mk(f, "  gemoguide ")
    assert focus.Focus.chats(f._load()[b["id"]]) == {"x"}


def test_prune_of_old_record_does_not_lose_chats(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a = mk(f)
    f.add_chat(a["id"], "keep")
    d = f._load()
    d[a["id"]].update(state="revoked", ended=int(time.time()) - focus.KEEP - 10)   # давно погасла — будет вычищена
    f._save(d)
    b = mk(f)
    d = f._load()
    assert a["id"] not in d and focus.Focus.chats(d[b["id"]]) == {"keep"}


def test_expired_then_new_link_gets_chats(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a = mk(f)
    f.add_chat(a["id"], "z")
    d = f._load()
    d[a["id"]]["exp"] = int(time.time()) - 5
    f._save(d)
    b = mk(f)
    assert focus.Focus.chats(f._load()[b["id"]]) == {"z"}


def test_demo_and_owner_links_stay_outside(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    demo = f.new(P, by=1, proj="p1", mode="demo")
    assert focus.Focus.person_key(f._load()[demo["id"]]) == ""
    a = mk(f)
    f.add_chat(a["id"], "x")
    assert not focus.Focus.chats(f._load()[demo["id"]])


def test_open_syncs_manual_edits(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a, b = mk(f), mk(f)
    d = f._load()
    d[a["id"]]["sids"] = ["hand"]                               # владелец вернул чат руками в одну запись
    f._save(d)
    f.open(b["token"], "", "iPhone")
    assert focus.Focus.chats(f._load()[b["id"]]) == {"hand"}


def test_forever_is_explicit_and_extend_keeps_it(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    a = mk(f)
    r = f.set_forever(a["id"], True)
    assert r["forever"] and r["exp"] > time.time() + 50 * 365 * 86400
    assert f.listing()[0]["forever"] is True
    assert f.extend(a["id"], 7)["exp"] == r["exp"]                 # «Продлить» не ломает
    assert focus.Focus.live(f._load()[a["id"]])
    r = f.set_forever(a["id"], False)                               # вернуть срок — 7 дней
    assert not f._load()[a["id"]].get("forever") and abs(r["exp"] - (time.time() + focus.TTL)) < 5


def test_forever_not_for_demo_and_revoked(tmp_path):
    import pytest
    f = focus.Focus(tmp_path / "focus.json")
    demo = f.new(P, by=1, proj="p1", mode="demo")
    with pytest.raises(ValueError):
        f.set_forever(demo["id"], True)
    a = mk(f)
    f.revoke(a["id"])
    with pytest.raises(LookupError):
        f.set_forever(a["id"], True)
