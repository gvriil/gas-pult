"""«Фокус-ссылки» — свои (владелец 19.12). Участник и админ выпускают ссылку на своё окно или свой проект и видят,
продлевают, отзывают только свои (``by`` записи); ссылки на окна и проекты владельца и другого человека, на
пространство, чужие id в revoke/extend/device — отказ без подсказки, что чужое существует.
Стенд — tests/test_project_chats.py."""
import pytest
from test_project_chats import call
from test_project_chats import server as server


@pytest.fixture
def world(server, tmp_path):
    p, base, wins, pid, _ = server
    mine = tmp_path / "home" / "projects" / "ivan"
    mine.mkdir(parents=True)
    mine2 = p.projects.create(str(mine), "Проект Ивана", by=2)          # проект участника 2 (с папкой)
    p._proj = (0.0, {})
    wins.wins.append({"id": "@7", "name": "ivan-1", "cmd": "claude", "mark": "claude", "path": str(mine), "by": "2",
                      "sid": "", "channel": False, "profile": "claude"})   # окно участника 2
    return p, base, pid, mine2


def new(base, tok, **kw):
    return call(base, "/api/focus/new", {"base": base, **kw}, tok)


def test_person_issues_links_for_own_window_and_project_only(world):
    p, base, pid, mine2 = world
    mem = p.auth.issue(2)
    code, d = new(base, mem, proj=mine2)
    assert code == 200 and d["proj"] == mine2, d
    assert new(base, mem, w="@7")[0] == 200                                   # своё окно
    assert new(base, mem, w="@7", mode="demo")[0] == 200                      # и демо-ссылка на него
    for kw in ({"proj": pid}, {"w": "@1"}):                                   # проект и окно владельца
        code, d = new(base, mem, **kw)
        assert code == 404, d
    assert new(base, mem, space="demo")[0] == 403  # ссылка на пространство — владельцу


def test_other_person_cannot_issue_for_foreign_things(world):
    p, base, _, mine2 = world
    p.people.add(4, "member", "Ольга")
    p.people.accept(4)
    other = p.auth.issue(4)
    assert new(base, other, proj=mine2)[0] == 404 and new(base, other, w="@7")[0] == 404


def test_list_revoke_extend_device_are_own_only(world):
    p, base, _, _ = world
    own, mem = p.auth.issue(1), p.auth.issue(2)
    p.people.add(4, "member", "Ольга")
    p.people.accept(4)
    other = p.auth.issue(4)
    mine_id = new(base, mem, w="@7")[1]["id"]
    owner_id = new(base, own, w="@1")[1]["id"]
    links = lambda tok: {x["id"] for x in call(base, "/api/focus/list", None, tok)[1]["links"]}   # noqa: E731
    assert links(mem) == {mine_id} and links(other) == set()                   # у человека — только его
    assert links(own) == {mine_id, owner_id}                                    # владелец видит всё
    for path, body in (("/api/focus/revoke", {}), ("/api/focus/extend", {"days": 7}),
                       ("/api/focus/device", {"base": base})):
        for tok in (mem, other):                                                # чужая ссылка — «ссылки нет»
            assert call(base, path, {"id": owner_id, **body}, tok)[0] == 404
        assert call(base, path, {"id": "000000000000", **body}, mem)[0] == 404   # и несуществующая — так же
    assert owner_id in links(own)                                                # владельческая цела
    assert call(base, "/api/focus/extend", {"id": mine_id, "days": 7}, mem)[0] == 200
    assert call(base, "/api/focus/device", {"id": mine_id, "base": base}, mem)[0] == 200
    assert call(base, "/api/focus/revoke", {"id": mine_id}, mem)[0] == 200 and links(mem) == set()
    assert call(base, "/api/focus/revoke", {"id": owner_id}, own)[0] == 200    # владелец отзывает любую


def test_owner_only_parts_stay_owner_only_and_viewer_has_none(world):
    p, base, _, _ = world
    mem, view = p.auth.issue(2), p.auth.issue(3)
    lid = new(base, mem, w="@7")[1]["id"]
    for path, body in (("/api/focus/browser", {"id": lid, "on": True}), ("/api/focus/auto", {"id": lid, "on": True}),
                       ("/api/focus/forever", {"id": lid, "on": True})):
        assert call(base, path, body, mem)[0] == 403
    assert call(base, "/api/focus/asks?id=x", None, mem)[0] == 403
    assert new(base, view, w="@7")[0] == 403 and call(base, "/api/focus/list", None, view)[0] == 403
