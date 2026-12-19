"""«Корзина чатов» — только своя (владелец 19.12: данные владельца отдельно). Участник и админ видят, возвращают и
удаляют только свои чаты (журнал в их папке Claude Code); чужие — владельца и другого человека — ни в списке, ни по
прямому id. Стенд — tests/test_project_chats.py: чаты владельца OPEN/OLD/NEW и чат участника 2 (OTHER)."""
import pytest
from test_project_chats import NEW, OLD, OTHER, call
from test_project_chats import server as server


def trash(base, tok):
    code, d = call(base, "/api/chat/trash", None, tok)
    assert code == 200, d
    return d


def test_member_sees_only_own_deleted_chat_owner_sees_all(server):
    p, base, _, pid, _ = server
    own, mem = p.auth.issue(1), p.auth.issue(2)
    assert call(base, "/api/chat/delete", {"id": pid, "sid": OLD}, own)[0] == 200          # владелец удалил свой
    assert call(base, "/api/chat/delete", {"id": pid, "sid": OTHER}, mem)[0] == 200        # участник — свой
    assert [x["sid"] for x in trash(base, mem)["trash"]] == [OTHER]                        # в списке — только его
    assert {x["sid"] for x in trash(base, own)["trash"]} == {OLD, OTHER}                   # владелец — всё, как было


def test_member_cannot_delete_or_restore_foreign_chat(server):
    p, base, wins, pid, _ = server
    own, mem = p.auth.issue(1), p.auth.issue(2)
    assert call(base, "/api/chat/delete", {"id": pid, "sid": OLD}, own)[0] == 200
    tid = trash(base, own)["trash"][0]["id"]
    code, d = call(base, "/api/chat/restore", {"id": tid}, mem)                            # чужое — «такого нет»
    assert code == 404 and trash(base, own)["trash"][0]["id"] == tid, d
    code, d = call(base, "/api/chat/delete", {"id": pid, "sid": NEW}, mem)                 # чужой завершённый чат
    assert code == 404, d
    code, d = call(base, "/api/chat/delete", {"w": "@1"}, mem)                             # окно владельца (by пусто)
    assert code == 404 and wins.window("@1"), d
    assert not any(x["sid"] == NEW for x in trash(base, own)["trash"])                     # NEW остался на месте


def test_member_restores_own_and_viewer_has_no_trash(server):
    p, base, _, pid, _ = server
    mem, view = p.auth.issue(2), p.auth.issue(3)
    assert call(base, "/api/chat/delete", {"id": pid, "sid": OTHER}, mem)[0] == 200
    tid = trash(base, mem)["trash"][0]["id"]
    assert call(base, "/api/chat/restore", {"id": tid}, view)[0] == 403                    # наблюдатель не возвращает
    assert call(base, "/api/chat/restore", {"id": tid}, mem)[0] == 200
    assert trash(base, mem)["trash"] == []
    assert call(base, "/api/chat/trash", None, view)[0] == 403                             # у наблюдателя корзины нет
    assert call(base, "/api/chat/delete", {"w": "@1"}, view)[0] == 403


def test_member_hidden_chats_list_is_own_only(server):
    p, base, _, pid, _ = server
    own, mem = p.auth.issue(1), p.auth.issue(2)
    for sid in (OLD, OTHER):                                       # «Скрыть», не удалить
        p.projects.set_chat(sid, pid, hidden=True)
    p._proj = (0.0, {})
    assert {x["sid"] for x in trash(base, own)["hidden"]} == {OLD, OTHER}
    assert [x["sid"] for x in trash(base, mem)["hidden"]] == [OTHER]


@pytest.mark.parametrize("tid", ["../../etc", "20200101-000000__" + "0" * 36])
def test_bad_ids_are_not_found_for_member(server, tid):
    p, base, *_ = server
    assert call(base, "/api/chat/restore", {"id": tid}, p.auth.issue(2))[0] == 404
