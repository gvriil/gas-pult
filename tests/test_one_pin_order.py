"""Один адрес «Закрепить» и «Порядок» для владельца и участника (0015): личные настройки человека (``pins[uid]``,
``order[uid]``). Закрепить можно открытый чат своего пространства; чужое окно — «нет»; проекты пространства — пока
нет."""

from pathlib import Path

from test_one_chat_delete import chat  # noqa: F401
from test_tenant_testers import OWNER, call, world  # noqa: F401


def test_member_pins_own_chat_and_it_shows_pinned(chat):  # noqa: F811
    w, wid = chat["w"], chat["wid"]
    code, r = call(w, "/api/pin", {"w": wid, "on": True})
    assert code == 200 and r["pinned"] > 0, r
    mine = [s for s in call(w, "/api/sessions")[1]["sessions"] if s["id"] == wid]
    assert mine and mine[0]["pinned"] == r["pinned"]                        # закреплён у него в списке
    assert call(w, "/api/pin", {"w": wid, "on": False})[1]["pinned"] == 0


def test_member_cannot_pin_foreign_window_or_space_project(chat):  # noqa: F811
    w = chat["w"]
    for bad in (w["owner_w"], w["other_w"]):
        assert call(w, "/api/pin", {"w": bad, "on": True})[0] == 404, bad
    code, d = call(w, "/api/pin", {"project": "s:demo:Меню", "on": True})
    assert code == 400 and "пока нельзя" in d["error"]
    assert call(w, "/api/pin", {"id": "s:demo:Меню", "sid": "x", "on": True})[0] == 400


def test_pins_are_personal(chat):  # noqa: F811
    w, wid = chat["w"], chat["wid"]
    call(w, "/api/pin", {"w": wid, "on": True})
    owner_view = call(w, "/api/sessions", who=OWNER)[1]["sessions"]
    assert all(s.get("pinned", 0) == 0 for s in owner_view if s["id"] == wid)  # у владельца свои закрепления


def test_owner_pins_space_window_and_order_is_personal(chat):  # noqa: F811
    w, wid = chat["w"], chat["wid"]
    assert call(w, "/api/pin", {"w": wid, "on": True}, who=OWNER)[0] == 200
    code, d = call(w, "/api/order", {"grp": "chats", "ids": ["a", "b"]})            # участник
    assert code == 200 and d["ids"] == ["a", "b"]
    assert call(w, "/api/order", {"grp": "nope", "ids": ["a"]})[0] == 400            # группа — только известные
    assert call(w, "/api/order", {"grp": "chats", "ids": []})[1]["ids"] == []        # пусто — порядок по умолчанию


def test_panel_allows_pin_for_space_chat_not_space_project():
    html = (Path(__file__).parent.parent / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
    line = next(x for x in html.splitlines() if x.startswith("const canPin"))
    assert 'startsWith("s:")' in line and "!s?.space" not in line
