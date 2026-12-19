"""Корзина пространства: чат удалённого проекта возвращается вместе с проектом — одним действием."""

from test_tenant_testers import call, world  # noqa: F401

from gas_pult import space_sessions, transcripts

SID = "44444444-4444-4444-8444-444444444444"


def test_chat_comes_back_with_its_project(world):  # noqa: F811
    w, root = world, world["root"]
    assert call(w, "/api/new", {"i": 0, "name": "Меню"})[0] == 200
    path = root / "demo" / "home" / "projects" / "Меню"
    jdir = transcripts.project_dir(str(path), root / "demo" / "config/claude")
    jdir.mkdir(parents=True)
    (jdir / f"{SID}.jsonl").write_text('{"type":"user","message":{"content":"составь меню на зиму"}}\n')
    (path / "menu.txt").write_text("суп\n")
    assert call(w, "/api/space/trash", {"kind": "chat", "folder": "Меню", "sid": SID, "w": ""})[0] == 200
    assert call(w, "/api/space/trash", {"kind": "project", "folder": "Меню"})[0] == 200
    assert not path.exists()
    tid = space_sessions.chat_trash_list("demo")[0]["id"]
    code, r = call(w, "/api/chat/restore", {"id": tid})                 # раньше: 400 «сначала верните проект»
    assert code == 200 and r["project_restored"] == "Меню", r
    assert (path / "menu.txt").exists() and (jdir / f"{SID}.jsonl").exists()
    assert not space_sessions.chat_trash_list("demo") and not space_sessions.trash_list("demo")


def test_chat_without_any_project_in_trash_still_refuses(world):  # noqa: F811
    w, root = world, world["root"]
    assert call(w, "/api/new", {"i": 0, "name": "Меню"})[0] == 200
    path = root / "demo" / "home" / "projects" / "Меню"
    jdir = transcripts.project_dir(str(path), root / "demo" / "config/claude")
    jdir.mkdir(parents=True)
    (jdir / f"{SID}.jsonl").write_text('{"type":"user","message":{"content":"привет всем"}}\n')
    assert call(w, "/api/space/trash", {"kind": "chat", "folder": "Меню", "sid": SID, "w": ""})[0] == 200
    import shutil
    shutil.rmtree(path)                                                  # проекта нет и в корзине его нет
    tid = space_sessions.chat_trash_list("demo")[0]["id"]
    code, r = call(w, "/api/chat/restore", {"id": tid})
    assert code == 400 and "вернуть чат некуда" in str(r)
