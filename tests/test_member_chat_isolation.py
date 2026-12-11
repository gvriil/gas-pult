"""Изоляция завершённых чатов участников (роль member): каждый участник видит, читает и правит только чаты
из своей папки CLAUDE_CONFIG_DIR (<data>/people/<uid>/claude), не видит чаты владельца и других участников."""

from __future__ import annotations

import uuid

from test_project_chats import NEW, OLD, OTHER, ai, call, put, user
from test_project_chats import server as server

from gas_pult import transcripts


def test_member_sees_and_reads_only_own_chats(server):
    p, base, _, pid, shop = server
    p.people.add(4, "member", "Ольга")
    p.people.accept(4)
    p.people.set_country(4, chosen="NL")
    sid_m4 = str(uuid.UUID(int=44))
    put(transcripts.project_dir(str(shop), p.cfg.data / "people/4/claude"), sid_m4,
        [user("Секретный чат Ольги"), ai("ответ")], 120)

    tok_owner = p.auth.issue(1)
    tok_m2 = p.auth.issue(2)
    tok_viewer = p.auth.issue(3)
    tok_m4 = p.auth.issue(4)

    # Участник 2 видит только свой OTHER — чатов владельца (OLD, NEW) и Ольги (sid_m4) нет
    code, d2 = call(base, f"/api/project/sessions?id={pid}", tok=tok_m2)
    assert code == 200 and [c["sid"] for c in d2["chats"]] == [OTHER]
    assert d2["chats"][0]["mine"] is True

    # Участник 4 видит только свой sid_m4
    code, d4 = call(base, f"/api/project/sessions?id={pid}", tok=tok_m4)
    assert code == 200 and [c["sid"] for c in d4["chats"]] == [sid_m4]

    # Участник 2 не может прочитать или переименовать чужие чаты (владельца и Ольги)
    assert call(base, f"/api/project/history?id={pid}&sid={OLD}", tok=tok_m2)[0] == 404
    assert call(base, f"/api/project/history?id={pid}&sid={sid_m4}", tok=tok_m2)[0] == 404
    assert call(base, "/api/project/chat", {"id": pid, "sid": OLD, "title": "чужой"}, tok_m2)[0] == 404
    assert call(base, "/api/project/chat", {"id": pid, "sid": sid_m4, "hidden": True}, tok_m2)[0] == 404

    # Свой чат участник 2 читает и переименовывает свободно
    assert call(base, f"/api/project/history?id={pid}&sid={OTHER}", tok=tok_m2)[0] == 200
    assert call(base, "/api/project/chat", {"id": pid, "sid": OTHER, "title": "Мой чат"}, tok_m2)[0] == 200

    # Владелец по-прежнему видит все чаты, наблюдатель (viewer) читает проект в режиме чтения
    owner_sids = {c["sid"] for c in call(base, f"/api/project/sessions?id={pid}", tok=tok_owner)[1]["chats"]}
    assert {NEW, OLD, OTHER, sid_m4} <= owner_sids
    assert call(base, f"/api/project/history?id={pid}&sid={OLD}", tok=tok_viewer)[0] == 200
