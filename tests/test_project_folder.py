"""ID проекта не зависит от папки (пакет В, §2; docs/PROJECT_IDS.md): новый проект — случайный постоянный id «pr…»;
одноимённые не смешиваются; проект бывает без папки; «Привязать к папке» / «Отвязать» не меняют id и не теряют чаты;
проект ищется по пути, а не по хэшу; старые ключи не тронуты. Синтетические данные (фикстура test_project_chats)."""

import json

from test_project_chats import NEW, OLD, call
from test_project_chats import server as server


def sids(base, tok, pid):
    return {c["sid"] for c in call(base, f"/api/project/sessions?id={pid}", tok=tok)[1]["chats"]}


def ids(base, tok):
    return {x["id"] for x in call(base, "/api/projects", tok=tok)[1]["projects"]}


def test_new_projects_get_random_ids_and_same_names_do_not_mix(server):
    p, base, _, shop_pid, _ = server
    tok = p.auth.issue(1)
    a = call(base, "/api/project/new", {"name": "Кофейня", "folder": "coffee-a"}, tok)[1]
    b = call(base, "/api/project/new", {"name": "Кофейня", "folder": "coffee-b"}, tok)[1]
    assert a["id"].startswith("pr") and b["id"].startswith("pr") and a["id"] != b["id"] and a["id"] != shop_pid
    assert {a["id"], b["id"], shop_pid} <= ids(base, tok)
    assert sids(base, tok, a["id"]) == sids(base, tok, b["id"]) == set()            # у каждого свои чаты (пока пусто)
    rec = json.loads((p.cfg.data / "projects.json").read_text(encoding="utf-8"))["projects"]
    assert rec[a["id"]]["path"] != rec[b["id"]]["path"] and rec[a["id"]]["name"] == rec[b["id"]]["name"] == "Кофейня"
    assert shop_pid in rec                                                           # старый ключ на месте


def test_project_without_folder_lives_and_blocks_only_chat_start(server):
    p, base, _, _, _ = server
    tok = p.auth.issue(1)
    code, d = call(base, "/api/project/new", {"name": "Идея", "no_folder": True}, tok)
    assert code == 200 and d["id"].startswith("pr") and d["no_folder"] and d["path"] == ""
    row = next(x for x in call(base, "/api/projects", tok=tok)[1]["projects"] if x["id"] == d["id"])
    assert row["no_folder"] and row["chats"] == 0 and row["folder"] == ""            # виден в списке, без чатов
    assert call(base, f"/api/project?id={d['id']}", tok=tok)[0] == 200
    code, r = call(base, "/api/project/session", {"id": d["id"]}, tok)
    assert code == 400 and "Привязать к папке" in r["error"]                         # чат не стартует, понятно почему
    assert call(base, "/api/project/about", {"id": d["id"], "about": "Черновик"}, tok)[0] == 200
    assert call(base, "/api/project/about", {"id": d["id"], "instructions": "x"}, tok)[0] == 400
    assert call(base, "/api/project/new", {"name": "Х", "no_folder": True, "instructions": "x"}, tok)[0] == 400
    assert call(base, "/api/projects", tok=tok)[0] == 200                            # синхронизация не ломается


def test_bind_preview_apply_unbind_keep_id_and_chats(server, tmp_path):
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    before = sids(base, tok, pid)
    assert {OLD, NEW} <= before
    rec0 = (p.cfg.data / "projects.json").read_text(encoding="utf-8")
    code, pv = call(base, "/api/project/bind", {"id": pid, "folder": "other", "create": True}, tok)   # предпросмотр
    assert code == 200 and not pv["applied"] and pv["to"].endswith("/other") and pv["chats_lost"] == 0
    assert pv["create"] and not (shop.parent / "other").exists()                                  # папку не создали
    assert pv["conflict"] == "" and pv["kept_folders"] and pv["chats_after"] >= pv["chats_before"]
    assert (p.cfg.data / "projects.json").read_text(encoding="utf-8") == rec0                   # ничего не записано
    n_projects = len(ids(base, tok))
    code, r = call(base, "/api/project/bind", {"id": pid, "folder": "other", "create": True, "apply": True}, tok)
    assert code == 200 and r["applied"] and r["id"] == pid and (shop.parent / "other").is_dir()
    info = call(base, f"/api/project?id={pid}", tok=tok)[1]
    assert info["path"].endswith("/other") and info["id"] == pid                      # папка новая, id тот же
    assert sids(base, tok, pid) >= before                                              # ни один чат не пропал
    p.projects.sync([str(shop), str(shop.parent / "other")], [], None)                 # синхронизация не плодит дубли
    assert len(ids(base, tok)) == n_projects
    code, r = call(base, "/api/project/bind", {"id": pid, "folder": "", "apply": True}, tok)  # «Отвязать»
    assert code == 200 and r["to"] == "" and pid in ids(base, tok)
    assert sids(base, tok, pid) >= before  # чаты остались
    assert call(base, f"/api/project?id={pid}", tok=tok)[1]["no_folder"] is True
    code, _ = call(base, "/api/project/bind", {"id": pid, "folder": "shop", "apply": True}, tok)  # обратно
    assert code == 200 and call(base, f"/api/project?id={pid}", tok=tok)[1]["path"].endswith("/shop")


def test_bind_conflict_missing_folder_and_roles(server):
    p, base, _, pid, shop = server
    tok = p.auth.issue(1)
    other = call(base, "/api/project/new", {"name": "Второй", "folder": "second"}, tok)[1]
    code, pv = call(base, "/api/project/bind", {"id": other["id"], "folder": "shop"}, tok)
    assert code == 200 and pv["conflict"]                                              # занята — видно в предпросмотре
    assert call(base, "/api/project/bind", {"id": other["id"], "folder": "shop", "apply": True}, tok)[0] == 400
    assert call(base, "/api/project/bind", {"id": pid, "folder": "net-takoj"}, tok)[0] == 400   # нет и не создаём
    assert call(base, "/api/project/bind", {"id": pid, "folder": "../etc"}, tok)[0] == 400
    body = {"id": pid, "folder": "created-here", "create": True, "apply": True}
    code, _ = call(base, "/api/project/bind", body, tok)
    assert code == 200 and (shop.parent / "created-here").is_dir()
    for uid in (2, 3):
        assert call(base, "/api/project/bind", {"id": pid, "folder": "shop"}, p.auth.issue(uid))[0] == 403
