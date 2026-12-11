"""Доступ фокус-ссылок к Codex и Antigravity по явному разрешению владельца (rec['agents'])
и сохранение копий журналов при переключении на запасной поставщик (Focus.adopt_copy)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from gas_pult import executors, focus, harness, webapp
from gas_pult.config import Config
from gas_pult.panel.focus import FocusPart


def test_allowed_agents_and_set_agents(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    rec = f.new({"id": "", "path": str(tmp_path), "name": "Proj"}, by=1, proj="p1")
    rid = rec["id"]
    assert focus.Focus.allowed_agents(f._load()[rid]) == set()

    got = f.set_agents(rid, ["codex", "antigravity"])
    assert got == ["antigravity", "codex"]
    assert focus.Focus.allowed_agents(f._load()[rid]) == {"codex", "antigravity"}
    assert f.listing()[0]["agents"] == ["antigravity", "codex"]

    # Демо-ссылке нельзя включать агентов
    demo = f.new({"id": "", "path": str(tmp_path), "name": "Demo"}, by=1, proj="p1", mode=focus.DEMO)
    assert f.set_agents(demo["id"], ["codex"]) == []
    assert focus.Focus.allowed_agents(f._load()[demo["id"]]) == set()


def test_adopt_copy_adds_new_sid_to_live_links(tmp_path):
    f = focus.Focus(tmp_path / "focus.json")
    r1 = f.new({"id": "", "path": str(tmp_path), "name": "Client"}, by=1, proj="p1")
    r2 = f.new({"id": "", "path": str(tmp_path), "name": "Client"}, by=1, proj="p1")
    other = f.new({"id": "", "path": str(tmp_path), "name": "Other"}, by=1, proj="p2")

    f.add_chat(r1["id"], "old-sid-1")
    n = f.adopt_copy("old-sid-1", "new-copy-sid")
    assert n >= 1
    d = f._load()
    assert "new-copy-sid" in d[r1["id"]]["sids"]
    assert "new-copy-sid" in d[r2["id"]]["sids"]          # sync_people перенёс на вторую ссылку того же человека
    assert "new-copy-sid" not in (d[other["id"]].get("sids") or [])

    # По метке @gas_pult_focus окна, даже если old_sid не был в sids
    assert f.adopt_copy("", "by-tag-sid", rids=[other["id"]]) == 1
    assert "by-tag-sid" in f._load()[other["id"]]["sids"]


def test_executors_and_focus_window_access(tmp_path, monkeypatch):
    monkeypatch.setattr(harness.HARNESSES["codex"], "binary", lambda: "/bin/codex")
    monkeypatch.setattr(harness.HARNESSES["antigravity"], "binary", lambda: "/bin/agy")
    monkeypatch.setattr(executors, "codex_login", lambda b, now, run=None: (True, now))

    # По умолчанию фокус-гостю Codex и Antigravity скрыты
    reg_def = executors.registry(state={}, countries={"NL"}, owner=False, guest=True)
    ids_def = {e["id"] for e in reg_def["executors"]}
    assert "codex" not in ids_def and "antigravity" not in ids_def

    # С allow_agents — оба видны и доступны
    reg_ok = executors.registry(state={}, countries={"NL"}, owner=False, guest=True,
                                allow_agents={"codex", "antigravity"})
    by_id = {e["id"]: e for e in reg_ok["executors"]}
    assert "codex" in by_id and by_id["codex"]["usable"]
    assert "antigravity" in by_id and by_id["antigravity"]["usable"]

    # focus_wins / focus_owns пускают окно Antigravity только при разрешении в записи ссылки
    wins = [{"id": "@1", "path": "/p", "harness": "claude", "focus": "aaa"},
            {"id": "@2", "path": "/p", "harness": "antigravity", "focus": "aaa"}]
    me = type("P", (), {
        "tmux": type("T", (), {
            "windows": lambda self: wins,
            "window": lambda self, i: next((w for w in wins if w["id"] == i), None),
            "all_spaces": lambda self: __import__("contextlib").nullcontext(),
        })(),
        "project_data": lambda self: {},
        "project_of": lambda self, pd, w: "p1",
        "focus_spawned": lambda self, rec: set(),
    })()
    rec_no = {"id": "aaa", "proj": "p1"}
    rec_ok = {"id": "aaa", "proj": "p1", "agents": ["codex", "antigravity"]}
    assert FocusPart.focus_wins(me, rec_no) == {"@1"}
    assert FocusPart.focus_owns(me, rec_no, "@2") is False
    assert FocusPart.focus_wins(me, rec_ok) == {"@1", "@2"}
    assert FocusPart.focus_owns(me, rec_ok, "@2") is True


def test_http_focus_meta_and_session_with_allowed_agents(tmp_path, monkeypatch):
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    p.people.accept(1)
    p.people.set_country(1, chosen="NL")
    pid = p.projects.create(str(proj_dir), "Proj")
    p.project_data(wins=[], fresh=True)

    monkeypatch.setattr(harness.HARNESSES["codex"], "binary", lambda: "/bin/codex")
    monkeypatch.setattr(harness.HARNESSES["antigravity"], "binary", lambda: "/bin/agy")
    opened = []
    monkeypatch.setattr(p, "open_in", lambda path, profile="", person=None, uid=None, **kw:
                        opened.append((profile, kw.get("guest"))) or {"id": "@99", "sid": ""})
    monkeypatch.setattr(p.tmux, "set_focus", lambda wid, val: None)

    link_no = p.focus.new({"id": "", "path": str(proj_dir), "name": "No"}, by=1, proj=pid)
    ck_no, _ = p.focus.open(link_no["token"], "", "Test")

    link_ok = p.focus.new({"id": "", "path": str(proj_dir), "name": "Ok"}, by=1, proj=pid)
    p.focus.set_agents(link_ok["id"], ["codex", "antigravity"])
    ck_ok, _ = p.focus.open(link_ok["token"], "", "Test")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def req(path, ck, body=None):
        r = urllib.request.Request(
            base + path,
            json.dumps(body).encode() if body is not None else None,
            {"Content-Type": "application/json", "X-Gp-Focus": "1", "Cookie": f"{focus.COOKIE}={ck}"},
        )
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    try:
        st, m_no = req("/api/meta", ck_no)
        assert st == 200 and m_no["agents"] == []
        assert req("/api/project/session", ck_no, {"id": pid, "profile": "codex"})[0] == 403
        assert req("/api/project/session", ck_no, {"id": pid, "profile": "antigravity"})[0] == 403

        st, m_ok = req("/api/meta", ck_ok)
        assert st == 200 and {a["id"] for a in m_ok["agents"]} == {"codex", "antigravity"}
        assert req("/api/project/session", ck_ok, {"id": pid, "profile": "codex"})[0] == 200
        assert req("/api/project/session", ck_ok, {"id": pid, "profile": "antigravity"})[0] == 200
        assert opened == [("codex", True), ("antigravity", True)]
    finally:
        srv.shutdown()
        srv.server_close()
