"""Удаление проекта, вариант «перенести чаты в другой проект» (пакет В, §6): предпросмотр со счётчиками, перенос
завершённых чатов (те же sid, журналы — в папку журналов проекта-получателя, прежние — в корзину), открытые окна и
чужие чаты на месте, сбой не теряет ничего. Данные синтетические (фикстура test_project_chats)."""

from test_project_chats import NEW, OLD, OPEN, OTHER, call
from test_project_chats import server as server

from gas_pult import chat_move, chat_trash, transcripts


def sids(base, tok, pid):
    return {c["sid"] for c in call(base, f"/api/project/sessions?id={pid}", tok=tok)[1]["chats"]}


def second(base, tok):
    return call(base, "/api/project/new", {"name": "Второй", "folder": "second"}, tok)[1]["id"]


def test_preview_and_move_keeps_sids_and_leaves_open_and_foreign(server):
    p, base, wins, pid, shop = server
    tok = p.auth.issue(1)
    tid = second(base, tok)
    code, pv = call(base, f"/api/project/delete-preview?id={pid}&target={tid}", tok=tok)
    assert code == 200 and pv["move"]["chats"] == 2 and pv["move"]["open_stay"] == 1 and pv["others"] == 1
    assert pv["move"]["target_name"] == "Второй"
    assert chat_trash.listing(p.cfg.data) == [] and not call(base, f"/api/project?id={pid}", tok=tok)[1]["deleted"]
    code, d = call(base, "/api/project/delete", {"id": pid, "mode": "move", "target": tid}, tok)
    assert code == 200 and d["chats_moved"] == 2 and d["open_stay"] == 1 and d["folder_kept"]
    assert call(base, f"/api/project?id={pid}", tok=tok)[1]["deleted"]
    assert sids(base, tok, tid) == {OLD, NEW}                                        # те же sid — в новом проекте
    assert (shop / "CLAUDE.md").exists() is False and shop.is_dir()                  # папка источника цела
    jd = transcripts.project_dir(str(p.cfg.data.parent / "home" / "projects" / "second"))
    assert (jd / f"{OLD}.jsonl").is_file() and (jd / f"{NEW}.jsonl").is_file()       # журналы лежат у получателя
    tr = chat_trash.listing(p.cfg.data)
    assert {x["sid"] for x in tr} == {OLD, NEW} and all(x["project"] == pid for x in tr)   # прежние — в корзине
    assert OTHER not in {x["sid"] for x in tr} and wins.windows()[0]["sid"] == OPEN        # чужой и открытый — на месте
    rec = call(base, f"/api/project/sessions?id={tid}", tok=tok)[1]["chats"]
    assert {c["title"] for c in rec} >= {"Цены конкурентов", "Описание товаров"}            # названия сохранились


def test_move_validation_and_failure_loses_nothing(server):
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    tid = second(base, tok)
    mv = {"id": pid, "mode": "move"}
    assert call(base, "/api/project/delete", {**mv, "target": pid}, tok)[0] == 400           # в себя нельзя
    assert call(base, "/api/project/delete", {**mv, "target": "pnone"}, tok)[0] == 404
    assert call(base, "/api/project/delete", mv, tok)[0] in (400, 404)                      # без цели
    nof = call(base, "/api/project/new", {"name": "Без", "no_folder": True}, tok)[1]["id"]
    assert call(base, "/api/project/delete", {**mv, "target": nof}, tok)[0] == 400           # у получателя нет папки
    call(base, "/api/project/update", {"id": tid, "archived": True}, tok)
    assert call(base, "/api/project/delete", {**mv, "target": tid}, tok)[0] == 400           # получатель в архиве
    call(base, "/api/project/update", {"id": tid, "archived": False}, tok)
    # в папке получателя лежит чужой журнал с тем же именем и другим размером — чат не переносим, чужое не трогаем
    jd = transcripts.project_dir(str(shop.parent / "second"))
    jd.mkdir(parents=True, exist_ok=True)
    (jd / f"{NEW}.jsonl").write_text("чужое содержимое другого размера\n" * 3, encoding="utf-8")
    code, d = call(base, "/api/project/delete", {**mv, "target": tid}, tok)
    assert code == 400 and "не перенёс" in d["error"] and "повторите" in d["error"]
    assert not call(base, f"/api/project?id={pid}", tok=tok)[1]["deleted"]                  # проект не удалён
    assert (jd / f"{NEW}.jsonl").read_text(encoding="utf-8").startswith("чужое")             # чужое не затёрто
    assert OLD in sids(base, tok, pid) | sids(base, tok, tid)                       # чаты на месте
    assert {x["sid"] for x in chat_trash.listing(p.cfg.data)} <= {OLD}                      # NEW в корзину не уходил


def test_move_failure_midway_is_safe_and_retry_completes(server, monkeypatch):
    p, base, _, pid, _ = server
    tok = p.auth.issue(1)
    tid = second(base, tok)
    real, boom = chat_move.copy_journal, {"left": 1}

    def flaky(f, dst_dir):
        if f.stem == NEW and boom["left"]:
            boom["left"] -= 1
            raise OSError("диск занят")
        return real(f, dst_dir)
    monkeypatch.setattr(chat_move, "copy_journal", flaky)
    code, d = call(base, "/api/project/delete", {"id": pid, "mode": "move", "target": tid}, tok)
    assert code == 400 and "диск занят" in d["error"]
    assert not call(base, f"/api/project?id={pid}", tok=tok)[1]["deleted"]
    assert {OLD, NEW} <= sids(base, tok, pid) | sids(base, tok, tid)                       # ни один чат не пропал
    code, d = call(base, "/api/project/delete", {"id": pid, "mode": "move", "target": tid}, tok)   # повтор
    assert code == 200 and sids(base, tok, tid) == {OLD, NEW}
    assert {x["sid"] for x in chat_trash.listing(p.cfg.data)} == {OLD, NEW}


def test_move_owner_only(server):
    p, base, _, pid, _ = server
    tid = second(base, p.auth.issue(1))
    body = {"id": pid, "mode": "move", "target": tid}
    for uid in (2, 3):
        assert call(base, "/api/project/delete", body, p.auth.issue(uid))[0] == 403
    assert not call(base, f"/api/project?id={pid}", tok=p.auth.issue(1))[1]["deleted"]
