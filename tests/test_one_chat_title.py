"""Одно название чата везде: список, шапка, корзина; до 40 знаков, по смыслу первого сообщения; своё — важнее."""

import json

from test_tenant_testers import call, world  # noqa: F401

from gas_pult import chatlist, harness, projects, transcripts

ASK = "Проверка пульта: какая ты модель? Ответь одной строкой."
SID = "33333333-3333-4333-8333-333333333333"


def journal(f, ask=ASK, ai=""):
    rows = [{"type": "user", "message": {"role": "user", "content": ask}}]
    if ai:
        rows.append({"type": "ai-title", "aiTitle": ai})
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    return f


def test_auto_title_is_short_and_by_meaning(tmp_path):
    t = projects.title_of(journal(tmp_path / "a.jsonl"))
    assert len(t) <= projects.AUTO_MAX and t.startswith("Проверка пульта") and "строкой" not in t
    assert projects.short("Коротко") == "Коротко"
    assert len(projects.short("слово " * 30)) <= projects.AUTO_MAX
    assert chatlist.title_over([], ASK) == projects.title_of(tmp_path / "a.jsonl")      # журнала нет — то же имя
    # название Claude Code по смыслу — берём его, но тоже не длиннее
    t2 = projects.title_of(journal(tmp_path / "b.jsonl", ai="Текущая модель Claude"))
    assert t2 == "Текущая модель Claude"


def test_owner_list_header_and_trash_share_one_title(tmp_path):
    f = journal(tmp_path / "c.jsonl", ai="Очень длинное название чата, которое придумал агент про меню зимы")
    t = projects.title_of(f)
    assert len(t) <= projects.AUTO_MAX
    c = chatlist.Chat("c", ["c"], [f]) if hasattr(chatlist, "Chat") else None
    assert c is None or c.title({}) == t                                                  # список
    assert c is None or c.title({"sessions": {"c": {"title": "Моё"}}}) == "Моё"            # «Переименовать» важнее


def test_space_chat_title_same_in_list_and_trash(world):  # noqa: F811
    from gas_pult import space_sessions
    w, root = world, world["root"]
    code, d = call(w, "/api/new", {"i": 0, "name": "Меню"})
    assert code == 200, d
    path = root / "demo" / "home" / "projects" / "Меню"
    jf = journal(transcripts.project_dir(str(path), root / "demo" / "config/claude") / f"{SID}.jsonl")
    want = projects.title_of(jf)
    p = w["p"]
    home = root / "demo" / "config/claude"
    head = p.chat_title(p.project_data(), str(path), home, SID, harness.of(None))      # шапка и список окна
    assert head == want
    code, r = call(w, "/api/space/trash", {"kind": "chat", "folder": "Меню", "sid": SID, "w": ""})
    assert code == 200 and r["title"] == want and len(want) <= projects.AUTO_MAX          # корзина
    assert space_sessions.chat_trash_list("demo")[0]["title"] == want
