"""Решение 0015: «Вернуть» чат удалённого проекта у владельца возвращает и проект (как в пространстве)."""

from test_project_chats import NEW, call
from test_project_chats import server as server

from gas_pult import chat_trash


def test_chat_of_deleted_project_returns_with_project(server):
    p, base, wins, pid, shop = server
    tok = p.auth.issue(1)
    wins.wins.clear()
    assert call(base, "/api/project/delete", {"id": pid, "mode": "all"}, tok)[0] == 200
    name = p.project_data(fresh=True)["projects"][pid]["name"]
    assert p.project_data(fresh=True)["projects"][pid].get("deleted_at")
    tid = next(x["id"] for x in chat_trash.listing(p.cfg.data) if x["sid"] == NEW)
    code, r = call(base, "/api/chat/restore", {"id": tid}, tok)
    assert code == 200 and r["project_restored"] == name, r
    assert not p.project_data(fresh=True)["projects"][pid].get("deleted_at")
    assert NEW in {c["sid"] for c in call(base, f"/api/project/sessions?id={pid}", tok=tok)[1]["chats"]}
    assert shop.is_dir()
