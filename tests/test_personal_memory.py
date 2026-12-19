"""«Что пульт помнит обо мне» (GAS-122 PR2): свои сведения, корзина вместо стирания, «Выключить память» ничего не
стирает, чужого не видно, пароли не принимаются; маршруты открыты человеку с аккаунтом, в том числе в пространстве.
Режимы хранения: ``GAS_PULT_TEST_STORAGE=json|dual|sqlite`` (файл не из sqlstore.COLLECTIONS — всегда JSON)."""

import stat

import pytest

from gas_pult import access, routes
from gas_pult import personal_memory as pm


def test_add_list_edit_delete_to_trash_and_restore(tmp_path):
    out = pm.add(tmp_path, 7, "  Пишу по-русски,   коротко ")
    assert [x["text"] for x in out["items"]] == ["Пишу по-русски, коротко"] and out["on"] is True
    iid = out["items"][0]["id"]
    assert pm.edit(tmp_path, 7, iid, "Пишу коротко")["items"][0]["text"] == "Пишу коротко"
    gone = pm.delete(tmp_path, 7, iid)
    assert gone["items"] == [] and [x["text"] for x in gone["trash"]] == ["Пишу коротко"]    # не стёрто
    assert "deleted" in gone["trash"][0]
    back = pm.restore(tmp_path, 7, iid)
    assert [x["text"] for x in back["items"]] == ["Пишу коротко"] and back["trash"] == []
    assert "deleted" not in back["items"][0]


def test_off_erases_nothing_and_stops_reading_and_writing(tmp_path):
    pm.add(tmp_path, 7, "Люблю таблицы")
    assert pm.readable(tmp_path, 7) == ["Люблю таблицы"]
    off = pm.toggle(tmp_path, 7, False)
    assert off["on"] is False and len(off["items"]) == 1                       # ничего не стёрто
    assert pm.readable(tmp_path, 7) == []                                      # не читается
    with pytest.raises(ValueError, match="память выключена"):                  # не пишется
        pm.add(tmp_path, 7, "Новое")
    on = pm.toggle(tmp_path, 7, True)
    assert on["on"] is True and pm.readable(tmp_path, 7) == ["Люблю таблицы"]  # всё на месте


def test_people_do_not_see_each_other(tmp_path):
    pm.add(tmp_path, 1, "секрет владельца-привычка")
    pm.add(tmp_path, 2, "привычка участника")
    assert [x["text"] for x in pm.get(tmp_path, 2)["items"]] == ["привычка участника"]
    iid = pm.get(tmp_path, 1)["items"][0]["id"]
    with pytest.raises(LookupError):
        pm.delete(tmp_path, 2, iid)                                            # чужой id у другого человека — нет
    pm.toggle(tmp_path, 1, False)
    assert pm.get(tmp_path, 2)["on"] is True


def test_validation(tmp_path):
    for bad, why in (("", "напишите"), ("я" * 501, "длиннее"), ("пароль: sk-ant-api03-" + "a" * 40, "ключ")):
        with pytest.raises(ValueError, match=why):
            pm.add(tmp_path, 7, bad)
    with pytest.raises(ValueError, match="войдите"):
        pm.add(tmp_path, None, "x")
    assert pm.readable(tmp_path, None) == []
    first = pm.add(tmp_path, 7, "Одно и то же")
    again = pm.add(tmp_path, 7, "Одно и то же")
    assert again["existing"] is True and len(again["items"]) == 1 and first["items"][0]["id"] == again["id"]
    with pytest.raises(LookupError):
        pm.edit(tmp_path, 7, "нет-такого", "текст")


def test_limit_and_file_is_private(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "ITEMS_MAX", 3)
    for i in range(3):
        pm.add(tmp_path, 7, f"сведение {i}")
    with pytest.raises(ValueError, match="удалите ненужные"):
        pm.add(tmp_path, 7, "лишнее")
    assert stat.S_IMODE((tmp_path / pm.FILE).stat().st_mode) == 0o600


def test_routes_are_declared_and_open_to_everyone_with_an_account():
    assert {"/api/memory"} <= set(routes.GET) and {"/api/memory/add", "/api/memory/delete"} <= set(routes.POST)
    for p in access.MEMORY:
        assert p in access.SPACE_OK and p not in access.OWNER_ONLY and p not in access.SPACE_CLOSED
