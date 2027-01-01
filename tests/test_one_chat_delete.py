"""Один адрес «Удалить чат» и «Вернуть» для владельца и участника (0015, владелец 19.12: «один обработчик на действие»):
/api/chat/delete и /api/chat/restore сами находят, где чат — у владельца или в пространстве. Участнику — только своё
пространство; окно владельца и чужого пространства — «нет». Дубль /api/space/chat/restore убран (панель на едином
адресе); /api/space/trash убран вместе с переводом проектов (/api/project/delete)."""

from pathlib import Path

import pytest
from fakeproc import guard
from test_tenant_testers import OWNER, call, wait, world  # noqa: F401

from gas_pult import access, api_spec, spaces, tenants, transcripts

_JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js"
MOVED = "".join((_JS / f"{n}.js").read_text(encoding="utf-8")   # вынесено из ядра
                for n in ("spaceviews", "tourrun", "focusviews", "connviews", "voicecards", "accountviews",
                          "setupviews"))

SID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def chat(world, monkeypatch, tmp_path):  # noqa: F811
    w, root = world, world["root"]
    fake = tmp_path / "bin3" / "claude"
    fake.parent.mkdir()
    fake.write_text("#!/usr/bin/env bash\necho \"args: $*\"\nwhile true; do printf '❯ '; IFS= read -r line || exit 0; "
                    "case \"$line\" in /exit) exit 0;; *) echo \"got: $line\";; esac; done\n")
    guard(fake)
    fake.chmod(0o755)
    monkeypatch.setattr(tenants, "command", lambda t, base="claude", base_root=None, **kw: str(fake))
    monkeypatch.setattr(type(w["p"].pult), "QUIT_WAIT", 3.0)
    code, d = call(w, "/api/new", {"i": 0, "name": "Меню"})
    assert code == 200, d
    path = root / "demo" / "home" / "projects" / "Меню"
    jdir = transcripts.project_dir(str(path), root / "demo" / "config/claude")
    jdir.mkdir(parents=True)
    (jdir / f"{SID}.jsonl").write_text('{"type":"user","message":{"content":"составь меню"}}\n')
    raw = spaces.split(d["id"])[1]
    assert wait(lambda: tenants.tmux_of("demo").window(raw) is not None)
    tenants.tmux_of("demo").set_sid(raw, SID)          # у нового окна своя метка сессии — журнал разговора этой метки
    return {"w": w, "wid": d["id"], "raw": raw, "jfile": jdir / f"{SID}.jsonl", "path": path}


def test_member_deletes_and_restores_own_chat_through_one_address(chat):
    w = chat["w"]
    code, r = call(w, "/api/chat/delete", {"id": "s:demo:Меню", "sid": SID})   # завершённый чат — по проекту
    assert code == 200 and r["kind"] == "chat" and r["keep_days"] == 30, r
    assert not chat["jfile"].exists() and chat["path"].is_dir()      # журнал в корзине, папка на месте
    trash = call(w, "/api/space/sessions")[1]["chat_trash"]
    assert [x["sid"] for x in trash] == [SID]
    code, _ = call(w, "/api/chat/restore", {"id": trash[0]["id"]})
    assert code == 200 and chat["jfile"].exists()
    assert call(w, "/api/chat/restore", {"id": trash[0]["id"]})[0] == 400                 # второй раз — записи нет


def test_member_deletes_open_window_by_id(chat):
    w = chat["w"]
    code, r = call(w, "/api/chat/delete", {"w": chat["wid"], "sid": SID})
    assert code == 200 and r["kind"] == "chat", r
    assert wait(lambda: tenants.tmux_of("demo").window(chat["raw"]) is None) and not chat["jfile"].exists()


def test_member_cannot_reach_foreign_chat(chat):
    w = chat["w"]
    for bad in ({"w": w["owner_w"]}, {"w": w["other_w"]}, {"id": "s:other:Меню", "sid": SID},
                {"id": "owner-project", "sid": SID}, {"id": "s:demo:../x", "sid": SID}):
        code, _ = call(w, "/api/chat/delete", bad)
        assert code in (400, 404), bad
    assert chat["jfile"].exists() and call(w, "/api/chat/restore", {"id": "owner-trash-id"})[0] in (400, 404)


def test_owner_reaches_space_chat_and_own_path_is_unchanged(chat, monkeypatch):
    w = chat["w"]
    seen = []
    monkeypatch.setattr(type(w["p"]), "chat_delete", lambda self, *a, **k: seen.append(a) or {"ok": True})
    code, r = call(w, "/api/chat/delete", {"w": chat["wid"], "sid": SID}, who=OWNER)   # владелец — в любое
    assert code == 200 and r["kind"] == "chat" and not seen
    code, r = call(w, "/api/chat/delete", {"w": w["owner_w"], "sid": SID}, who=OWNER)   # свой чат — прежний
    assert code == 200 and r == {"ok": True} and seen and seen[0][0] == w["owner_w"]


def test_panel_uses_the_one_address_for_chats():
    from pathlib import Path
    js = (Path(__file__).parent.parent / "src/gas_pult/web/js/spacedel.js").read_text(encoding="utf-8")
    assert '"/api/chat/delete"' in js and '{ url: "/api/chat/restore" }' in js and "/api/space/chat/restore" not in js
    gone = "/api/space/chat/restore"
    assert gone not in access.SPACE_OK and gone not in api_spec.scan()
    html = (Path(__file__).parent.parent / "src/gas_pult/web/index.html").read_text(encoding="utf-8") + MOVED
    assert 'api("/api/chat/restore", ssBody(slug' in html and "/api/space/chat/restore" not in html


def test_one_trash_list_for_member_and_owner(chat):
    w = chat["w"]
    assert call(w, "/api/chat/trash")[1]["trash"] == []
    assert call(w, "/api/chat/delete", {"id": "s:demo:Меню", "sid": SID})[0] == 200
    d = call(w, "/api/chat/trash")[1]                                       # тот же вид, что у владельца
    assert d["keep_days"] == 30 and d["hidden"] == [] and d["warn_days"] == 3
    (x,) = d["trash"]
    assert x["sid"] == SID and x["project"] == "s:demo:Меню" and x["project_name"] == "Меню" and x["days_left"] == 30
    assert x["warn"] is False and x["title"] and x["at"]
    # владелец: свой список не содержит чужого, а с ``space`` — корзина пространства
    assert all(i["sid"] != SID for i in call(w, "/api/chat/trash", who=OWNER)[1]["trash"])
    assert [i["sid"] for i in call(w, "/api/chat/trash?space=demo", who=OWNER)[1]["trash"]] == [SID]
    assert call(w, "/api/chat/restore", {"id": x["id"]})[0] == 200 and call(w, "/api/chat/trash")[1]["trash"] == []
    assert chat["jfile"].exists()


def test_panel_offers_trash_command_in_space():
    from pathlib import Path
    html = (Path(__file__).parent.parent / "src/gas_pult/web/index.html").read_text(encoding="utf-8") + MOVED
    assert '(own || rw && !FOCUS) && { id: "trash"' in html


AGY_CID = "22222222-2222-4222-8222-222222222222"


def test_gemini_chat_delete_goes_to_trash_and_restore_reopens_it(chat, monkeypatch):
    """Финальный прогон alexey-354: удаление чата Gemini (agy) не давало записи в корзине. Разговор лежит в истории agy
    (данные не двигаем) — в корзине метка на 30 дней, «Вернуть» открывает окно agy с тем же разговором."""
    from gas_pult import space_agy
    w = chat["w"]
    tm = tenants.tmux_of("demo")
    tm.run("set-option", "-w", "-t", chat["raw"], "@gas_pult", space_agy.MARK)         # окно — Gemini
    tm.set_sid(chat["raw"], AGY_CID)
    opened = []
    monkeypatch.setattr(space_agy, "new_window",
                        lambda slug, name, path, sid="", **k: opened.append((name, path, sid)) or "@77")
    code, r = call(w, "/api/chat/delete", {"w": chat["wid"]})
    assert code == 200 and r["kind"] == "chat" and r["agy"] is True and r["id"] and r["keep_days"] == 30, r
    assert wait(lambda: tm.window(chat["raw"]) is None)
    assert chat["jfile"].exists()                                  # журнал Claude этой папки не тронут
    trash = call(w, "/api/chat/trash")[1]["trash"]
    assert [x["sid"] for x in trash] == [AGY_CID] and trash[0]["agy"] is True and trash[0]["project"] == "s:demo:Меню"
    assert call(w, "/api/space/sessions")[1]["chat_trash"][0]["agy"] is True
    code, back = call(w, "/api/chat/restore", {"id": trash[0]["id"]})
    assert code == 200 and back["agy"] is True and back["id"] == "t:demo:@77" and back["sid"] == AGY_CID, back
    assert opened and opened[0][2] == AGY_CID and opened[0][1].endswith("/Меню")
    assert call(w, "/api/chat/trash")[1]["trash"] == []   # метка убрана
    assert call(w, "/api/chat/restore", {"id": trash[0]["id"]})[0] == 400   # второй раз — записи нет


def test_gemini_window_without_conversation_is_just_closed(chat):
    from gas_pult import space_agy
    w = chat["w"]
    tm = tenants.tmux_of("demo")
    tm.run("set-option", "-w", "-t", chat["raw"], "@gas_pult", space_agy.MARK)
    tm.set_sid(chat["raw"], "")
    code, r = call(w, "/api/chat/delete", {"w": chat["wid"]})
    assert code == 200 and r.get("empty") is True and r["id"] is None


def test_gemini_restore_brings_back_chain_of_previous_agents(chat, monkeypatch):
    """Б3: «Вернуть» чат Gemini — лента как была: цепочка сессий прежних агентов (Claude до смены) и метка prev."""
    import json

    from gas_pult import space_agy
    w = chat["w"]
    tm = tenants.tmux_of("demo")
    tm.run("set-option", "-w", "-t", chat["raw"], "@gas_pult", space_agy.MARK)
    tm.set_sid(chat["raw"], AGY_CID)
    tm.set_prev(chat["raw"], SID)
    chain = ["33333333-3333-4333-8333-333333333333", SID]                      # последняя — prev окна
    data = w["p"].cfg.data
    (data / w["p"].CHAINS).write_text(json.dumps({chat["wid"]: chain}))
    made = []

    def reopen(slug, name, path, sid="", **k):
        raw = tm.new_window(name, path, "sleep 600", mark=space_agy.MARK, **({"sid": sid} if sid else {}))
        made.append(raw)
        return raw
    monkeypatch.setattr(space_agy, "new_window", reopen)
    assert call(w, "/api/chat/delete", {"w": chat["wid"]})[0] == 200
    (x,) = call(w, "/api/space/sessions")[1]["chat_trash"]
    assert x["agy"] is True and x["chain"] == chain       # цепочка — в метке корзины
    code, back = call(w, "/api/chat/restore", {"id": x["id"]})
    assert code == 200 and back["id"] == f"t:demo:{made[0]}", back
    assert json.loads((data / w["p"].CHAINS).read_text())[back["id"]] == chain          # цепочка восстановлена
    assert wait(lambda: (tm.window(made[0]) or {}).get("prev") == chain[-1])               # и метка @gas_pult_prev
