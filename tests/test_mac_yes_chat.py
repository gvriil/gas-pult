"""«Да» доводит дело до конца (владелец 01.01: «один раз подтвердил — этого достаточно»).

Действие на компьютере выполняет агент: черновик помнит его чат, и после «Да» пульт сам пишет туда «Выполни его».
Событие календаря и письмо в «Черновики» выполняет код панели. tmux и компьютер здесь — подделки.
"""

import json
import subprocess
import time
import urllib.request

import pytest
from test_bridge_install import FakeWS, answer, draft_id
from test_project_chats import call
from test_project_chats import server as server

from gas_pult import bridge, inbox, space_channels, webapp, webauth
from gas_pult.connectors import _core

REAL_RUN = subprocess.run      # ``server`` подменяет subprocess.run, а список черновиков читает отдельный процесс


def df(i=1, **extra):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call",
            "params": {"name": "run_allowed", "arguments": {"command": "df -h", **extra}}}


def rpc(p, base, msg, window="", space=""):
    """Запрос агента через мост: ``window`` — окно, откуда он запущен; ``space`` — токен моста пространства."""
    head = {"X-GP-Space-Token": space} if space else {"X-GP-Local": webapp.bridge_local_token(p.cfg.data)}
    req = urllib.request.Request(base + "/api/bridge/rpc", json.dumps({"msg": msg, "window": window}).encode(),
                                 {"Content-Type": "application/json", **head})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def said(out):
    return out["result"]["content"][0]["text"]


def owner(p):
    """Вход владельца старше суток: у свежего «Да» просит ещё и код (это проверяет свой тест)."""
    tok = p.auth.issue(1)
    d = p.auth._load()
    d[webauth._h(tok)]["created"] = time.time() - webauth.CONFIRM_FRESH - 60
    p.auth._save(d)
    return tok


@pytest.fixture
def mac(server, monkeypatch):
    p, base, wins, *_ = server
    monkeypatch.setattr(subprocess, "run", REAL_RUN)
    known = {("@1", "#{pane_id}"): "%7\n", ("%7", "#{window_id}"): "@1\n"}
    monkeypatch.setattr(wins, "run", lambda *a, **k: known.get(a[3:5], ""))
    dev = p.devices.claim(p.devices.pair_code()["code"], "Мак мамы", "darwin")
    ws = FakeWS(p.hub, dev["id"], answer)
    p.hub.attach(dev["id"], ws)
    yield p, base, owner(p), ws
    p.hub.detach(dev["id"], ws)


def test_yes_on_computer_action_returns_to_agent_chat(mac):
    """Черновик знает чат агента: обе карточки («Ждут «Да»» и «Компьютеры») отдают его окно, после «Да» действие
    выполняется ровно один раз."""
    p, base, tok, ws = mac
    out = rpc(p, base, df(), "@1")
    pid, text = draft_id(out), said(out)
    assert "пульт сам напишет сюда «Выполни его»" in text and "в чате «Да» не спрашивайте" in text
    assert not ws.sent and _core._load("mac", pid)["pane"] == "%7"
    for path in ("/api/drafts", "/api/bridge/drafts"):
        code, d = call(base, path, tok=tok)
        (x,) = d["drafts"]
        assert code == 200 and (x["id"], x["w"]) == (pid, "@1") and "pane" not in x, d
    assert "нет подтверждения" in json.dumps(rpc(p, base, df(2, draft=pid), "@1"), ensure_ascii=False)
    assert not ws.sent                                                            # без «Да» — ничего
    assert call(base, "/api/drafts/yes", {"svc": "mac", "id": pid}, tok) == (200, {"ok": True})   # пишет страница
    assert said(rpc(p, base, df(3, draft=pid), "@1")).startswith("Filesystem")
    (sent,) = ws.sent
    assert sent["params"]["arguments"] == {"argv": ["df", "-h"], "_confirmed": pid}
    assert "error" in rpc(p, base, df(4, draft=pid), "@1") and len(ws.sent) == 1   # второй раз — нет


@pytest.mark.parametrize("window", ["", "@99", "x; id"])
def test_no_chat_then_human_is_told_to_write(mac, window):
    """Окна нет (или это не окно) — черновик всё равно ждёт «Да», но без чата: человек напишет агенту сам."""
    p, base, tok, _ws = mac
    out = rpc(p, base, df(), window)
    assert "человек напишет сюда «выполни черновик»" in said(out)
    (x,) = call(base, "/api/bridge/drafts", tok=tok)[1]["drafts"]
    assert x["id"] == draft_id(out) and "w" not in x and "pane" not in x
    (x,) = call(base, "/api/drafts", tok=tok)[1]["drafts"]
    assert not x.get("w")


class Tm:
    def __init__(self, got):
        self.got, self.asked = got, []

    def run(self, *a):
        self.asked.append(a)
        if isinstance(self.got, Exception):
            raise self.got
        return self.got


def test_pane_of_only_real_window():
    tm = Tm("%7\n")
    assert bridge.pane_of(tm, "@1") == "%7"
    assert tm.asked == [("display-message", "-p", "-t", "@1", "#{pane_id}")]
    for w in ("", "1", "@", "@1; new-window", "main:1", None):                   # не номер окна — tmux не зовём
        assert bridge.pane_of(tm, w) == ""
    assert len(tm.asked) == 1
    for got in ("", "no such window", "%x", "%7 %8", FileNotFoundError("tmux"), subprocess.TimeoutExpired("tmux", 5)):
        assert bridge.pane_of(Tm(got), "@1") == ""


def test_space_agent_window_is_not_owner_window(server, monkeypatch):
    """Номера окон пространства и владельца совпадают (@1): окно агента пространства в черновик не берём."""
    p, base, *_ = server
    got = []
    monkeypatch.setattr(p, "bridge_space", lambda tok: "demo" if tok else "")
    monkeypatch.setattr(p, "bridge_space_allowed", lambda slug: set())
    monkeypatch.setattr(space_channels, "enabled", lambda cfg, slug: False)
    monkeypatch.setattr(p.hub, "call", lambda msg, did="", **k: got.append(k["window"]))
    rpc(p, base, df(), "@1", space="токен-пространства".encode().hex())
    rpc(p, base, df(), "@1")
    assert got == ["", "@1"]


@pytest.mark.parametrize("svc, act", [("cal", "create"), ("mail", "draft"), ("mail", "send")])
def test_yes_is_done_by_panel(server, monkeypatch, svc, act):
    """Событие календаря и письмо в «Черновики» — как отправка: «Да» сразу выполняет панель, агента не ждём."""
    p, base, *_ = server
    monkeypatch.setattr(subprocess, "run", REAL_RUN)
    ran = []
    monkeypatch.setattr(inbox, "run_own", lambda s, i: ran.append((s, i)))
    pid = _core.propose(svc, act, {"x": 1}, "Проверка: одно действие")["id"]
    assert call(base, "/api/drafts/yes", {"svc": svc, "id": pid}, owner(p)) == (200, {"ok": True, "auto": True})
    for _ in range(100):
        if ran:
            break
        time.sleep(0.02)
    assert ran == [(svc, pid)]
