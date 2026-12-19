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


def folders(w, who=None):
    kw = {"who": who} if who is not None else {}
    d = call(w, "/api/projects", **kw)[1]
    rows = d.get("projects", []) + d.get("space_projects", [])
    return [x["folder"] if "folder" in x else x.get("name") for x in rows if str(x.get("id", "")).startswith("s:")]


def test_project_list_is_fresh_right_after_delete_and_restore(chat):  # noqa: F811
    """Финальный прогон alexey-354: удалённый проект ещё ~20 с оставался в /api/projects (кэш списка папок
    пространства). Сразу после удаления, возврата и переноса список — свежий, и у участника, и у владельца."""
    w = chat["w"]
    call(w, "/api/project/new", {"name": "Касса"})
    assert {"Меню", "Касса"} <= set(folders(w))                                        # список прогрет и закэширован
    assert {"Меню", "Касса"} <= set(folders(w, OWNER))
    assert call(w, "/api/project/delete", {"id": "s:demo:Касса", "mode": "all"})[0] == 200
    assert "Касса" not in folders(w) and "Меню" in folders(w)                         # сразу, не через 20 секунд
    tr = call(w, "/api/space/sessions")[1]["trash"]
    assert call(w, "/api/space/restore", {"id": tr[0]["id"]})[0] == 200
    assert "Касса" in folders(w)                                                      # вернули — сразу виден
    assert call(w, "/api/project/delete", {"id": "s:demo:Касса", "mode": "all"}, who=OWNER)[0] == 200   # владелец
    assert "Касса" not in folders(w, OWNER) and "Касса" not in folders(w)


def test_panel_drops_only_the_deleted_row():
    from pathlib import Path
    js = Path(__file__).parent.parent / "src/gas_pult/web/js"
    sd, pd = (js / "spacedel.js").read_text(encoding="utf-8"), (js / "projdelete.js").read_text(encoding="utf-8")
    assert "projData = null" not in sd and "projData = null" not in pd                 # весь список не сбрасываем
    assert "projects.filter((x) => x.id !== p.id)" in sd and "projects.filter((x) => x.id !== p.id)" in pd


def test_restored_project_returns_to_its_place_not_first(chat):  # noqa: F811
    """Финальный прогон: вернувшийся проект вставал первым (корзина метит удаление через touch — «changed» = время
    удаления). Теперь прежнее время папки сохраняется в корзине и возвращается при «Вернуть»."""
    import os
    import time
    w = chat["w"]
    for name in ("Старый", "Новый"):
        call(w, "/api/project/new", {"name": name})
    base = w["root"] / "demo" / "home" / "projects"
    now = time.time()
    os.utime(base / "Старый", (now - 7 * 86400, now - 7 * 86400))
    os.utime(base / "Новый", (now - 3600, now - 3600))
    os.utime(base / "Меню", (now - 86400, now - 86400))
    os.utime(chat["path"], (now - 86400, now - 86400))
    from gas_pult import space_projects
    space_projects.forget("demo")
    before = folders(w)
    assert before.index("Новый") < before.index("Меню") < before.index("Старый"), before
    assert call(w, "/api/project/delete", {"id": "s:demo:Старый", "mode": "all"})[0] == 200
    tr = call(w, "/api/space/sessions")[1]["trash"]
    assert call(w, "/api/space/restore", {"id": tr[0]["id"]})[0] == 200
    after = folders(w)
    assert after == before, (before, after)                                       # на своём месте, не первым
    assert abs(os.stat(base / "Старый").st_mtime - (now - 7 * 86400)) < 3         # время папки — прежнее
    assert not list((w["root"] / "demo" / "trash" / "sessions").glob("*.mtime"))   # метка убрана
