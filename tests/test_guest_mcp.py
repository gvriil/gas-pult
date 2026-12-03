"""Владелец 01.12: сессии людей по фокус-ссылке не видят подключения владельца (почта, Диск, Notion, GitHub, браузер,
коннекторы claude.ai). Окно по ссылке — только белый список + серверы проекта без Google."""
import json
import shlex
from pathlib import Path

import pytest

from gas_pult import guestmcp, models


@pytest.fixture
def owner_cfg(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / ".mcp.json").write_text(json.dumps({"mcpServers": {
        "crm": {"command": "crm-mcp"},
        "gdocs-proj": {"command": "x"}}}))
    cj = tmp_path / "claude.json"
    cj.write_text(json.dumps({
        "mcpServers": {n: {"command": n} for n in (
            "github", "notion-api", "linear", "mail", "gdrive", "icloud", "browser-local", "shared-browser",
            "playwright", "browser", "vkusvill", "context7", "searxng")},
        "projects": {str(proj): {"enabledMcpjsonServers": ["crm", "gdocs-proj"]}}}))
    monkeypatch.setenv("GAS_PULT_CLAUDE_JSON", str(cj))
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    return str(proj)


def test_only_allowlist_and_project_servers(owner_cfg):
    keep, cut = guestmcp.servers(None, owner_cfg)
    assert set(keep) == {"searxng", "context7", "crm"}
    for n in ("github", "notion-api", "linear", "mail", "gdrive", "icloud", "browser-local", "shared-browser",
              "playwright", "browser", "vkusvill"):
        assert n in cut and n not in keep
    assert "gdocs-proj" in cut                                      # сервер проекта, но Google — тоже нет


def test_command_for_guest_is_strict_and_file_has_no_owner_servers(owner_cfg):
    cmd = models.command("claude", "claude", {}, path=owner_cfg, guest=True)
    assert "--strict-mcp-config" in cmd and "--settings" in cmd
    f = shlex.split(cmd)[shlex.split(cmd).index("--mcp-config") + 1]
    data = json.loads(Path(f).read_text())
    assert set(data["mcpServers"]) == {"searxng", "context7", "crm"}
    assert "--strict-mcp-config" not in models.command("claude", "claude", {}, path=owner_cfg)   # владелец — как было


def test_hook_denies_owner_dirs_and_drive(owner_cfg):
    cmd = guestmcp.hooks()["PreToolUse"][0]["hooks"][0]["command"]
    for d in (".config", ".ssh", ".local/share", "Shared", ".claude.json", "drive"):
        assert d in cmd, d
