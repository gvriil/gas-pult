"""Кому какой агент — одно правило (gate.py, 17.12). Раньше запрет стоял у нового чата, а «Сменить модель» его не
проверяла: гость без разрешения запросом к серверу запускал Codex и Antigravity под входом владельца."""

import json
import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from test_project_chats import call, server  # noqa: F401 — server: фикстура

from gas_pult import agy_journal, executors, focus, gate, guest_agents, harness


def ask(base, cookie, path, body=None):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {
        "Content-Type": "application/json", "X-Gp-Focus": "1", "Cookie": f"{focus.COOKIE}={cookie}"})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def house(server, monkeypatch, tmp_path):                                         # noqa: F811
    p, base, wins, pid, shop = server
    monkeypatch.setattr(harness.HARNESSES["codex"], "binary", lambda: "/bin/codex")
    monkeypatch.setattr(harness.HARNESSES["antigravity"], "binary", lambda: "/bin/agy")
    monkeypatch.setattr(guest_agents, "codex_home", lambda: tmp_path / "guest-codex")
    monkeypatch.setattr(guest_agents, "agy_home", lambda: tmp_path / "guest-agy")
    monkeypatch.setattr(agy_journal, "sync_mcp", lambda *a, **k: 0)
    left = []
    monkeypatch.setattr(p, "leave", lambda w, *a: left.append(w["id"]) or "закрыто")
    monkeypatch.setattr(p, "_deliver_handoff", lambda *a, **k: None)
    wins.set_prev = wins.set_focus = wins.set_sid = lambda *a: None
    return p, base, wins, pid, shop, left


def guest(p, pid, shop, agents=()):
    """Гость по ссылке на проект; его чат — окно @1."""
    link = p.focus.new({"id": "", "path": str(shop), "name": f"Гость {len(agents)}"}, by=1, proj=pid)
    p.focus.set_agents(link["id"], agents)
    p.tmux.wins[0]["focus"] = link["id"]
    return p.focus.open(link["token"], "", "Тест")[0]


@pytest.mark.parametrize("agent", ["codex", "antigravity"])
def test_guest_without_permission_gets_the_agent_nowhere(house, agent):
    p, base, wins, pid, shop, left = house
    ck = guest(p, pid, shop)
    for path, body in (("/api/project/session", {"id": pid}), ("/api/restart", {"w": "@1"}),
                       ("/api/restart", {"w": "@1", "handoff": True, "keep": False})):
        code, d = ask(base, ck, path, {**body, "profile": agent})
        assert code == 403 and d["error"] == gate.why(agent, rec={}), (path, code, d)
    assert not wins.opened and not left                                # отказ — до закрытия чата
    ids = {e["id"] for e in ask(base, ck, "/api/executors")[1]["executors"]}
    assert agent not in ids and "claude" in ids


@pytest.mark.parametrize("agent", ["codex", "antigravity"])
def test_guest_with_permission_switches_and_starts(house, agent):
    p, base, wins, pid, shop, left = house
    ck = guest(p, pid, shop, ["codex", "antigravity"])
    assert ask(base, ck, "/api/restart", {"w": "@1", "profile": agent})[0] == 200 and left == ["@1"]
    assert "/guest-" in wins.opened[-1]["cmd"] and f"/bin/{'codex' if agent == 'codex' else 'agy'} " in \
        wins.opened[-1]["cmd"]
    assert ask(base, ck, "/api/project/session", {"id": pid, "profile": agent})[0] == 200


def test_member_cannot_reach_codex_of_the_owner(house):
    p, base, wins, pid, _, left = house
    tok = p.auth.issue(2)
    wins.wins[0]["by"] = "2"
    code, d = call(base, "/api/project/session", {"id": pid, "profile": "codex"}, tok)
    assert code == 400 and gate.OWNER in d["error"], (code, d)
    with pytest.raises(ValueError, match="только у владельца"):        # сервер «Сменить модель» участнику и так не даёт
        p.restart(wins.windows()[0], "codex", uid=2)
    assert not wins.opened and not left
    agents = {a["id"] for a in call(base, "/api/meta", tok=tok)[1]["agents"]}
    assert not agents & {"codex", "antigravity"}


def test_owner_as_before(house):
    p, base, wins, _, _, left = house
    tok = p.auth.issue(1)
    assert call(base, "/api/restart", {"w": "@1", "profile": "codex"}, tok)[0] == 200 and left == ["@1"]
    assert {"codex", "antigravity"} <= {a["id"] for a in call(base, "/api/meta", tok=tok)[1]["agents"]}
    assert "/guest-" not in wins.opened[-1]["cmd"]


def test_link_to_a_codex_chat_restarts_it(house):
    """Владелец сам дал ссылку на чат Codex: перезапустить этот же чат гость может, открыть другого агента — нет."""
    p, base, wins, _, shop, _ = house
    wins.wins[0].update(mark="codex", cmd="codex", harness="codex", profile="codex", sid="")
    link = p.focus.new({"id": "@1", "path": str(shop), "name": "Чат"}, by=1)
    ck = p.focus.open(link["token"], "", "Тест")[0]
    r = ask(base, ck, "/api/restart", {"w": "@1", "profile": "codex"})
    assert r[0] == 200, r
    assert "/guest-codex" in wins.opened[-1]["cmd"]
    assert ask(base, ck, "/api/restart", {"w": wins.wins[-1]["id"], "profile": "antigravity"})[0] == 403


@pytest.mark.parametrize(("who", "codex", "agy"), [
    ({}, True, True), ({"person": 2}, False, False), ({"person": 2, "state": {"agy_members": True}}, False, True),
    ({"rec": {}}, False, False), ({"rec": {"agents": ["codex"]}}, True, False),
    ({"rec": {"agents": ["codex", "antigravity"], "mode": focus.DEMO}}, False, False),
    ({"rec": {"agents": ["codex", "antigravity"], "space": "s"}}, False, False)])
def test_the_rule(who, codex, agy):
    assert (not gate.why("codex", **who), not gate.why("antigravity", **who)) == (codex, agy)
    for agent in ("", "claude", "pi", "opencode", "hermes", "openrouter", "нет такого"):
        assert gate.why(agent, **who) == ""


def test_bot_menu_asks_the_same_rule(house, monkeypatch):
    from gas_pult import session_ops
    p, _, wins, *_ = house
    monkeypatch.setattr(p.pult, "countries", lambda uid: {"NL"})
    with pytest.raises(ValueError, match="только у владельца"):
        session_ops.apply_bot_choice(p.pult, wins.windows()[0], executor="codex", provider="codex", uid=2)
    reg = executors.registry(state={}, countries={"NL"}, owner=False)
    assert "codex" not in {e["id"] for e in reg["executors"]}


@pytest.mark.parametrize("agent", ["codex", "antigravity", "pi", "opencode", "hermes"])
def test_owner_switches_to_any_agent_in_the_bot(house, monkeypatch, agent):
    """Бот сверял со странами имя агента, а не поставщика его модели: Codex и Antigravity в «Сменить модель» отвечали
    «запрещён настройками страны» и самому владельцу."""
    from gas_pult import session_ops
    p, _, wins, *_ = house
    monkeypatch.setattr(harness.HARNESSES[agent], "launch", lambda *a, **k: f"run {agent}")
    monkeypatch.setattr(p.pult, "countries", lambda uid: {"NL"})
    monkeypatch.setattr(p.pult, "leave", lambda w, *a: "закрыто")
    monkeypatch.setattr(p.pult, "say_when_ready", lambda *a, **k: "")
    assert session_ops.apply_bot_choice(p.pult, wins.windows()[0], executor=agent, provider=agent, uid=1)["id"]
    assert wins.opened[-1]["cmd"] == f"run {agent}"
    monkeypatch.setattr(p.pult, "countries", lambda uid: {"KP"})                  # запрет поставщика — по-прежнему
    with pytest.raises(ValueError, match="настройками страны"):
        session_ops.apply_bot_choice(p.pult, wins.windows()[0], executor=agent, provider=agent, uid=1)


def test_nobody_writes_the_rule_again():
    """Признаки агентов читают только gate.py и сами адаптеры: вторая копия условия — снова дыра."""
    src = Path(gate.__file__).parent
    bad = [f"{f.relative_to(src)}:{n}" for f in src.rglob("*.py") if f.name not in ("gate.py", "harness.py")
           for n, line in enumerate(f.read_text().splitlines(), 1)
           if re.search(r"""getattr\([^)]*\)?,\s*["'](OWNER_ONLY|NO_GUEST)["']""", line)]
    assert bad == ["panel/closed.py:148"], bad                         # участнику чат Codex продолжает Claude
