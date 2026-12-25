"""Codex в пространстве человека (T590, 25.12): свой вход в config/codex пространства, вход владельца не копируется."""
import grp
import json
import os
import shlex
import subprocess

from gas_pult import codex_journal, harness, space_alt, space_codex, space_models, tenant_admin, tenants


def _auth(tmp_path):
    home = space_codex.home("kostya", tmp_path)
    home.mkdir(parents=True)
    return home


def test_login_is_per_space(tmp_path, monkeypatch):
    """«Вошёл» — только если в CODEX_HOME пространства есть auth.json; общая копия программы нужна тоже."""
    home = _auth(tmp_path)
    monkeypatch.setattr(space_codex, "binary", lambda: "/usr/local/bin/codex")
    assert space_codex.logged_in("kostya", tmp_path) is False and space_codex.ready("kostya", tmp_path) is False
    (home / "auth.json").write_text("{}")
    assert space_codex.ready("kostya", tmp_path) is True
    monkeypatch.setattr(space_codex, "binary", lambda: "")
    assert space_codex.ready("kostya", tmp_path) is False
    assert home.name == "codex" and home.parent.name == "config"                # не ~/.codex владельца


def test_command_uses_space_home_and_resume(tmp_path, monkeypatch):
    home = _auth(tmp_path)
    monkeypatch.setattr(space_codex, "binary", lambda: "/usr/local/bin/codex")
    cmd = space_codex.command("kostya", "/p", base_root=tmp_path)
    assert f"CODEX_HOME={shlex.quote(str(home))}" in cmd or str(home) in cmd
    assert "/usr/local/bin/codex" in cmd and "resume" not in cmd
    sid = "019b0000-0000-7000-8000-000000000001"
    assert "resume" in space_codex.command("kostya", "/p", sid=sid, base_root=tmp_path)
    assert "/.codex" not in cmd.replace(str(home), "")                          # путей владельца в команде нет


def test_models_come_from_space_cache(tmp_path):
    home = _auth(tmp_path)
    (home / "models_cache.json").write_text(json.dumps({"models": [
        {"slug": "gpt-x", "display_name": "GPT X", "visibility": "list", "priority": 1,
         "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]}]}))
    got = space_codex.catalog("kostya", tmp_path)
    assert [m["id"] for m in got] == ["gpt-x"] and got[0]["efforts"] == ["low", "high"]
    assert codex_journal.catalog(home) == got


def test_choices_list_codex_only_after_login(monkeypatch):
    monkeypatch.setattr(space_models.tenants, "load", lambda slug: {"claude_login": False, "jurisdiction": ""})
    monkeypatch.setattr(space_codex, "catalog", lambda slug, base_root=None: [
        {"id": "gpt-x", "name": "GPT X", "efforts": ["low"], "effort": "low"}])
    kw = {"keys_of": lambda s: set(), "gemini": lambda s: False}
    assert [p["id"] for p in space_models.choices("a", [], codex=lambda s: False, **kw)] == []
    found = space_models.choices("a", [], codex=lambda s: True, **kw)
    assert [p["id"] for p in found] == ["codex"] and found[0]["group"] == "subscription"
    assert [m["alias"] for m in found[0]["models"]] == ["gpt-x"]
    assert space_models.choices("a", [], codex=lambda s: True, closed={"codex"}, **kw) == []
    space_models.check(found, "codex", "")                                      # пустая модель — «Авто»
    space_models.check(found, "codex", "gpt-x")


def test_alt_agents_share_one_interface():
    assert set(space_alt.ALT_AGENTS) == {"antigravity", "codex"}
    for mod in space_alt.ALT_AGENTS.values():
        assert callable(mod.new_window) and callable(mod.command) and callable(mod.login_window)


def test_codex_journal_base_from_space_claude_home(tmp_path):
    """Журнал Codex пространства лежит рядом с config/claude — ``Codex._base`` находит его по домашней папке."""
    cfg = tmp_path / "config"
    sess = cfg / "codex" / "sessions"
    sess.mkdir(parents=True)
    (cfg / "claude").mkdir()
    h = harness.HARNESSES["codex"]
    assert h._base(cfg / "claude") == sess
    assert h._base(tmp_path / "other") is None


def test_auth_json_never_shared(tmp_path):
    """Служба раздачи журналов открывает группе ``config/codex``, но ``auth.json`` остаётся 0600."""
    lay = tenant_admin.Layout(tmp_path / "srv", tmp_path / "etc")
    home = tenants.paths("demo", lay.tenants)["config_codex"]
    p = tenants.paths("demo", lay.tenants)
    for d in (home / "sessions", p["config_agy"], p["config_claude_projects"]):
        d.mkdir(parents=True)
    for name in ("auth.json", "models_cache.json"):
        (home / name).write_text("x")
        os.chmod(home / name, 0o600)
    mine = grp.getgrgid(os.getgid()).gr_name
    share, _ = tenant_admin.share_units(lay, "demo")
    assert str(home) in share
    for line in share.splitlines():
        if line.startswith("ExecStart="):
            argv = [mine if a == "pult-ro" else a for a in shlex.split(line.split("=", 1)[1].lstrip("-"))]
            assert subprocess.run(argv, capture_output=True).returncode == 0, argv
    assert os.stat(home / "auth.json").st_mode & 0o7777 == 0o600
    assert os.stat(home / "models_cache.json").st_mode & 0o040
