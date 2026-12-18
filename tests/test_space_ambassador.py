"""Амбассадор пространства (владелец 18.12): «новый уровень пользователя, расширенный по отношению к тестировщику…
доступно изменение модели в пространстве, к которому у него есть доступ; изменение уровня — через веб-интерфейс
/users».

Проверяем: уровень хранится у человека с пространством (по умолчанию — тестировщик), смена роли его не сбрасывает,
другое пространство — сбрасывает; назначает только владелец (``/api/people/level``); тестировщику смена модели —
403 code=space, как раньше; амбассадору — список поставщиков и моделей своего пространства (Claude — только после
входа владельца, ключ API — только если файл настроек читает пространство) и перезапуск чата с тем же разговором
(``--resume`` его журнала, ``--model``); чужое окно — 404; выбор не из списка — 400; админ модель не меняет.

Стенд — ``world`` из tests/test_tenant_testers.py: настоящие серверы tmux по коротким сокетам, поддельный «claude».
"""

import json

import pytest
from test_tenant_testers import MEMBER, OWNER, TESTER, call, open_tester_session, q, wait, world  # noqa: F401

from gas_pult import models, people, spaces, tenants, transcripts

ADMIN = 7109
SID = "0000aaaa-1111-4bbb-8ccc-222233334444"


def set_meta(w, slug, **kw):
    f = w["root"] / slug / tenants.META
    f.write_text(json.dumps({**json.loads(f.read_text()), **kw}))


def with_profile(w, monkeypatch):
    """Команда запуска — поддельный «claude», но с поставщиком окна (как у настоящей ``tenants.command``)."""
    used = []
    fake = w["p"].cfg.claude
    monkeypatch.setattr(tenants, "command", lambda t, base="claude", base_root=None, profile="":
                        used.append(profile) or str(fake))
    return used


def raw_win(wid):
    slug, raw = spaces.split(wid)
    return next((x for x in tenants.tmux_of(slug).windows() if x["id"] == raw), None)


def test_level_default_set_kept_and_reset(tmp_path):
    p = people.People(tmp_path / "people.json", [1])
    p.add(5, "member", "Тест", tenant="demo")
    p.add(6, "member", "Без пространства")
    assert p.level(5) == "tester" and p.level(6) is None and p.level(1) is None
    assert p.set_level(5, "ambassador") == "ambassador" and p.level(5) == "ambassador"
    p.add(5, "viewer", "Тест")                                   # смена роли — уровень остаётся
    assert p.level(5) == "ambassador"
    p.add(5, "member", "Тест", tenant="other")                   # другое пространство — снова тестировщик
    assert p.level(5) == "tester"
    p.set_level(5, "ambassador")
    p.set_level(5, "tester")                                     # уровень по умолчанию — без поля в записи
    assert "level" not in p._get(5) and p.level(5) == "tester"
    for uid, lv, why in ((6, "ambassador", "пространством"), (5, "boss", "уровень"), (99, "ambassador", "нет")):
        with pytest.raises(ValueError, match=why):
            p.set_level(uid, lv)


def test_level_virtual_link_is_tester(tmp_path):
    p = people.People(tmp_path / "people.json", [1])
    p.virtual = lambda uid: {"role": "member", "tenant": "demo"} if uid == -5 else None
    assert p.level(-5) == "tester"


def test_command_profile_override(tmp_path):
    root = tmp_path / "tenants"
    root.mkdir()
    t = {"slug": "demo-1", "jurisdiction": "", "profile": "openrouter"}
    assert "/profiles/openrouter.json" in tenants.command(t, base_root=root)
    assert f"--settings {root}/demo-1/config/profiles/zai.json" in tenants.command(t, base_root=root, profile="zai")
    with pytest.raises(ValueError, match="ручного входа"):
        tenants.command(t, base_root=root, profile="claude")      # подписка — только после входа владельца
    assert "--settings" not in tenants.command({**t, "claude_login": True}, base_root=root, profile="claude")


def test_level_set_only_by_owner_in_users(world):  # noqa: F811
    w, p = world, world["p"]
    p.people.add(ADMIN, "admin", "Админ")
    p.people.accept(ADMIN)
    p.people.set_country(ADMIN, chosen="NL")
    w["tok"][ADMIN] = p.auth.issue(ADMIN)
    code, d = call(w, "/api/people", who=OWNER)
    rows = {x["id"]: x for x in d["people"]}
    assert code == 200 and rows[TESTER]["level"] == "tester" and "level" not in rows[MEMBER]
    for who in (ADMIN, MEMBER, TESTER):
        assert call(w, "/api/people/level", {"id": TESTER, "level": "ambassador"}, who=who)[0] == 403
    code, d = call(w, "/api/people/level", {"id": TESTER, "level": "ambassador"}, who=OWNER)
    assert code == 200 and {x["id"]: x for x in d["people"]}[TESTER]["level"] == "ambassador"
    assert p.people.level(TESTER) == "ambassador"
    code, d = call(w, "/api/people/level", {"id": MEMBER, "level": "ambassador"}, who=OWNER)
    assert code == 400 and "пространством" in d["error"]
    assert call(w, "/api/people/level", {"id": OWNER, "level": "ambassador"}, who=OWNER)[0] == 400
    assert call(w, "/api/meta")[1]["space"]["level"] == "ambassador"      # панель тестировщика знает свой уровень


def test_tester_403_ambassador_lists_own_space(world, monkeypatch):  # noqa: F811
    w = world
    wid = open_tester_session(w)
    assert call(w, "/api/meta")[1]["space"]["level"] == "tester"
    code, d = call(w, f"/api/space/models?w={q(wid)}")
    assert code == 403 and d["code"] == "space"
    assert call(w, "/api/space/model", {"w": wid, "profile": "claude", "model": "opus"})[1]["code"] == "space"
    w["p"].people.set_level(TESTER, "ambassador")
    code, d = call(w, f"/api/space/models?w={q(wid)}")
    assert code == 200 and d["profiles"] == []                     # ни входа в Claude, ни ключей — выбрать нечего
    set_meta(w, "demo", claude_login=True)
    keys = w["root"] / "demo/config/profiles"
    keys.mkdir(parents=True)
    (keys / "openrouter.json").write_text("{}")
    code, d = call(w, f"/api/space/models?w={q(wid)}")
    assert code == 200 and [x["id"] for x in d["profiles"]] == ["claude", "openrouter"], d
    assert [m["alias"] for m in d["profiles"][0]["models"]] == ["opus", "sonnet", "haiku"]    # у Claude — без «Авто»
    assert [m["alias"] for m in d["profiles"][1]["models"]] == ["", *models.OPENROUTER_APPROVED]
    assert d["profile"] == "claude" and d["model"] == ""
    for foreign in (w["other_w"], w["owner_w"]):                     # чужое пространство и окно владельца — нет
        assert call(w, f"/api/space/models?w={q(foreign)}")[0] == 404
    assert call(w, f"/api/space/models?w={q(wid)}", who=MEMBER)[0] == 404   # участник без пространства — нет


def test_ambassador_switches_model_same_conversation(world, monkeypatch):  # noqa: F811
    w = world
    used = with_profile(w, monkeypatch)
    wid = open_tester_session(w)
    w["p"].people.set_level(TESTER, "ambassador")
    set_meta(w, "demo", claude_login=True)
    win = raw_win(wid)
    tenants.tmux_of("demo").set_sid(win["id"], SID)                # журнал разговора окна — тот, что продолжаем
    j = transcripts.project_dir(win["path"], w["root"] / "demo/config/claude")
    j.mkdir(parents=True, exist_ok=True)
    (j / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "привет"}})
                                    + "\n")
    for bad in ({"profile": "openrouter", "model": ""}, {"profile": "claude", "model": "gpt-5"}):
        code, d = call(w, "/api/space/model", {"w": wid, **bad})
        assert code == 400 and "выберите из списка" in d["error"], d
    assert raw_win(wid)                                            # отказ — окно цело
    code, d = call(w, "/api/space/model", {"w": wid, "profile": "claude", "model": "sonnet"})
    assert code == 200, d
    assert d["id"].startswith("t:demo:@") and d["profile"] == "claude" and d["model"] == "sonnet" and d["continued"]
    assert used[-1] == "claude" and raw_win(wid) is None              # прежнее окно закрыто штатно
    assert wait(lambda: (raw_win(d["id"]) or {}).get("asked") == "sonnet")
    new = raw_win(d["id"])
    # --resume пишет новый журнал: прежней метки у окна нет — панель берёт свежий журнал папки
    assert new["mark"] == "claude" and new["sid"] == "" and new["path"] == win["path"] and new["name"] == win["name"]
    ids = [s["id"] for s in call(w, "/api/sessions")[1]["sessions"]]
    assert d["id"] in ids and wid not in ids                       # один чат — одно окно
    # «Авто» у Claude нет: продолженный разговор остаётся на своей модели, и ни пустой флаг, ни --model default его не
    # переводят (проверка 18.12 в живом пространстве); модель — только явная
    code, d2 = call(w, "/api/space/model", {"w": d["id"], "profile": "claude", "model": ""})
    assert code == 400 and "выберите из списка" in d2["error"]
    code, d2 = call(w, "/api/space/model", {"w": d["id"], "profile": "claude", "model": "opus"})
    assert code == 200, d2
    assert wait(lambda: (raw_win(d2["id"]) or {}).get("asked") == "opus")
    assert raw_win(d2["id"])["sid"] == ""
    code, d3 = call(w, f"/api/space/models?w={q(d2['id'])}")
    assert code == 200 and d3["model"] == "opus" and d3["profile"] == "claude"


def test_api_profile_auto_without_model_flag(world, monkeypatch):  # noqa: F811
    """У поставщика с ключом «Авто» — без флага: модель задаёт его файл настроек (ANTHROPIC_MODEL)."""
    w = world
    used = with_profile(w, monkeypatch)
    args = []
    real = tenants.new_window
    monkeypatch.setattr(tenants, "new_window", lambda *a, **kw: args.append(kw.get("args", "")) or real(*a, **kw))
    wid = open_tester_session(w)
    w["p"].people.set_level(TESTER, "ambassador")
    keys = w["root"] / "demo/config/profiles"
    keys.mkdir(parents=True)
    (keys / "openrouter.json").write_text("{}")
    args.clear()
    code, d = call(w, "/api/space/model", {"w": wid, "profile": "openrouter", "model": ""})
    assert code == 200, d
    assert used[-1] == "openrouter" and "--model" not in args[-1]
    pick = models.OPENROUTER_APPROVED[1]
    code, d = call(w, "/api/space/model", {"w": d["id"], "profile": "openrouter", "model": pick})
    assert code == 200, d
    assert f"--model {pick}" in args[-1]


def test_empty_chat_keeps_own_session_not_folder_last(world, monkeypatch):  # noqa: F811
    """Чат без переписки, а в папке — журнал другого чата проекта: не «--continue» (подхватил бы чужой разговор), а
    та же метка — ``--session-id``."""
    w = world
    with_profile(w, monkeypatch)
    args = []
    real = tenants.new_window
    monkeypatch.setattr(tenants, "new_window", lambda *a, **kw: args.append(kw.get("args", "")) or real(*a, **kw))
    wid = open_tester_session(w)
    w["p"].people.set_level(TESTER, "ambassador")
    set_meta(w, "demo", claude_login=True)
    win = raw_win(wid)
    tenants.tmux_of("demo").set_sid(win["id"], SID)
    j = transcripts.project_dir(win["path"], w["root"] / "demo/config/claude")
    j.mkdir(parents=True, exist_ok=True)
    (j / "0000aaaa-9999-4bbb-8ccc-222233334444.jsonl").write_text("{}\n")     # другой чат той же папки
    args.clear()
    code, d = call(w, "/api/space/model", {"w": wid, "profile": "claude", "model": "opus"})
    assert code == 200 and d["continued"] is False, d
    assert args == [f"--model opus --session-id {SID}"]
    assert wait(lambda: (raw_win(d["id"]) or {}).get("sid") == SID)


def test_admin_cannot_switch_owner_can(world, monkeypatch):  # noqa: F811
    w, p = world, world["p"]
    with_profile(w, monkeypatch)
    p.people.add(ADMIN, "admin", "Админ")
    p.people.accept(ADMIN)
    p.people.set_country(ADMIN, chosen="NL")
    w["tok"][ADMIN] = p.auth.issue(ADMIN)
    wid = open_tester_session(w)
    set_meta(w, "demo", claude_login=True)
    code, d = call(w, "/api/space/model", {"w": wid, "profile": "claude", "model": "haiku"}, who=ADMIN)
    assert code == 400 and "без смены модели" in d["error"]
    code, d = call(w, "/api/space/model", {"w": wid, "profile": "claude", "model": "haiku"}, who=OWNER)
    assert code == 200, d
    assert wait(lambda: (raw_win(d["id"]) or {}).get("asked") == "haiku")
