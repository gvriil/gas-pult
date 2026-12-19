"""Один адрес «Удалить проект» для владельца и участника (0015): /api/project/delete узнаёт проект пространства по id
``s:<имя>:<папка>`` и кладёт папку со всеми чатами в корзину пространства на 30 дней. Участнику — только свой."""

from test_one_chat_delete import SID, chat  # noqa: F401
from test_tenant_testers import OWNER, call, wait, world  # noqa: F401

from gas_pult import access, tenants


def test_member_deletes_own_project_through_one_address(chat):  # noqa: F811
    w, path = chat["w"], chat["path"]
    code, r = call(w, "/api/project/delete", {"id": "s:demo:Меню", "mode": "all"})
    assert code == 200 and r["kind"] == "project" and r["keep_days"] == 30 and r["closed"] >= 1, r
    assert not path.exists() and wait(lambda: tenants.tmux_of("demo").window(chat["raw"]) is None)
    tr = call(w, "/api/space/sessions")[1]["trash"]
    assert [x["folder"] for x in tr] == ["Меню"]
    assert call(w, "/api/space/restore", {"id": tr[0]["id"]})[0] == 200 and path.exists()     # «Вернуть» — всё на месте
    assert chat["jfile"].exists()


def test_member_cannot_reach_foreign_or_owner_project(chat):  # noqa: F811
    w = chat["w"]
    for bad in ("s:other:Меню", "owner-project", "s:demo:../x", ""):
        assert call(w, "/api/project/delete", {"id": bad, "mode": "all"})[0] in (400, 403, 404), bad
    assert chat["path"].exists()
    code, d = call(w, "/api/project/delete", {"id": "s:demo:Меню", "mode": "keep"})        # в пространстве режим один
    assert code == 400 and "целиком" in d["error"] and chat["path"].exists()


def test_owner_deletes_space_project_and_own_path_is_unchanged(chat, monkeypatch):  # noqa: F811
    w = chat["w"]
    seen = []
    monkeypatch.setattr(type(w["p"]), "project_delete", lambda self, *a, **k: seen.append(a) or {"ok": True})
    code, r = call(w, "/api/project/delete", {"id": "s:demo:Меню", "mode": "all"}, who=OWNER)
    assert code == 200 and r["kind"] == "project" and not seen and not chat["path"].exists(), r
    code, r = call(w, "/api/project/delete", {"id": "p-1", "mode": "keep"}, who=OWNER)   # проект владельца — прежний
    assert code == 200 and r == {"ok": True} and seen[0][0] == "p-1"


def test_not_in_space_member_still_cannot_delete_owner_project(world):  # noqa: F811
    from test_tenant_testers import MEMBER
    assert call(world, "/api/project/delete", {"id": "p-1", "mode": "all"}, who=MEMBER)[0] == 403   # без пространства
    assert "/api/project/delete" in access.OWNER_ONLY and "/api/project/delete" in access.SPACE_SHARED
