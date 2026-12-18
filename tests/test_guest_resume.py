"""«Продолжить» по фокус-ссылке (17.12): чат Codex и Antigravity открывается с гостевыми подключениями, а не с папкой
владельца — так же, как новый чат гостя. У владельца всё по-прежнему."""

import json
import urllib.error
import urllib.request

import pytest
from test_project_chats import server  # noqa: F401 — фикстура

from gas_pult import agy_journal, focus, guest_agents, harness
from gas_pult.panel.closed import Chat

SID = {"codex": "019b2d1c-0000-7000-8000-000000000001", "antigravity": "f81b4907-253d-4c07-91b7-1d0b89684f07"}


def ask(base: str, cookie: str, path: str, body: dict):
    r = urllib.request.Request(base + path, json.dumps(body).encode(), {
        "Content-Type": "application/json", "X-Gp-Focus": "1", "Cookie": f"{focus.COOKIE}={cookie}"})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def closed(server, monkeypatch, tmp_path):                                       # noqa: F811
    """Завершённые чаты Codex и Antigravity в проекте; запуск — поддельный, команда видна в ``wins.opened``."""
    p, base, wins, pid, shop = server
    monkeypatch.setattr(harness.HARNESSES["codex"], "binary", lambda: "/bin/codex")
    monkeypatch.setattr(harness.HARNESSES["antigravity"], "binary", lambda: "/bin/agy")
    monkeypatch.setattr(guest_agents, "codex_home", lambda: tmp_path / "guest-codex")
    monkeypatch.setattr(guest_agents, "agy_home", lambda: tmp_path / "guest-agy")
    monkeypatch.setattr(agy_journal, "belongs", lambda path, home, sid: sid == SID["antigravity"])
    monkeypatch.setattr(agy_journal, "sync_mcp", lambda *a, **k: 0)
    name = {v: k for k, v in SID.items()}
    monkeypatch.setattr(p, "closed_chat", lambda pr, sid, *a, **k: Chat(sid, [sid], [], harness=name[sid],
                                                                       path=str(shop)))
    monkeypatch.setattr(p, "sid_owner", lambda *a, **k: None)
    monkeypatch.setattr(wins, "set_focus", lambda *a: None, raising=False)
    link = p.focus.new({"id": "", "path": str(shop), "name": "Гость"}, by=1, proj=pid)
    p.focus.set_agents(link["id"], ["codex", "antigravity"])
    for sid in SID.values():
        p.focus.add_chat(link["id"], sid)
    cookie, _ = p.focus.open(link["token"], "", "Тест")
    return p, base, wins, pid, cookie


@pytest.mark.parametrize(("agent", "home"), [("codex", "env CODEX_HOME={}/guest-codex "),
                                             ("antigravity", "env HOME={}/guest-agy ")])
def test_guest_goes_on_without_connections_of_the_owner(closed, tmp_path, agent, home):
    _, base, wins, pid, cookie = closed
    code, d = ask(base, cookie, "/api/project/resume", {"id": pid, "sid": SID[agent]})
    assert code == 200 and d["sid"] == SID[agent], d
    assert wins.opened[-1]["cmd"].startswith(home.format(tmp_path)) and SID[agent] in wins.opened[-1]["cmd"]


@pytest.mark.parametrize("agent", list(SID))
def test_owner_goes_on_with_own_connections(closed, agent):
    p, _, wins, pid, _ = closed
    assert p.project_resume(pid, SID[agent], None, 1)["sid"] == SID[agent]
    cmd = wins.opened[-1]["cmd"]
    assert ("/bin/codex " in cmd or "/bin/agy " in cmd) and "/guest-" not in cmd and SID[agent] in cmd
