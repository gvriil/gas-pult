"""Сторож выпавшего входа в окнах пространств: «Login expired» → окно на запасной профиль с ключом, тот же разговор;
ключа нет — одна строка владельцу и без повторов."""

import json

import pytest

from gas_pult import space_login, tenants, transcripts

SID = "11111111-2222-3333-4444-555555555555"
EXP = ["❯ привет", "  ⎿  Login expired · Please run /login", ""]


class FakeTmux:
    def __init__(self, lines, windows=None):
        self.lines, self.respawned = lines, []
        self.ws = windows or [{"id": "@3", "name": "Касса", "path": "/p", "harness": "claude", "profile": "claude",
                               "sid": SID, "mark": "claude"}]

    def windows(self):
        return self.ws

    def screen(self, wid, n=25):
        return self.lines

    def respawn(self, wid, path, cmd, mark="claude", sid=None):
        self.respawned.append((wid, path, cmd, mark))


@pytest.fixture
def space(tmp_path, monkeypatch):
    root = tmp_path / "tenants"
    (root / "demo").mkdir(parents=True)
    (root / ".enabled").write_text('{"owner": "x", "tmux": "/usr/bin/tmux"}')
    (root / "demo/tenant.json").write_text(json.dumps({"title": "Кафе", "jurisdiction": "NL", "profile": "openrouter",
                                                      "persona": "business_owner", "claude_login": True}))
    (root / "demo/budget.json").write_text('{"daily_usd": 3}')
    monkeypatch.setenv("GAS_PULT_TENANTS", str(root))
    monkeypatch.setattr(tenants, "root", lambda: root)
    monkeypatch.setattr(tenants, "ready", lambda slug, base_root=None: True)
    monkeypatch.setattr(tenants, "enabled", lambda base_root=None: True)
    monkeypatch.setattr(tenants, "slugs", lambda base_root=None: ["demo"])
    monkeypatch.setattr(tenants, "load", lambda slug, base_root=None: tenants._load(slug, tenants.paths(slug, root)))
    return root


def watch(tm, have, said, now=lambda: 1000.0):
    return space_login.Watch(say=said.append, clock=now, have=lambda slug: have, tmux_of=lambda slug: tm)


def test_expired_screen_detected_only_in_tail():
    assert space_login.expired(EXP)
    assert not space_login.expired(["Login expired"] + ["x"] * 20)       # старое сообщение выше хвоста
    assert not space_login.expired(["❯ привет", "готово"])


def test_expired_login_moves_window_to_key_profile_same_conversation(space):
    tm, said = FakeTmux(EXP), []
    out = watch(tm, {"openrouter"}, said).tick()
    assert len(tm.respawned) == 1 and len(out) == 1 and said == out
    wid, path, cmd, mark = tm.respawned[0]
    assert (wid, path, mark) == ("@3", "/p", "openrouter")
    assert f"--resume {SID}" in cmd and "profiles/openrouter.json" in cmd and "profiles/claude" not in cmd
    assert "выпал вход" in out[0] and "Кафе" in out[0]


def test_no_key_one_line_no_repeats_until_recovered(space):
    tm, said = FakeTmux(EXP), []
    w = watch(tm, set(), said)
    assert len(w.tick()) == 1 and "ключа API" in said[0] and not tm.respawned
    assert w.tick() == [] and w.tick() == []                              # повторов нет
    tm.lines = ["❯ готово"]                                              # вход вернули
    w.tick()
    tm.lines = EXP                                                        # выпал снова — снова одна строка
    assert len(w.tick()) == 1


def test_cooldown_and_api_windows_left_alone(space):
    tm, said, t = FakeTmux(EXP), [], [1000.0]
    w = watch(tm, {"openrouter"}, said, now=lambda: t[0])
    w.tick()
    w.tick()
    assert len(tm.respawned) == 1                                         # окно уже перезапущено — не трогаем
    tm2 = FakeTmux(EXP, [{"id": "@4", "name": "x", "path": "/p", "harness": "claude", "profile": "openrouter"}])
    assert watch(tm2, {"openrouter"}, []).tick() == [] and not tm2.respawned


def test_cannot_check_profiles_means_no_action(space):
    tm = FakeTmux(EXP)
    assert watch(tm, None, []).tick() == [] and not tm.respawned


def _space_journal(root, path="/p"):
    """Журнал окна в папке Claude пространства: ответ Claude со служебным блоком, который чужой шлюз не принимает
    (422, как в test_provider_switch_matrix)."""
    home = tenants.paths("demo", root)["claude"]
    d = transcripts.project_dir(path, home)
    d.mkdir(parents=True)
    rows = [{"type": "user", "sessionId": SID, "message": {"role": "user", "content": "привет"}},
            {"type": "assistant", "sessionId": SID, "message": {"role": "assistant", "model": "m", "content": [
                {"type": "tool_use", "id": "toolu_01abc", "name": "Read", "input": {}},
                {"type": "tool_addition", "tools": []}]}}]
    (d / f"{SID}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return d


def test_journal_is_converted_for_key_profile_and_written_as_tenant(space, monkeypatch):
    d = _space_journal(space)
    written = []
    monkeypatch.setattr(space_login, "write_journal",
                        lambda slug, tm, dst, text: (written.append((slug, dst, text)), dst.write_text(text)))
    tm, said = FakeTmux(EXP), []
    watch(tm, {"openrouter"}, said).tick()
    (slug, dst, text), = written
    new = dst.stem
    assert slug == "demo" and dst.parent == d and new != SID and "tool_addition" not in text
    assert "tool_addition" in (d / f"{SID}.jsonl").read_text()                  # оригинал не тронут
    cmd = tm.respawned[0][2]
    assert f"--resume {new}" in cmd and SID not in cmd


def test_journal_write_failure_falls_back_to_old_journal(space, monkeypatch):
    _space_journal(space)

    def boom(*a, **k):
        raise RuntimeError("пространство не ответило")
    monkeypatch.setattr(space_login, "write_journal", boom)
    tm = FakeTmux(EXP)
    watch(tm, {"openrouter"}, []).tick()
    assert f"--resume {SID}" in tm.respawned[0][2]                              # окно всё равно поднято


def test_write_journal_refuses_path_outside_space_claude_dir(space):
    with pytest.raises(ValueError):
        space_login.write_journal("demo", None, "/etc/passwd.jsonl", "x")
    with pytest.raises(ValueError):
        space_login.write_journal("demo", None, str(tenants.paths("demo", space)["claude"] / "x.txt"), "x")
