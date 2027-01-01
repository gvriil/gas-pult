"""Свои интеграции пространства (GAS-38 (в), space_mcp.py): у каждого пространства свои ключи и подключения.

Настоящие серверы tmux по коротким сокетам (фикстура ``world`` из tests/test_tenant_testers.py): пространства без
sudo, команды в пространстве — ``tmux run-shell`` его сервера. Проверяем: тестировщик видит и меняет только своё
(чужое пространство и интеграции владельца — нет); ключ — в файлах пространства (0600), но не в ответах API, не в
журнале событий и не в строке команды; наблюдатель не подключает; владелец видит только названия и своих интеграций
не теряет; опасные знаки в имени и в значениях не исполняются.
"""

import json
import os
import stat
import subprocess

import pytest
from test_tenant_testers import MEMBER, OWNER, TESTER, call, world  # noqa: F401

from gas_pult import mcp, space_mcp, space_sessions

VIEWER, OTHER_T = 7104, 7105
KEY = "github_pat_FAKE0000TEST1111NOTREAL"          # заведомо ненастоящий ключ
SKEY = "FAKE-search-key-not-real-0000"


def cj(w, slug):
    f = w["root"] / slug / "config/claude/.claude.json"
    return json.loads(f.read_text()) if f.exists() else {}


def person(w, uid, role, tenant):
    p = w["p"]
    p.people.add(uid, role, "Ещё", tenant=tenant)
    p.people.accept(uid)
    p.people.set_country(uid, chosen="NL")
    w["tok"][uid] = p.auth.issue(uid)


def seed_other(w):
    f = w["root"] / "other/config/claude/.claude.json"
    f.write_text(json.dumps({"mcpServers": {"other-crm": {"type": "http", "url": "https://crm.example/mcp",
                                                           "headers": {"Authorization": "Bearer OTHER-FAKE"}}}}))
    return f


def no_owner_cli(monkeypatch):
    """Интеграции владельца — ``claude mcp`` его папки: из панели пространства они не вызываются."""
    calls = []
    monkeypatch.setattr(mcp, "_claude", lambda *a, **k: calls.append(a) or None)
    return calls


@pytest.fixture(autouse=True)
def agree(request):
    """Согласие тестировщика на подключения (consents.py) — заранее; без него — test_space_add_needs_consent."""
    if "world" not in request.fixturenames or "needs_consent" in request.node.name:
        return
    w = request.getfixturevalue("world")
    for what in ("mcp:github", "mcp:websearch", "mcp:http", "mcp:gcal", "mcp:icloud", "mcp:lagoda-memory"):
        assert call(w, "/api/consent", {"what": what, "accepted": True})[0] == 200


def test_space_add_needs_consent(world, monkeypatch):  # noqa: F811
    w, _ = world, no_owner_cli(monkeypatch)
    code, d = call(w, "/api/space/mcp/add", {"preset": "github", "name": "github", "values": {"token": KEY}})
    assert code == 409 and d["code"] == "consent" and d["what"] == "mcp:github" and KEY not in json.dumps(d)
    assert not cj(w, "demo").get("mcpServers")                       # без согласия ничего не записано
    assert call(w, "/api/consent", {"what": "mcp:github"})[0] == 400   # без галочки — нет
    assert call(w, "/api/consent", {"what": "mcp:github", "accepted": True})[0] == 200
    assert call(w, "/api/space/mcp/add", {"preset": "github", "name": "github", "values": {"token": KEY}})[0] == 200


def test_tester_adds_lists_removes_own_key_not_in_answers(world, monkeypatch):  # noqa: F811
    w, calls = world, no_owner_cli(monkeypatch)
    seen = []
    real_sh = space_sessions.sh
    monkeypatch.setattr(space_sessions, "sh", lambda slug, script, timeout=30: seen.append(script)
                        or real_sh(slug, script, timeout))
    code, d = call(w, "/api/space/mcp")
    assert code == 200 and d["servers"] == [] and d["space"] == "demo"
    ids = {p["id"] for p in d["presets"]}
    assert {"github", "linear", "websearch", "http"} <= ids and not ids & {"stdio", "drive", "docs", "gdrive"}
    code, d = call(w, "/api/space/mcp/add", {"preset": "github", "name": "github", "values": {"token": KEY}})
    assert code == 200, d
    assert KEY not in json.dumps(d) and [x["name"] for x in d["servers"]] == ["github"]
    assert d["servers"][0]["target"] == "https://api.githubcopilot.com"
    # ключ — у пространства, в его .claude.json (0600), как у claude mcp add-json
    assert cj(w, "demo")["mcpServers"]["github"]["headers"]["Authorization"] == "Bearer " + KEY
    assert stat.S_IMODE(os.stat(w["root"] / "demo/config/claude/.claude.json").st_mode) == 0o600
    assert not any(KEY in s for s in seen)                        # не в строке команды (видна в списке процессов)
    code, d = call(w, "/api/space/mcp")
    assert code == 200 and KEY not in json.dumps(d)
    ev = w["p"].cfg.data / "chat-events.jsonl"
    assert not ev.exists() or KEY not in ev.read_text()
    code, d = call(w, "/api/space/mcp/remove", {"name": "github"})
    assert code == 200 and d["servers"] == [] and "github" not in cj(w, "demo").get("mcpServers", {})
    assert calls == []                                            # owner's claude mcp — не трогали


def test_websearch_key_file_0600_not_in_config(world, monkeypatch):  # noqa: F811
    w = world
    no_owner_cli(monkeypatch)
    code, d = call(w, "/api/space/mcp/add", {"preset": "websearch", "name": "websearch",
                                             "values": {"engine": "brave", "token": SKEY}})
    assert code == 200, d
    kf = w["root"] / "demo/config/mcp/websearch.key"
    assert kf.read_text().strip() == SKEY and stat.S_IMODE(kf.stat().st_mode) == 0o600
    assert (w["root"] / "demo/config/mcp/base_mcp.py").is_file()
    rec = cj(w, "demo")["mcpServers"]["websearch"]
    assert SKEY not in json.dumps(rec) and rec["env"]["GAS_SEARCH_KEY_FILE"] == str(kf)
    assert SKEY not in json.dumps(d)
    assert call(w, "/api/space/mcp/remove", {"name": "websearch"})[0] == 200
    assert not kf.exists()


def test_other_space_and_owner_not_visible(world, monkeypatch):  # noqa: F811
    w = world
    calls = no_owner_cli(monkeypatch)
    f = seed_other(w)
    before = f.read_text()
    code, d = call(w, "/api/space/mcp?space=other")                # чужое пространство из запроса — не берётся
    assert code == 200 and d["space"] == "demo" and "other-crm" not in json.dumps(d)
    code, d = call(w, "/api/space/mcp/remove", {"name": "other-crm", "space": "other"})
    assert code == 400 and f.read_text() == before
    code, _ = call(w, "/api/space/mcp/add", {"preset": "github", "name": "x1", "space": "other",
                                             "values": {"token": KEY}})
    assert code == 200 and "x1" not in json.loads(f.read_text())["mcpServers"] and "x1" in cj(w, "demo")["mcpServers"]
    # интеграции владельца пространству закрыты
    code, d = call(w, "/api/mcp")                                           # с #980 — свой ответ, но без чужих (#772)
    assert code == 200 and [s["name"] for s in d["servers"]] == ["x1"] and "shared" in d
    assert call(w, "/api/mcp/add", {"preset": "github", "name": "gh", "values": {"token": KEY}})[0] == 403
    assert call(w, "/api/mcp/remove", {"name": "github"})[0] == 403
    # тестировщик пространства other видит своё, не demo
    person(w, OTHER_T, "member", "other")
    code, d = call(w, "/api/space/mcp", who=OTHER_T)
    assert code == 200 and [x["name"] for x in d["servers"]] == ["other-crm"] and "OTHER-FAKE" not in json.dumps(d)
    assert calls == []


def test_viewer_cannot_add_member_has_no_space(world, monkeypatch):  # noqa: F811
    w = world
    no_owner_cli(monkeypatch)
    person(w, VIEWER, "viewer", "demo")
    assert call(w, "/api/space/mcp", who=VIEWER)[0] == 200
    assert call(w, "/api/space/mcp/add", {"preset": "github", "name": "github", "values": {"token": KEY}},
                who=VIEWER)[0] == 403
    assert call(w, "/api/space/mcp/remove", {"name": "github"}, who=VIEWER)[0] == 403
    assert "github" not in cj(w, "demo").get("mcpServers", {})
    assert call(w, "/api/space/mcp", who=MEMBER)[0] == 400       # не тестировщик — пространства нет


def test_owner_sees_names_only_and_keeps_own(world, monkeypatch):  # noqa: F811
    w = world
    calls = no_owner_cli(monkeypatch)
    assert call(w, "/api/space/mcp/add", {"preset": "github", "name": "github", "values": {"token": KEY}})[0] == 200
    code, d = call(w, "/api/space/mcp?space=demo", who=OWNER)
    assert code == 200 and [x["name"] for x in d["servers"]] == ["github"]
    assert KEY not in json.dumps(d)
    # владелец из панели пространство не меняет (у него pult-tenant), и его интеграции — не затронуты
    assert call(w, "/api/space/mcp/add", {"preset": "github", "name": "g2", "space": "demo",
                                          "values": {"token": KEY}}, who=OWNER)[0] == 400
    assert call(w, "/api/space/mcp/remove", {"name": "github", "space": "demo"}, who=OWNER)[0] == 400
    assert "github" in cj(w, "demo")["mcpServers"] and calls == []


def test_reserved_and_dangerous_names_not_executed(world, monkeypatch, tmp_path):  # noqa: F811
    w = world
    no_owner_cli(monkeypatch)
    (w["root"] / "demo/config/claude/.claude.json").write_text(json.dumps(
        {"mcpServers": {"browser-local": {"type": "stdio", "command": "/usr/bin/python3"}}, "other": 1}))
    pwn = tmp_path / "pwned"
    for name in ("a; rm -rf ~", f"x$(touch {pwn})", "browser-local", "../x"):
        code, _ = call(w, "/api/space/mcp/add", {"preset": "github", "name": name, "values": {"token": KEY}})
        assert code == 400
    assert call(w, "/api/space/mcp/remove", {"name": "browser-local"})[0] == 400
    assert call(w, "/api/space/mcp/remove", {"name": "a; rm -rf ~"})[0] == 400
    # значения с командной подстановкой — только данные (через буфер tmux, не через оболочку)
    bad = f"'; touch {pwn}; echo '$(touch {pwn})`touch {pwn}`"
    code, d = call(w, "/api/space/mcp/add", {"preset": "http", "name": "crm",
                                             "values": {"url": "https://crm.example/mcp", "token": bad}})
    assert code == 200, d
    assert not pwn.exists() and (w["root"] / "demo/home").is_dir()
    got = cj(w, "demo")
    assert got["mcpServers"]["crm"]["headers"]["Authorization"] == "Bearer " + bad
    assert got["other"] == 1 and "browser-local" in got["mcpServers"]       # чужие поля .claude.json — на месте
    names = {x["name"]: x for x in call(w, "/api/space/mcp")[1]["servers"]}
    assert names["browser-local"]["removable"] is False and names["crm"]["target"] == "https://crm.example"


def test_url_with_key_cut_to_service():
    rows = space_mcp.public([{"name": "x", "type": "http", "url": "https://h.example/mcp?api_key=SECRET"}])
    assert rows == [{"name": "x", "type": "http", "target": "https://h.example", "removable": True}]


GURL = "https://calendar.google.com/calendar/ical/fake%40example.test/private-FAKE0000/basic.ics"     # ненастоящая


def test_gcal_in_space_files_0600_link_not_in_config_or_answers(world, monkeypatch):  # noqa: F811
    w = world
    no_owner_cli(monkeypatch)
    assert "gcal" in {p["id"] for p in call(w, "/api/space/mcp")[1]["presets"]}
    code, d = call(w, "/api/space/mcp/add", {"preset": "gcal", "name": "gcal", "values": {"token": GURL}})
    assert code == 200, d
    base = w["root"] / "demo/config/mcp"
    kf = base / "gcal.calendar/calendar-google.json"
    assert json.loads(kf.read_text()) == {"kind": "ics", "url": GURL} and stat.S_IMODE(kf.stat().st_mode) == 0o600
    assert (base / "calendar_mcp.py").is_file() and (base / "_core.py").is_file()
    rec = cj(w, "demo")["mcpServers"]["gcal"]
    assert GURL not in json.dumps(rec) and rec["env"] == {"GAS_CAL_KEY_DIR": str(base / "gcal.calendar"),
                                                           "GAS_CAL_WRITE": "0"}
    assert rec["args"] == [str(base / "calendar_mcp.py")] and GURL not in json.dumps(d)
    assert not (w["root"] / "other/config/mcp/gcal.calendar").exists()             # чужое пространство не тронуто
    assert call(w, "/api/space/mcp/remove", {"name": "gcal"})[0] == 200
    assert not kf.exists() and not kf.parent.exists()


def test_gcal_bad_link_refused_before_anything_written(world, monkeypatch):  # noqa: F811
    w = world
    no_owner_cli(monkeypatch)
    for bad in ("https://evil.example/calendar/ical/x/basic.ics", "", "http://calendar.google.com/calendar/ical/x.ics"):
        assert call(w, "/api/space/mcp/add", {"preset": "gcal", "name": "gcal", "values": {"token": bad}})[0] == 400
    assert not (w["root"] / "demo/config/mcp/gcal.calendar").exists()


def test_copies_refreshed_on_listing(world, monkeypatch):  # noqa: F811
    w = world
    no_owner_cli(monkeypatch)
    assert call(w, "/api/space/mcp/add", {"preset": "gcal", "name": "gcal", "values": {"token": GURL}})[0] == 200
    f = w["root"] / "demo/config/mcp/calendar_mcp.py"
    f.write_text("# устарела\n")
    assert call(w, "/api/space/mcp")[0] == 200                                     # список сверяет и обновляет копии
    assert f.read_text() == mcp.CAL_SERVER.read_text(encoding="utf-8")


def test_copied_calendar_program_starts_standalone(world, monkeypatch, tmp_path):  # noqa: F811
    import subprocess
    import sys
    w = world
    no_owner_cli(monkeypatch)
    assert call(w, "/api/space/mcp/add", {"preset": "gcal", "name": "gcal", "values": {"token": GURL}})[0] == 200
    base = w["root"] / "demo/config/mcp"
    env = {"PATH": os.environ.get("PATH", ""), "GAS_CAL_KEY_DIR": str(base / "gcal.calendar"), "GAS_CAL_WRITE": "0",
           "HOME": str(tmp_path)}
    req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
    r = subprocess.run([sys.executable, str(base / "calendar_mcp.py")], input=req, capture_output=True, text=True,
                       timeout=20, env=env, cwd=str(tmp_path))
    assert "calendar_list_events" in r.stdout, (r.stdout[-300:], r.stderr[-300:])
    assert GURL not in r.stdout and GURL not in r.stderr


APW = "abcd" + "efgh" + "ijkl" + "mnop"                     # заведомо ненастоящий пароль приложения Apple


def test_icloud_in_space_read_only_file_0600_password_not_in_config(world, monkeypatch):  # noqa: F811
    w = world
    no_owner_cli(monkeypatch)
    assert "icloud" in {p["id"] for p in call(w, "/api/space/mcp")[1]["presets"]}
    vals = {"user": "me@icloud.com", "token": APW, "write": "1"}      # «создавать» в пространстве игнорируется
    code, d = call(w, "/api/space/mcp/add", {"preset": "icloud", "name": "icloud", "values": vals})
    assert code == 200, d
    base = w["root"] / "demo/config/mcp"
    kf = base / "icloud.calendar/calendar-icloud.json"
    got = json.loads(kf.read_text())
    assert got == {"kind": "caldav", "url": "https://caldav.icloud.com/", "user": "me@icloud.com", "app_password": APW}
    assert stat.S_IMODE(kf.stat().st_mode) == 0o600 and (base / "calendar_mcp.py").is_file()
    rec = cj(w, "demo")["mcpServers"]["icloud"]
    assert APW not in json.dumps(rec) and APW not in json.dumps(d)
    assert rec["env"] == {"GAS_CAL_KEY_DIR": str(base / "icloud.calendar"), "GAS_CAL_WRITE": "0"}      # только чтение
    assert not (w["root"] / "other/config/mcp/icloud.calendar").exists()        # чужое — не тронуто
    assert call(w, "/api/space/mcp/remove", {"name": "icloud"})[0] == 200
    assert not kf.exists() and not kf.parent.exists()


def test_icloud_in_space_bad_credentials_write_nothing(world, monkeypatch):  # noqa: F811
    w = world
    no_owner_cli(monkeypatch)
    for vals in ({"user": "x", "token": APW}, {"user": "me@icloud.com", "token": "обычный-пароль"}):
        body = {"preset": "icloud", "name": "icloud", "values": {**vals, "write": "0"}}
        code, _ = call(w, "/api/space/mcp/add", body)
        assert code == 400
    assert not (w["root"] / "demo/config/mcp/icloud.calendar").exists()


def test_icloud_check_route_open_to_space_member(world, monkeypatch):  # noqa: F811
    from gas_pult import calkeys
    w = world
    ok = {"ok": True, "calendars": 1, "checked": "календарей в iCloud: 1"}
    monkeypatch.setattr(calkeys, "icloud_check", lambda u, t: ok)
    code, d = call(w, "/api/calendars/icloud/check", {"user": "me@icloud.com", "token": APW})
    assert code == 200 and d["ok"] and APW not in json.dumps(d)


def test_workspace_memory_in_space(world, monkeypatch):  # noqa: F811
    """«Рабочая память»: код и база — в пространстве, хук — в его настройках; отключили — хука нет, база цела."""
    w, _ = world, no_owner_cli(monkeypatch)
    base = w["root"] / "demo"
    st = base / "config/claude/settings.json"
    st.write_text('{"model": "opus"}')
    assert call(w, "/api/space/mcp/add", {"preset": mcp.WORKSPACE, "name": "mem", "values": {}})[0] == 400
    for bad in ("/etc", "../other", "~/x", "a:/etc"):
        assert call(w, "/api/space/mcp/add", {"preset": mcp.WORKSPACE, "name": mcp.WORKSPACE,
                                              "values": {"folder": bad}})[0] == 400
    code, d = call(w, "/api/space/mcp/add", {"preset": mcp.WORKSPACE, "name": mcp.WORKSPACE, "values": {}})
    assert code == 200, d
    rec = cj(w, "demo")["mcpServers"][mcp.WORKSPACE]
    assert rec["env"]["GAS_WS_ID"] == "s:demo" and all(
        str(base) in x for k in ("GAS_WS_ROOT", "GAS_WS_FILES", "PYTHONPATH") for x in rec["env"][k].split(":"))
    assert "GAS_WS_ID=s:demo" in st.read_text() and '"model": "opus"' in st.read_text()
    (base / "home/Документы/правила.md").write_text("Склад открыт с 9 до 18.", encoding="utf-8")
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": "workspace_kb_search", "arguments": {"query": "когда открыт склад"}}}
    r = subprocess.run([rec["command"], *rec["args"]], input=json.dumps(msg) + "\n", capture_output=True, text=True,
                       env={"PATH": os.environ["PATH"], **rec["env"]}, timeout=60)
    assert "с 9 до 18" in r.stdout, r.stderr
    lib = base / "config/mcp/lib/gas_pult/workspace"
    (lib / "kb.py").write_text("# старая версия")
    (lib / "words.py").unlink()                                      # в новой версии пульта появился файл
    assert call(w, "/api/space/mcp")[0] == 200
    assert "def search" in (lib / "kb.py").read_text() and (lib / "words.py").is_file()
    assert call(w, "/api/space/mcp/remove", {"name": mcp.WORKSPACE})[0] == 200
    assert json.loads(st.read_text()) == {"model": "opus"} and (base / "data/workspace/context.sqlite3").is_file()
    assert not (w["root"] / "other/config/mcp").exists()
