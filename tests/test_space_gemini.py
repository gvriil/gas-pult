"""Gemini (Google Antigravity) в пространстве — шаг 2 (владелец 18.12: «окно Antigravity пространство не открывает —
надо добавить»).

Проверяем: команда окна — PATH пространства, ``HOME`` — его ``config/agy``, папка доверенная, продолжение
``--conversation``; Gemini в выборе модели только при общей копии ``agy`` и входе Google и только если он открыт
человеку; смена Claude → Gemini открывает окно Antigravity (метка ``antigravity``), Gemini → Claude — прежний разговор
Claude папки, а не ``--session-id`` с id разговора Gemini; окно «Вход Gemini» открывает только владелец.

Стенд — ``world`` из tests/test_tenant_testers.py: настоящие серверы tmux по коротким сокетам, поддельные программы.
"""

import json
from pathlib import Path

from test_tenant_testers import MEMBER, OWNER, TESTER, call, open_tester_session, q, wait, world  # noqa: F401

from gas_pult import space_agy, space_models, spaces, tenants

AGY_SID = "0000bbbb-1111-4ccc-8ddd-555566667777"


def test_command_home_path_trust_and_resume(tmp_path):
    root = tmp_path / "tenants"
    cmd = space_agy.command("demo", "/srv/x/home/projects/a", sid=AGY_SID, base_root=root)
    assert cmd.startswith(f"export PATH={root}/demo/home/.local/bin:/usr/local/bin:/usr/bin:/bin; ")
    assert f"env HOME={root}/demo/config/agy agy" in cmd and f"--conversation {AGY_SID}" in cmd
    assert "trustedWorkspaces" in cmd and "/home/gavriil" not in cmd                 # папки владельца — нет
    assert "--conversation" not in space_agy.command("demo", "/x", base_root=root)     # без id — новый разговор


def test_autopilot_asks_only_before_delete(tmp_path):
    """Владелец 19.12: всё — без вопроса, спрашиваем только удаление и необратимое."""
    import re
    cmd = space_agy.command("demo", "/srv/x/home/projects/a", base_root=tmp_path / "tenants")
    s = json.loads(re.search(r"--settings '(\{.*\})'", cmd).group(1))
    assert s["trustedWorkspaces"] == ["/srv/x/home/projects/a"] and s["agentMode"] == "accept-edits"
    assert "command(*)" in s["permissions"]["allow"] and "write_file(*)" in s["permissions"]["allow"]
    assert {"command(rm)", "command(git reset --hard)", "command(git push --force)"} <= set(s["permissions"]["ask"])
    assert "toolPermission" not in s           # always-proceed в agy 1.6 не слушает ask — rm шёл бы без вопроса
    assert "--settings" in space_agy.command("demo", "", base_root=tmp_path / "tenants")   # без папки — тоже автопилот


def test_ready_needs_binary_and_login(tmp_path, monkeypatch):
    root = tmp_path / "tenants"
    monkeypatch.setattr(space_agy, "binary", lambda: "/usr/local/bin/agy")
    assert not space_agy.ready("demo", root)                                         # входа нет
    tok = (root / "demo/config/agy" / space_agy.TOKEN).with_name("antigravity-oauth-token-unified")   # agy 1.6
    tok.parent.mkdir(parents=True)
    tok.write_text("x")
    assert space_agy.ready("demo", root)
    monkeypatch.setattr(space_agy, "binary", lambda: "")
    assert not space_agy.ready("demo", root)                                         # общей копии нет


def set_meta(w, **kw):
    f = w["root"] / "demo" / tenants.META
    f.write_text(json.dumps({**json.loads(f.read_text()), **kw}))


def fake_agy(w, monkeypatch):
    """Окно Gemini — поддельная программа с именем ``agy`` (пульт узнаёт агента по имени программы); вход и модель
    Google в тесте не нужны."""
    src = Path(w["p"].cfg.claude)
    agy = src.with_name("agy")
    agy.write_text(src.read_text())
    agy.chmod(0o755)
    monkeypatch.setattr(space_agy, "binary", lambda: "/usr/local/bin/agy")
    monkeypatch.setattr(space_agy, "command", lambda slug, path="", sid="", model="", effort="", args="",
                        base_root=None: str(agy))
    monkeypatch.setattr(space_models, "gemini_ready", lambda slug: True)


def raw_win(wid):
    slug, raw = spaces.split(wid)
    return next((x for x in tenants.tmux_of(slug).windows() if x["id"] == raw), None)


def test_gemini_in_choices_only_when_open(world, monkeypatch):  # noqa: F811
    w = world
    fake_agy(w, monkeypatch)
    set_meta(w, claude_login=True)
    wid = open_tester_session(w)
    w["p"].people.set_level(TESTER, "ambassador")
    d = call(w, f"/api/space/models?w={q(wid)}")[1]
    assert [x["id"] for x in d["profiles"]] == ["claude", "antigravity"]
    assert d["profiles"][1]["title"] == "Gemini" and [m["alias"] for m in d["profiles"][1]["models"]] == [""]
    w["p"].people.set_providers(TESTER, ["claude"])                                   # Gemini человеку закрыт
    d = call(w, f"/api/space/models?w={q(wid)}")[1]
    assert [x["id"] for x in d["profiles"]] == ["claude"]


def test_switch_claude_to_gemini_and_back(world, monkeypatch):  # noqa: F811
    w = world
    fake_agy(w, monkeypatch)
    used, args = [], []
    fake = w["p"].cfg.claude
    monkeypatch.setattr(tenants, "command", lambda t, base="claude", base_root=None, profile="":
                        used.append(profile) or str(fake))
    real = tenants.new_window
    monkeypatch.setattr(tenants, "new_window", lambda *a, **kw: args.append(kw.get("args", "")) or real(*a, **kw))
    set_meta(w, claude_login=True)
    wid = open_tester_session(w)
    w["p"].people.set_level(TESTER, "ambassador")
    code, d = call(w, "/api/space/model", {"w": wid, "profile": "antigravity", "model": ""})
    assert code == 200 and d["profile"] == "antigravity" and d["continued"] is False, d
    assert wait(lambda: (raw_win(d["id"]) or {}).get("mark") == "antigravity")
    assert raw_win(wid) is None                                                       # прежнее окно закрыто штатно
    tenants.tmux_of("demo").set_sid(spaces.split(d["id"])[1], AGY_SID)                # окно Gemini знает свой разговор
    args.clear()
    code, d2 = call(w, "/api/space/model", {"w": d["id"], "profile": "claude", "model": "sonnet"})
    assert code == 200 and d2["profile"] == "claude", d2
    assert args and AGY_SID not in args[-1] and "--session-id" not in args[-1]       # не id разговора Gemini
    assert "--model sonnet" in args[-1]
    assert wait(lambda: (raw_win(d2["id"]) or {}).get("mark") == "claude")


def test_login_window_only_owner(world, monkeypatch):  # noqa: F811
    w = world
    fake = w["p"].cfg.claude
    monkeypatch.setattr(space_agy, "binary", lambda: "/usr/local/bin/agy")
    real_tmux = space_agy._tmux

    def tmux_with_fake(slug, base_root=None):                  # вместо agy login — поддельная программа
        tm = real_tmux(slug, base_root)
        orig = tm.new_window
        tm.new_window = lambda name, path, cmd, **kw: orig(name, path, str(fake), **kw)
        return tm
    monkeypatch.setattr(space_agy, "_tmux", tmux_with_fake)
    for who in (TESTER, MEMBER):
        assert call(w, "/api/space/agy/login", {"space": "demo"}, who=who)[0] == 403
    code, d = call(w, "/api/space/agy/login", {"space": "demo"}, who=OWNER)
    assert code == 200 and d["id"].startswith("t:demo:@"), d
    assert wait(lambda: (raw_win(d["id"]) or {}).get("name") == space_agy.LOGIN)
    code, d2 = call(w, "/api/space/agy/login", {"space": "demo"}, who=OWNER)
    assert code == 200 and d2["id"] == d["id"]                                        # второе окно не нужно
    assert call(w, "/api/space/agy/login", {"space": "nope"}, who=OWNER)[0] == 404


def test_history_db_read_from_readonly_folder(tmp_path):
    """База истории Antigravity в папке пространства (пульту — только чтение) в режиме WAL на месте не открывается
    («attempt to write a readonly database», 19.12) — пульт читает её копию, вместе с журналом WAL."""
    import os
    import sqlite3

    import pytest

    from gas_pult import agy_journal
    if os.geteuid() == 0:
        pytest.skip("root пишет всюду")
    d = tmp_path / "agy"
    d.mkdir()
    db = d / "conversation_summaries.db"
    w = sqlite3.connect(str(db))
    w.execute("PRAGMA journal_mode=WAL")
    w.execute("CREATE TABLE conversation_summaries (conversation_id TEXT)")
    w.execute("INSERT INTO conversation_summaries VALUES ('a')")
    w.commit()
    w.close()                                       # закрыта — -shm и -wal убраны, как у вышедшей программы
    os.chmod(d, 0o555)
    try:
        con = agy_journal._open_ro(db)
        assert con is not None and con.execute("SELECT count(*) FROM conversation_summaries").fetchone()[0] == 1
        con.close()
    finally:
        os.chmod(d, 0o755)
