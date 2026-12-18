"""Удаление проекта (пакет В, §6): счётчики, два варианта, корзина, возврат вместе с чатами, стирание с подтверждением.
Папка проекта на диске цела во всех случаях. Данные — синтетические (фикстура test_project_chats)."""

import json

from test_project_chats import NEW, OLD, OTHER, call
from test_project_chats import server as server

from gas_pult import chat_trash


def sess(base, tok, pid):
    return {c["sid"] for c in call(base, f"/api/project/sessions?id={pid}", tok=tok)[1]["chats"]}


def test_preview_counts_and_changes_nothing(server):
    p, base, _, pid, _ = server
    tok = p.auth.issue(1)
    code, d = call(base, f"/api/project/delete-preview?id={pid}", tok=tok)
    assert code == 200 and d["windows"] == 1 and d["chats"] >= 2 and d["others"] == 1 and d["folder_kept"]
    assert chat_trash.listing(p.cfg.data) == [] and not call(base, f"/api/project?id={pid}", tok=tok)[1]["deleted"]
    assert call(base, f"/api/project/delete-preview?id={pid}", tok=p.auth.issue(2))[0] == 403   # только владелец


def test_keep_mode_chats_stay_visible_and_open(server):
    """«Чаты оставить»: проект скрыт, а его завершённые чаты — те же sid — видны владельцу вне проекта и открываются."""
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    before = sess(base, tok, pid)
    assert {NEW, OLD} <= before
    assert call(base, "/api/projects", tok=tok)[1]["orphans"] == []               # до удаления «без проекта» нет
    assert call(base, "/api/project/delete", {"id": pid, "mode": "keep"}, tok)[0] == 200
    assert call(base, f"/api/project?id={pid}", tok=tok)[1]["deleted"]
    assert chat_trash.listing(p.cfg.data) == [] and shop.is_dir()
    listing = call(base, "/api/projects", tok=tok)[1]
    assert pid not in {x["id"] for x in listing["projects"]}                       # в списке проектов его нет
    (orph,) = listing["orphans"]
    assert orph["id"] == pid and orph["chats"] == len(before)                     # а чаты — в «Чатах без проекта»
    assert sess(base, tok, pid) == before                                          # те же sid, ничего не пропало
    code, h = call(base, f"/api/project/history?id={pid}&sid={OLD}", tok=tok)      # переписка открывается
    assert code == 200 and h["items"][0]["text"] == "Цены конкурентов"
    assert call(base, "/api/project/delete", {"id": pid, "mode": "wipe"}, tok)[0] == 400
    # вернули проект — он снова в списке, «без проекта» пусто
    call(base, "/api/project/update", {"id": pid, "deleted": False}, tok)
    after = call(base, "/api/projects", tok=tok)[1]
    assert pid in {x["id"] for x in after["projects"]} and after["orphans"] == []
    assert call(base, "/api/projects", tok=p.auth.issue(2))[1]["orphans"] == []   # участнику — ничего


def test_all_mode_trash_restore_purge(server):
    p, base, wins, pid, shop = server
    tok = p.auth.issue(1)
    code, d = call(base, "/api/project/delete", {"id": pid, "mode": "all"}, tok)
    assert code == 409 and d["code"] == "force"                                   # открытое окно без «да» не закрываем
    assert chat_trash.listing(p.cfg.data) == []
    wins.wins.clear()                                                             # окно закрыли
    code, d = call(base, "/api/project/delete", {"id": pid, "mode": "all"}, tok)
    assert code == 200 and d["chats_to_trash"] >= 2 and d["folder_kept"]
    tr = chat_trash.listing(p.cfg.data)
    assert {x["sid"] for x in tr} >= {NEW, OLD} and all(x["batch"] == pid for x in tr)
    assert OTHER not in {x["sid"] for x in tr}                                    # чат участника остался на месте
    assert shop.is_dir()
    # стирать нельзя: неверное название — ничего не стёрто
    assert call(base, "/api/project/purge", {"id": pid, "confirm": "не то"}, tok)[0] == 400
    assert len(chat_trash.listing(p.cfg.data)) == len(tr)
    # вернуть проект — чаты возвращаются вместе с ним
    code, d = call(base, "/api/project/update", {"id": pid, "deleted": False}, tok)
    assert code == 200 and d["chats_restored"] == len(tr) and chat_trash.listing(p.cfg.data) == []
    assert {NEW, OLD} <= sess(base, tok, pid)
    # второй раз в корзину и стереть навсегда с подтверждением названием
    assert call(base, "/api/project/purge", {"id": pid, "confirm": "x"}, tok)[0] == 400   # не в корзине
    call(base, "/api/project/delete", {"id": pid, "mode": "all"}, tok)
    name = call(base, f"/api/project?id={pid}", tok=tok)[1]["name"]
    code, d = call(base, "/api/project/purge", {"id": pid, "confirm": name}, tok)
    assert code == 200 and d["chats"] >= 2 and chat_trash.listing(p.cfg.data) == []
    assert shop.is_dir() and json.dumps(d)
