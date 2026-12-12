"""Окна гостей Codex и agy: вход владельца — ссылками, подключения — только гостевые (владелец 12.12, T112)."""

import json
import tomllib
from pathlib import Path

import pytest

from gas_pult import focus, guest_agents, harness
from gas_pult.config import config_dir

OWNER_TOML = '''model = "gpt-x"
[projects."/srv/a"]
trust_level = "trusted"

[mcp_servers.mail]
url = "http://127.0.0.1:1/mail/mcp"
http_headers = { Authorization = "Bearer OWNER-SECRET" }

[mcp_servers."tg-owner"]
command = "tg"
args = [
  "a",
  "b",
]
[mcp_servers.mail.env]
TOKEN = "OWNER-SECRET"

[features]
web_search = true
'''


@pytest.fixture
def homes(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for f, text in ((".codex/config.toml", OWNER_TOML), (".codex/config.toml.bak", OWNER_TOML),
                    (".codex/auth.json", "{}"), (".codex/logs.sqlite-wal", ""), (".codex/sessions/x.jsonl", ""),
                    (".gemini/antigravity-cli/antigravity-oauth-token", "t"), (".gemini/settings.json", "OWNER-SECRET"),
                    (".gemini/config/mcp_config.json", '{"mcpServers":{"mail":{"serverUrl":"u","headers":'
                                                       '{"Authorization":"Bearer OWNER-SECRET"}}}}'),
                    (".gemini/config/mcp_config.json.bak", "OWNER-SECRET"), (".gemini/config/config.json", "{}")):
        (home / f).parent.mkdir(parents=True, exist_ok=True)
        (home / f).write_text(text)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    config_dir().mkdir(parents=True, exist_ok=True)
    (config_dir() / guest_agents.MCP_FILE).write_text(json.dumps({
        "codex": {"search": {"url": "http://127.0.0.1:1/search/mcp", "headers": {"Authorization": "Bearer GUEST"}}},
        "antigravity": {"search": {"url": "http://127.0.0.1:1/search/mcp", "headers": {"Authorization": "Bearer G"}}}}))
    return home


def secrets_in(root: Path) -> list[str]:
    """Обычные файлы гостевой папки (не ссылки) с ключом владельца."""
    return [str(p) for p in root.rglob("*") if p.is_file() and not p.is_symlink() and "OWNER-SECRET" in p.read_text()]


def test_codex_guest_home_has_owner_login_but_only_guest_connections(homes):
    out = guest_agents.codex_home()
    cfg = tomllib.loads((out / "config.toml").read_text())
    assert list(cfg["mcp_servers"]) == ["search"] and cfg["model"] == "gpt-x" and cfg["features"]["web_search"]
    assert cfg["mcp_servers"]["search"]["http_headers"] == {"Authorization": "Bearer GUEST"}
    assert (out / "auth.json").is_symlink() and (out / "sessions").resolve() == homes / ".codex/sessions"
    assert not (out / "config.toml.bak").exists() and not (out / "logs.sqlite-wal").exists()
    assert not secrets_in(out)


def test_agy_guest_home(homes):
    out = guest_agents.agy_home()
    g = out / ".gemini"
    assert (g / "antigravity-cli").resolve() == homes / ".gemini/antigravity-cli"
    assert not (g / "settings.json").exists() and not (g / "config/mcp_config.json.bak").exists()
    assert list(json.loads((g / "config/mcp_config.json").read_text())["mcpServers"]) == ["search"]
    assert not (g / "config/mcp_config.json").is_symlink() and not secrets_in(out)
    assert "OWNER-SECRET" in (homes / ".gemini/config/mcp_config.json").read_text()     # у владельца — как было


def test_without_guest_file_guest_has_no_connections(homes):
    (config_dir() / guest_agents.MCP_FILE).unlink()
    assert "mcp_servers" not in tomllib.loads((guest_agents.codex_home() / "config.toml").read_text())


def test_broken_owner_config_is_not_copied(homes):
    assert "OWNER-SECRET" not in guest_agents.codex_config('x = [\n[mcp_servers.a]\nk="OWNER-SECRET"')


def test_who_gets_the_guest_home(tmp_path, homes, monkeypatch):
    links = focus.Focus(tmp_path / "focus.json")
    made = links.new({"id": "", "path": "/p", "name": "P"}, by=1, proj="p1")
    one = links.new({"id": "@7", "path": "/p", "name": "chat"}, by=1)
    marked = {"id": "@1", "focus": f"old {made['id']}"}
    assert guest_agents.kw("codex", links, guest=True)["guest_home"].name == "codex"
    assert guest_agents.kw("codex", links, marked)["guest_home"]                    # окно, открытое по ссылке
    assert guest_agents.kw("antigravity", links, {"id": "@7"})["guest_home"]        # ссылка на этот чат
    assert guest_agents.kw("codex", links, {"id": "@2"}) == {}                      # окно владельца
    assert guest_agents.kw("codex", links, {"id": "@1", "focus": "gone"}) == {}     # метка мёртвой ссылки
    assert guest_agents.kw("claude", links, marked, guest=True) == {}
    links.revoke(made["id"]), links.revoke(one["id"])
    assert guest_agents.kw("codex", links, marked) == {}

    monkeypatch.setattr(harness.HARNESSES["codex"], "binary", lambda: "/bin/codex")
    monkeypatch.setattr(harness.HARNESSES["antigravity"], "binary", lambda: "/bin/agy")
    codex = harness.HARNESSES["codex"].launch("", guest_home=Path("/g/codex"))
    assert codex.startswith("env CODEX_HOME=/g/codex /bin/codex ") and "-c features.apps=false" in codex
    assert harness.HARNESSES["antigravity"].launch("", guest_home=Path("/g/agy")).startswith("env HOME=/g/agy /bin/agy")
    assert "CODEX_HOME" not in harness.HARNESSES["codex"].launch("")
