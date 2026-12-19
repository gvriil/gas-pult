"""Один адрес «Перенести в проект…» для владельца и участника (0015, владелец 19.12: «подменю у всех как у хозяина»):
/api/chat/move узнаёт чат пространства по окну ``t:<имя>:@N``. Порядок безопасный: окно закрыто → копия журнала от
пользователя пространства и сверка → окно в новой папке с --resume → старый журнал в корзину чатов. Ошибка — чат на
прежнем месте. Обратный перенос («Отменить») — тот же адрес."""

from test_one_chat_delete import SID, chat  # noqa: F401
from test_tenant_testers import OWNER, call, wait, world  # noqa: F401

from gas_pult import spaces, tenants, transcripts


def new_project(w, name):
    code, d = call(w, "/api/project/new", {"name": name})
    assert code == 200, d
    return d


def journal_in(w, folder):
    root = w["root"] / "demo"
    return transcripts.project_dir(str(root / "home/projects" / folder), root / "config/claude") / f"{SID}.jsonl"


def test_member_moves_chat_to_other_project_and_back(chat):  # noqa: F811
    w = chat["w"]
    new_project(w, "Касса")
    code, r = call(w, "/api/chat/move", {"w": chat["wid"], "project": "s:demo:Касса"})
    assert code == 200 and r["project_name"] == "Касса" and r["from_name"] == "Меню", r
    assert r["id"].startswith("t:demo:@")
    assert journal_in(w, "Касса").is_file() and not journal_in(w, "Меню").exists()  # новое место; старый — в корзине
    # страховочная копия старого журнала — 30 дней в корзине, но в списке удалённых её нет (чат перенесён, не удалён)
    assert call(w, "/api/space/sessions")[1]["chat_trash"] == []
    hidden = list((w["root"] / "demo" / "trash" / "chats").glob("*__" + SID + "/.hidden"))
    assert len(hidden) == 1 and (hidden[0].parent / f"{SID}.jsonl").is_file()
    assert wait(lambda: tenants.tmux_of("demo").window(chat["raw"]) is None)  # прежнее окно закрыто
    new_raw = spaces.split(r["id"])[1]
    assert wait(lambda: (tenants.tmux_of("demo").window(new_raw) or {}).get("path", "").endswith("/Касса"))
    # «Отменить» — обратно тем же адресом: журнал в старом проекте на месте, в корзину уходит копия новой
    code, back = call(w, "/api/chat/move", {"w": r["id"], "project": "s:demo:Меню"})
    assert code == 200 and back["project_name"] == "Меню", back
    assert journal_in(w, "Меню").is_file() and not journal_in(w, "Касса").exists()


def test_move_refusals_keep_everything_in_place(chat):  # noqa: F811
    w = chat["w"]
    new_project(w, "Касса")
    for bad, why in (({"project": "s:demo:Меню"}, "уже в этом проекте"), ({"project": "s:other:Меню"}, None),
                     ({"project": "owner-project"}, None), ({"project": "s:demo:Нет-такого"}, None)):
        code, d = call(w, "/api/chat/move", {"w": chat["wid"], **bad})
        assert code in (400, 404), (bad, code, d)
        if why:
            assert why in d["error"]
    for foreign in (w["owner_w"], w["other_w"]):
        assert call(w, "/api/chat/move", {"w": foreign, "project": "s:demo:Касса"})[0] in (400, 404)
    assert journal_in(w, "Меню").is_file() and tenants.tmux_of("demo").window(chat["raw"]) is not None
    assert call(w, "/api/chat/move", {"w": chat["wid"], "cancel": True})[1] == {"cancelled": False}


def test_failure_after_close_reopens_chat_on_old_place(chat, monkeypatch):  # noqa: F811
    from gas_pult import space_sessions
    w = chat["w"]
    new_project(w, "Касса")

    def boom(*a, **k):
        raise RuntimeError("диск пространства полон")
    monkeypatch.setattr(space_sessions, "move_journal", boom)
    code, d = call(w, "/api/chat/move", {"w": chat["wid"], "project": "s:demo:Касса"})
    assert code == 400 and "не перенёс" in d["error"] and "остался на месте" in d["error"], d
    assert journal_in(w, "Меню").is_file() and not journal_in(w, "Касса").exists()
    assert wait(lambda: any(x.get("path", "").endswith("/Меню") for x in tenants.tmux_of("demo").windows()))


def test_existing_journal_in_target_stops_move_without_loss(chat):  # noqa: F811
    w = chat["w"]
    new_project(w, "Касса")
    target = journal_in(w, "Касса")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('{"type":"user","message":{"content":"чужое"}}\n')                  # тот же id уже занят
    code, d = call(w, "/api/chat/move", {"w": chat["wid"], "project": "s:demo:Касса"})
    assert code == 400 and "уже есть журнал" in d["error"], d
    assert journal_in(w, "Меню").is_file() and "чужое" in target.read_text()               # ничего не затёрто
    assert tenants.tmux_of("demo").window(chat["raw"]) is not None                         # окно не закрывали


def test_owner_moves_space_chat_and_own_path_is_unchanged(chat, monkeypatch):  # noqa: F811
    w = chat["w"]
    new_project(w, "Касса")
    seen = []
    monkeypatch.setattr(type(w["p"]), "move_api", lambda self, *a, **k: seen.append(a) or {"ok": True})
    code, r = call(w, "/api/chat/move", {"w": chat["wid"], "project": "s:demo:Касса"}, who=OWNER)
    assert code == 200 and r["project_name"] == "Касса" and not seen
    code, r = call(w, "/api/chat/move", {"w": w["owner_w"], "project": "p-1"}, who=OWNER)   # чат владельца — как раньше
    assert code == 200 and r == {"ok": True} and seen


def test_panel_offers_move_for_space_chat_with_undo():
    from pathlib import Path
    src = Path(__file__).parent.parent / "src/gas_pult"
    menu = (src / "web/js/sheets.js").read_text(encoding="utf-8")
    assert "(s.own || s.space)" in menu and "!s.space &&" not in menu.split("Перенести в проект")[0][-400:]
    js = (src / "web/js/chatmove.js").read_text(encoding="utf-8")
    assert "p.space === s.space" in js and "undoBar(" in js and 'project: d.from' in js         # «Отменить» — обратно


def test_undo_works_right_after_move_even_if_window_reports_other_id(chat):  # noqa: F811
    """Сразу после переноса «живой» id окна ещё не тот, что в журнале (Claude Code при --resume создаёт свой) —
    «Отменить» всё равно находит журнал и работает (было: «у чата ещё нет разговора»)."""
    w = chat["w"]
    new_project(w, "Касса")
    r = call(w, "/api/chat/move", {"w": chat["wid"], "project": "s:demo:Касса"})[1]
    raw = spaces.split(r["id"])[1]
    tenants.tmux_of("demo").set_sid(raw, "99999999-9999-4999-8999-999999999999")      # метка окна — не id журнала
    code, back = call(w, "/api/chat/move", {"w": r["id"], "project": "s:demo:Меню"})
    assert code == 200 and back["project_name"] == "Меню", back
    assert journal_in(w, "Меню").is_file() and not journal_in(w, "Касса").exists()
    assert tenants.tmux_of("demo").window(spaces.split(back["id"])[1])["sid"] == SID    # метка нового окна — сразу


def test_undo_right_after_move_when_pult_cannot_yet_read_new_journal(chat, monkeypatch):  # noqa: F811
    """Финальный прогон: у только что скопированного журнала группа pult-ro ставится таймером раз в 30 с — «Отменить»
    сразу после переноса не видело файл («у чата ещё нет разговора»). Теперь права выставляет сам перенос, а наличие
    журнала проверяется и от имени пространства."""
    import pathlib
    w = chat["w"]
    new_project(w, "Касса")
    r = call(w, "/api/chat/move", {"w": chat["wid"], "project": "s:demo:Касса"})[1]
    real = pathlib.Path.is_file
    hide = str(journal_in(w, "Касса"))
    monkeypatch.setattr(pathlib.Path, "is_file", lambda self: False if str(self) == hide else real(self))
    code, back = call(w, "/api/chat/move", {"w": r["id"], "project": "s:demo:Меню"})
    assert code == 200 and back["project_name"] == "Меню", back


def test_move_script_gives_pult_group_access_and_keeps_existing_dir_mode(monkeypatch):
    from gas_pult import space_sessions, tenants
    seen = []
    monkeypatch.setattr(space_sessions, "sh", lambda slug, script, timeout=30: seen.append(script) or "")
    paths = {"claude": pathlib_path("/c"), "home": pathlib_path("/h")}
    monkeypatch.setattr(tenants, "paths", lambda slug, base=None: paths)
    space_sessions.move_journal("demo", "Меню", "Касса", SID)
    script = seen[0]
    assert "chgrp -- pult-ro" in script and "chmod g+rxs" in script and "chmod g+r " in script
    assert "chmod 700" not in script                                     # права уже существующей папки не сужаем


def pathlib_path(p):
    import pathlib
    return pathlib.Path(p)
