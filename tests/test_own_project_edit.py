"""«Переименовать» и «О проекте» — для своих проектов (владелец 19.12). Свой — созданный этим человеком (``by`` в
projects.json, поле уже есть); проекты владельца и других людей для него — «проекта нет»: ни по id, ни в ``own``.
Архив и удаление — по-прежнему владельцу. Стенд — tests/test_project_chats.py."""
import pytest
from test_project_chats import call
from test_project_chats import server as server


@pytest.fixture
def world(server):
    p, base, _, pid, _ = server
    p.people.add(4, "member", "Ольга")
    p.people.add(5, "admin", "Админ")
    for uid in (4, 5):
        p.people.accept(uid)
    mine2 = p.projects.create_folderless("Проект Ивана", by=2)
    mine5 = p.projects.create_folderless("Проект админа", by=5)
    p._proj = (0.0, {})
    return p, base, pid, mine2, mine5


def name_of(p, pid):
    p._proj = (0.0, {})
    return p.project_data(fresh=True)["projects"][pid]["name"]


def test_person_renames_and_describes_own_project(world):
    p, base, _, mine2, mine5 = world
    for uid, mine in ((2, mine2), (5, mine5)):
        tok = p.auth.issue(uid)
        assert call(base, "/api/project/update", {"id": mine, "name": "Новое имя"}, tok)[0] == 200
        assert name_of(p, mine) == "Новое имя"
        assert call(base, "/api/project/about", {"id": mine, "about": "Описание"}, tok)[0] == 200


def test_foreign_projects_are_not_found_and_stay_untouched(world):
    p, base, pid, mine2, mine5 = world
    before = name_of(p, pid)
    for tok, target in ((p.auth.issue(2), pid),              # проект владельца
                        (p.auth.issue(2), mine5),            # проект другого человека
                        (p.auth.issue(4), mine2),
                        (p.auth.issue(5), mine2)):
        code, d = call(base, "/api/project/update", {"id": target, "name": "Взлом"}, tok)
        assert code == 404 and "проекта нет" in d["error"], d
        assert call(base, "/api/project/about", {"id": target, "about": "Взлом"}, tok)[0] == 404
    assert name_of(p, pid) == before and name_of(p, mine2) == "Проект Ивана"
    assert call(base, "/api/project/update", {"id": "pr-не-было", "name": "x"}, p.auth.issue(2))[0] == 404


def test_person_cannot_archive_or_delete_even_own(world):
    p, base, _, mine2, _ = world
    tok = p.auth.issue(2)
    for body in ({"archived": True}, {"deleted": True}):
        code, d = call(base, "/api/project/update", {"id": mine2, **body}, tok)
        assert code == 400 and "у владельца" in d["error"], d
    assert call(base, "/api/project/delete", {"id": mine2, "mode": "keep"}, tok)[0] == 403
    assert call(base, "/api/project/bind", {"id": mine2, "folder": "x"}, tok)[0] == 403
    assert not p.project_data(fresh=True)["projects"][mine2].get("archived")


def test_viewer_cannot_edit_and_owner_edits_any(world):
    p, base, pid, mine2, _ = world
    assert call(base, "/api/project/update", {"id": mine2, "name": "x"}, p.auth.issue(3))[0] == 403
    own = p.auth.issue(1)
    assert call(base, "/api/project/update", {"id": mine2, "name": "От владельца"}, own)[0] == 200
    assert call(base, "/api/project/update", {"id": pid, "archived": True}, own)[0] == 200


def test_own_flag_in_project_list(world):
    p, base, pid, mine2, mine5 = world
    def own_of(tok):
        code, d = call(base, "/api/projects", None, tok)
        assert code == 200, d
        return {x["id"]: x["own"] for x in d["projects"]}
    mem = own_of(p.auth.issue(2))
    assert mem[mine2] is True and mem[pid] is False and mem[mine5] is False
    assert all(own_of(p.auth.issue(1)).values())                              # владелец — всё своё
