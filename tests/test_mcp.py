import json
import subprocess

import pytest

from gas_pult import mcp


class Fake:
    def __init__(self):
        self.calls = []
        self.homes = []

    def __call__(self, *args, home=None):
        self.calls.append(args)
        self.homes.append(home)
        out = ("Checking MCP server health…\n\nclaude.ai Docs: https://x - ✔ Connected\n"
               "gh: https://api.githubcopilot.com/mcp/ (HTTP) - ✘ Failed to connect\n")
        return subprocess.CompletedProcess(args, 0, out if args[0] == "list" else "", "")


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(mcp, "_claude", f)
    return f


def test_list_parses_status(fake):
    s = mcp.Mcp().list()
    assert [(x["name"], x["ok"], x["removable"]) for x in s] == [("claude.ai Docs", True, False), ("gh", False, True)]


def test_add_github_puts_token_in_header(fake):
    mcp.Mcp().add("github", "gh", {"token": "github_pat_X"})
    name, cfg = fake.calls[0][1], json.loads(fake.calls[0][2])
    assert fake.calls[0][0] == "add-json" and name == "gh" and fake.calls[0][3:] == ("-s", "user")
    assert cfg == {"type": "http", "url": "https://api.githubcopilot.com/mcp/",
                   "headers": {"Authorization": "Bearer github_pat_X"}}


def test_add_validates(fake):
    with pytest.raises(ValueError, match="Токен"):
        mcp.Mcp().add("github", "gh", {})
    with pytest.raises(ValueError, match="имя"):
        mcp.Mcp().add("context7", "Bad Name", {})
    with pytest.raises(ValueError, match="https"):
        mcp.Mcp().add("http", "x1", {"url": "http://evil.example.com/mcp"})
    assert fake.calls == []


def test_add_stdio_with_env(fake):
    mcp.Mcp().add("stdio", "tool", {"command": "npx -y @scope/srv --flag", "env": "API_KEY=abc\nMODE = fast"})
    cfg = json.loads(fake.calls[0][2])
    assert cfg == {"type": "stdio", "command": "npx", "args": ["-y", "@scope/srv", "--flag"],
                   "env": {"API_KEY": "abc", "MODE": "fast"}}


def test_remove_refuses_foreign(fake):
    with pytest.raises(ValueError):
        mcp.Mcp().remove("claude.ai Docs")


def test_connected_finds_claude_ai_connector(monkeypatch):
    def fake(*args, home=None):
        out = ("claude.ai Notion: https://mcp.notion.com/mcp - ✔ Connected\n"
               "notion: https://mcp.notion.com/mcp (HTTP) - ⚠ Needs authentication\n")
        return subprocess.CompletedProcess(args, 0, out, "")
    monkeypatch.setattr(mcp, "_claude", fake)
    s = mcp.Mcp().connected("Notion")
    assert s["name"] == "claude.ai Notion" and s["ok"]
    assert mcp.Mcp().connected("Gmail") is None


def test_list_returns_stale_old_list_at_once_and_refreshes_in_background(monkeypatch):
    """c61216d5: «Интеграции» открывались 8–10 с — ждали ``claude mcp list``. Есть прежний список — отдаём сразу."""
    import threading
    import time as _t
    go, started = threading.Event(), threading.Event()

    class R:
        stdout = "alpha: http://x (HTTP) - ✔ Connected\n"

    def slow(*a, **kw):
        started.set()
        go.wait(5)
        return R()
    monkeypatch.setattr(mcp, "_claude", slow)
    m = mcp.Mcp()
    m.cache = (_t.time() - 120, [{"name": "old", "ok": True}])          # список устарел (старше 30 с)
    t0 = _t.time()
    got = m.list()
    assert got == [{"name": "old", "ok": True}] and _t.time() - t0 < 1   # не ждали опроса серверов
    assert started.wait(2)                                                # а обновление пошло фоном
    assert m.list() == [{"name": "old", "ok": True}]                # второй вызов не плодит опросы
    go.set()
    for _ in range(50):
        if m.cache[1] and m.cache[1][0]["name"] == "alpha":
            break
        _t.sleep(0.1)
    assert m.cache[1][0]["name"] == "alpha"


def test_list_without_any_list_waits_for_the_first_one(monkeypatch):
    class R:
        stdout = "alpha: http://x (HTTP) - ✔ Connected\n"
    monkeypatch.setattr(mcp, "_claude", lambda *a, **kw: R())
    assert [s["name"] for s in mcp.Mcp().list()] == ["alpha"]


def test_age_tells_how_old_the_list_is(monkeypatch):
    class R:
        stdout = "alpha: http://x (HTTP) - ✔ Connected\n"
    monkeypatch.setattr(mcp, "_claude", lambda *a, **kw: R())
    import time as _t
    m = mcp.Mcp()
    assert m.age() is None                                   # ещё не опрашивали — подписи «проверено» нет
    m.list()
    assert m.age() == 0
    m.cache = (_t.time() - 300, m.cache[1])
    assert 299 <= m.age() <= 302


def test_chat_sheet_rereads_once_and_says_how_old_the_list_is():
    """Штаб 27.12: старый список не висит как «подключено» — лист перечитывает один раз и подписывает возраст."""
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/newchat.js").read_text(encoding="utf-8")
    assert "age = d.age || 0" in js and "Проверено ${Math.round(age / 60)} мин назад" in js
    assert js.count('api("/api/mcp?fresh=1")') == 1                       # один раз, не по кругу
    assert "if (!cur?.isConnected) return;" in js                           # закрыли лист — не открываем снова
    api = (Path(__file__).resolve().parents[1] / "src/gas_pult/routes/integrations.py").read_text(encoding="utf-8")
    assert '"age": age' in api and "servers is not None" in api           # возраст — только у опрошенного списка
