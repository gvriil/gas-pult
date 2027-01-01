"""Google Antigravity (``agy``) в пульте (Linear GAS-79, шаг 5): исполнитель в окне — лента и статус из журнала, модели
по табуляции, квота (1970 = «квоты нет»), признаки «нужен вход» / «нужно разрешение» / «квота», MCP без Google, свой
вход у каждого человека. Образцы — реальные ответы agy 1.5.26 от 08.12 (tests/fixtures/agy, agy_screens); настоящий
``agy`` тесты не запускают."""

import contextlib
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from gas_pult import agy_journal, gate, harness, humanize

FIX = Path(__file__).parent / "fixtures" / "agy"
SCREENS = Path(__file__).parent / "fixtures" / "agy_screens"
SID = "9e55765e-a820-4e1a-8fb6-f0d4ef38bb6f"
WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult"


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def screen(name: str) -> str:
    return (SCREENS / name).read_text(encoding="utf-8")


class Done:
    """Подмена subprocess.CompletedProcess."""

    def __init__(self, out="", err="", code=0):
        self.stdout, self.stderr, self.returncode = out, err, code


@pytest.fixture(autouse=True)
def _clean_cache():
    agy_journal.forget_status()
    agy_journal._versions.clear()
    yield
    agy_journal.forget_status()


@pytest.fixture
def agy_bin(tmp_path, monkeypatch):
    b = tmp_path / "bin" / "agy"
    b.parent.mkdir()
    b.write_text("#!/bin/sh\n")
    b.chmod(0o755)
    monkeypatch.setenv("GAS_PULT_AGY", str(b))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))   # не читать настоящий ~/.gemini/config
    return str(b)


def fake_agy(usage=None, calls=None, version="1.5.26\n"):
    """``run`` вместо subprocess.run: отвечает как agy и записывает вызовы."""
    def run(argv, **kw):
        if calls is not None:
            calls.append(argv[1:])
        if argv[1:] == ["--version"]:
            return Done(version)
        if argv[1:] == ["usage", "--json"]:
            return usage or Done(fx("usage.json"))
        if argv[1:] == ["models"]:
            return Done(fx("models.txt"))
        raise AssertionError(f"неожиданный вызов agy: {argv}")
    return run


# ---------- модели: делить по табуляции ----------
def test_models_split_by_tab_not_by_spaces():
    got = agy_journal.parse_models_output(fx("models.txt"))
    assert len(got) == 20                                      # черновик с \s{2,} находил 0 из 20
    first = got[0]
    assert first == {"id": "gemini-4-neon-high", "title": "Gemini 4 Neon (High)", "group": "gemini", "effort": "high"}
    assert {"id": "claude-opus-5-5-low", "title": "Claude Opus 5.5 (Low)", "group": "claude", "effort": "low"} in got
    assert next(m for m in got if m["id"] == "gemini-pro-orchestrator")["effort"] == ""   # усилия в слаге нет


def test_models_skip_spinner_header_and_junk():
    text = "Fetching available models...\r\n" + fx("models.txt") + "\n\nbad slug\twith space\n\tбез слага\n"
    got = agy_journal.parse_models_output(text)
    assert len(got) == 20 and all(re.match(r"^[a-z0-9-]+$", m["id"]) for m in got)
    assert agy_journal.parse_models_output("") == [] and agy_journal.parse_models_output(None) == []


def test_models_runs_agy_with_user_home(tmp_path):
    seen = []
    home = tmp_path / "people" / "7" / "claude"
    got = agy_journal.models("/bin/agy", home, run=lambda a, **k: seen.append(k) or Done(fx("models.txt")))
    assert len(got) == 20 and seen[0]["env"]["HOME"] == str(tmp_path / "people" / "7" / "agy")
    assert agy_journal.models("", None) == []
    assert agy_journal.models("/bin/agy", None, run=lambda a, **k: Done("", "x", 1)) == []


# ---------- квота: 1970 — «квоты нет», не «100 %» ----------
def test_usage_reset_1970_means_no_quota_not_full():
    groups = agy_journal.parse_usage(fx("usage.json"))
    gem, third = groups
    assert [b["window"] for b in gem["buckets"]] == ["weekly", "5h"] and all(b["granted"] for b in gem["buckets"])
    assert 0 < gem["buckets"][0]["pct"] <= 100
    assert not any(b["granted"] for b in third["buckets"]) and all(b["pct"] is None for b in third["buckets"])
    q = agy_journal.quota_summary(groups)
    assert "Claude и GPT: квоты нет" in q["summary"] and "Claude и GPT: неделя 100%" not in q["summary"]
    assert q["exhausted"] == [] and q["usable"] == ["Gemini"]


def usage_with(gemini=1.0, third=None, reset="2026-12-14T22:24:02Z"):
    d = json.loads(fx("usage.json"))
    g = d["command"]["data"]["groups"]
    for b in g[0]["buckets"]:
        b["remaining_fraction"], b["reset_time"] = gemini, reset
    if third is not None:
        for b in g[1]["buckets"]:
            b["remaining_fraction"], b["reset_time"] = third, reset
    return Done(json.dumps(d))


def test_status_quota_exhausted_per_model_group():
    run = fake_agy(usage_with(gemini=0.0, third=1.0))
    st = agy_journal.executor_status(None, "/bin/agy", model="gemini-4-neon-high", run=run, wait=True)
    assert st["state"] == "quota" and "Gemini" in st["line"] and "сброс" in st["line"] and st["action"]
    agy_journal.forget_status()
    st = agy_journal.executor_status(None, "/bin/agy", model="claude-sonnet-5-5-low", run=run, wait=True)
    assert st["state"] == "ready"                              # у Claude и GPT квота есть — другая группа
    agy_journal.forget_status()
    only = fake_agy(usage_with(gemini=0.0))                    # у второй группы квоты нет вовсе — работать нечем
    assert agy_journal.executor_status(None, "/bin/agy", model="claude-sonnet-5-5-low", run=only,
                                       wait=True)["state"] == "quota"


# ---------- статус исполнителя для реестра: кэш, без сети внутри запроса ----------
def test_status_ready_has_version_quota_and_data_class(agy_bin):
    st = agy_journal.executor_status(None, run=fake_agy(), wait=True)
    assert st["state"] == "ready" and st["installed"] and st["login"] is True and st["version"] == "1.5.26"
    assert st["data_class"] == "PUBLIC" and "PUBLIC" in st["data_note"] and st["checked_at"] > 0
    assert st["line"].startswith("Готов") and "Gemini: неделя" in st["line"] and st["quota"]["groups"]
    assert st["id"] == "antigravity" and not st["checking"] and st["warnings"] == []


def test_status_is_cached_and_does_not_call_agy_again(agy_bin):
    calls = []
    run = fake_agy(calls=calls)
    agy_journal.executor_status(None, run=run, wait=True)
    n = len(calls)
    for _ in range(5):                                         # повторные запросы панели — из кэша
        assert agy_journal.executor_status(None, run=run)["state"] == "ready"
    assert len(calls) == n and calls.count(["usage", "--json"]) == 1 and calls.count(["--version"]) == 1
    later = time.time() + agy_journal.STATUS_TTL + 1             # кэш старый — проверка заново (в потоке)
    st = agy_journal.executor_status(None, run=run, now=later, wait=True)
    assert st["state"] == "ready" and calls.count(["usage", "--json"]) == 2
    assert calls.count(["--version"]) == 1                      # версию спрашиваем, только если файл agy сменился


def test_status_not_ready_is_rechecked_faster_so_login_is_noticed(agy_bin):
    login = Done("", "Error: Please sign in to view account usage.", 1)
    calls = []
    agy_journal.executor_status(None, run=fake_agy(login, calls=calls), wait=True)
    soon = time.time() + agy_journal.RETRY_TTL + 1                  # человек вошёл — через минуту уже «готов»
    st = agy_journal.executor_status(None, run=fake_agy(calls=calls), now=soon, wait=True)
    assert st["state"] == "ready" and calls.count(["usage", "--json"]) == 2


def test_status_first_call_does_not_wait_for_agy(agy_bin):
    """HTTP-запрос панели не ждёт сеть: agy вызывается в потоке, ответ сразу — «проверяю»."""
    gate, started = threading.Event(), threading.Event()

    def slow(argv, **kw):
        started.set()
        gate.wait(5)
        return fake_agy()(argv, **kw)

    t0 = time.monotonic()
    st = agy_journal.executor_status(None, run=slow)
    assert time.monotonic() - t0 < 1 and st["state"] == "unknown" and st["checking"] and st["checked_at"] == 0
    assert started.wait(2)                                      # проверка пошла, но запрос её не ждал
    gate.set()
    for _ in range(100):
        st = agy_journal.executor_status(None, run=slow)
        if st["state"] == "ready":
            break
        time.sleep(0.05)
    assert st["state"] == "ready"


def test_status_needs_login_region_unknown(agy_bin):
    login = Done("", "Error: Please sign in to view account usage. Launch the CLI without arguments to sign in.", 1)
    st = agy_journal.executor_status(None, run=fake_agy(login), wait=True)
    assert st["state"] == "login" and st["login"] is False and "Нужен вход" in st["line"] and "ссылку" in st["action"]
    agy_journal.forget_status()
    region = Done("", "not eligible: Antigravity is not available in your location", 1)
    st = agy_journal.executor_status(None, run=fake_agy(region), wait=True)
    assert st["state"] == "region" and "другой аккаунт" in st["action"]
    agy_journal.forget_status()

    def boom(argv, **kw):
        if argv[1:] == ["--version"]:
            return Done("1.5.26")
        raise subprocess.TimeoutExpired(argv, 20)
    st = agy_journal.executor_status(None, run=boom, wait=True)
    assert st["state"] == "unknown" and "не проверено" in st["line"]    # не «доступен» и не «нужен вход»


def test_status_not_installed_never_runs_agy(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_AGY", str(tmp_path / "нет"))
    monkeypatch.setattr(agy_journal.shutil, "which", lambda n: None)
    monkeypatch.setattr(agy_journal.Path, "home", lambda: tmp_path)
    calls = []
    st = agy_journal.executor_status(None, run=fake_agy(calls=calls), wait=True)
    assert st["state"] == "not_installed" and not st["installed"] and calls == []
    assert agy_journal.models_cached(None, run=fake_agy(calls=calls), wait=True) == {"models": [], "checking": False}


def test_status_new_person_without_own_home_needs_login_without_running_agy(agy_bin, tmp_path):
    calls = []
    home = tmp_path / "people" / "42" / "claude"                 # папки agy ещё нет: человек не запускал Antigravity
    st = agy_journal.executor_status(home, run=fake_agy(calls=calls), wait=True)
    assert st["state"] == "login" and ["usage", "--json"] not in calls
    assert agy_journal.models_cached(home, run=fake_agy(calls=calls), wait=True)["models"] == []


def test_status_runs_with_person_home_and_owner_env(agy_bin, tmp_path):
    envs = []

    def run(argv, **kw):
        if argv[1:] == ["usage", "--json"]:
            envs.append(kw.get("env"))
        return fake_agy()(argv, **kw)
    home = tmp_path / "people" / "42" / "claude"
    (tmp_path / "people" / "42" / "agy").mkdir(parents=True)
    agy_journal.executor_status(home, run=run, wait=True)
    assert envs[-1]["HOME"] == str(tmp_path / "people" / "42" / "agy")     # свой вход у каждого
    agy_journal.executor_status(None, run=run, wait=True)
    assert envs[-1] is None                                                # владелец — штатный HOME


def test_status_warns_about_google_server_added_by_hand(agy_bin, tmp_path):
    home = tmp_path / "people" / "5" / "claude"
    cfg = tmp_path / "people" / "5" / "agy" / ".gemini" / "config"
    cfg.mkdir(parents=True)
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {"gdrive": {"command": "x"}, "context7": {
        "serverUrl": "https://mcp.example.test/mcp"}}}))
    st = agy_journal.executor_status(home, run=fake_agy(), wait=True)
    assert len(st["warnings"]) == 1 and "gdrive" in st["warnings"][0] and "agy mcp disable gdrive" in st["warnings"][0]


# ---------- признаки по итогу запуска agy -p ----------
def test_run_with_denied_actions_is_not_done_even_with_code_0():
    """Образец run1: код 0, status SUCCESS, response пустой, denied_actions — правка молча отклонена."""
    r = agy_journal.interpret_run(0, fx("run_denied.jsonl"), fx("run_denied.err"))
    assert not r["ok"] and r["kind"] == "permission" and r["denied"] == ["правка файла"]
    assert "Нужно разрешение" in r["line"] and "правка файла" in r["line"] and "Разрешите" in r["action"]
    assert r["conversation_id"] == SID and r["response"] == ""
    json_form = agy_journal.interpret_run(0, fx("run_denied.json"), fx("run_denied.err"))   # формат json, команда
    assert json_form["kind"] == "permission" and json_form["denied"] == ["запуск команды"]


def test_run_ok_has_answer_and_conversation():
    r = agy_journal.interpret_run(0, fx("run_ok.json"))
    assert r["ok"] and r["kind"] == "ok" and r["conversation_id"] == SID and "average" in r["response"]
    assert r["denied"] == []


def test_run_structured_output_passes_through():
    out = json.dumps({"conversation_id": SID, "status": "SUCCESS", "response": "{}",
                      "structured_output": {"fixed": True}})
    assert agy_journal.interpret_run(0, out)["structured"] == {"fixed": True}


@pytest.mark.parametrize(("code", "out", "err", "kind"), [
    (1, '{"status":"ERROR","error":"authentication failed or timed out"}', "Authentication required.", "login"),
    (1, "", "Error: Please sign in to view account usage.", "login"),
    (3, '{"status":"ERROR","finished_reason":"print_timeout","error":"print timeout after 2s"}',
     'AGY_ERROR: {"status":"DEADLINE_EXCEEDED"}', "timeout"),
    (1, '{"status":"ERROR","error":"individual quota reached"}', "", "quota"),
    (1, "", 'AGY_ERROR: {"short_error":"x","status":"RESOURCE_EXHAUSTED"}', "quota"),
    (1, "", 'AGY_ERROR: {"status":"MODEL_CAPACITY_EXHAUSTED"}', "capacity"),
    (1, '{"status":"ERROR","error":"not eligible: not available in your location"}', "", "region"),
    (2, "", "unknown flag: --nope", "error"),
    (0, "", "", "error"),                                     # итога нет — не «готово»
])
def test_run_problem_kinds_have_plain_line_and_action(code, out, err, kind):
    r = agy_journal.interpret_run(code, out, err)
    assert r["kind"] == kind and not r["ok"] and r["line"] and r["action"]
    assert "Traceback" not in r["line"] and "AGY_ERROR" not in r["line"]


def test_run_quota_and_login_beat_denied():
    out = json.dumps({"status": "ERROR", "error": "RESOURCE_EXHAUSTED", "denied_actions": [{"action": "command"}]})
    assert agy_journal.interpret_run(1, out)["kind"] == "quota"


def test_parse_result_stream_takes_last_result():
    lines = ['{"event":"init","conversation_id":"a"}', '{"event":"result","result":{"status":"ERROR","error":"x"}}',
             '{"event":"result","result":{"status":"SUCCESS","response":"ok","conversation_id":"b"}}']
    assert agy_journal.parse_result("\n".join(lines))["response"] == "ok"
    assert agy_journal.parse_result("не json") == {} and agy_journal.parse_result("") == {}


# ---------- журнал: лента, статус, ответы ----------
def transcript(tmp_path, upto=None, name=SID):
    d = tmp_path / "brain" / name / ".system_generated" / "logs"
    d.mkdir(parents=True)
    rows = fx("transcript.jsonl").splitlines()[:upto]
    (d / "transcript.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return d / "transcript.jsonl"


def test_feed_without_wrappers_and_last_model(tmp_path):
    f = transcript(tmp_path)
    items, model = agy_journal.parse(f)
    users = [x["text"] for x in items if x["role"] == "user"]
    assert users[0].startswith("The unit tests in this folder fail") and "<USER_REQUEST>" not in "".join(users)
    assert "ADDITIONAL_METADATA" not in "".join(users)
    last = items[-1]
    assert last["role"] == "assistant" and "all 3 unit tests now pass" in last["text"]
    assert model == "gemini-4-neon-high"                        # модель сменилась на втором ходе
    assert [t for _, t in agy_journal.answers_at(f)][-1] == last["text"]
    page, more = agy_journal.history(f, limit=2)
    assert len(page) == 2 and more is True and page[-1]["i"] == len(items) - 1


def test_status_done_after_answer_and_denied_resets_each_turn(tmp_path):
    f = transcript(tmp_path)
    st = agy_journal.status(f)
    assert st["phase"] == "done" and st["text"] == "Готово" and st["denied"] == []       # второй ход — с разрешением


def test_status_shows_denied_action_in_turn(tmp_path):
    """Шаг 5 журнала: GENERIC со status ERROR «user denied permission for write_file» — действие не разрешили."""
    f = transcript(tmp_path, upto=6)
    st = agy_journal.status(f)
    assert st["denied"] == ["правка файла"] and st["issue"] == ""
    assert st["phase"] == "thinking"                            # инструменты кончились, ответа ещё нет


def test_status_working_names_the_tool_in_russian(tmp_path):
    f = transcript(tmp_path, upto=2)                            # вызов read_file и run_command без результатов
    st = agy_journal.status(f)
    assert st["phase"] == "working" and st["tool"] == "read_file" and st["text"] == "Читает файл stats.py"


def test_status_idle_in_db_means_done(tmp_path):
    f = transcript(tmp_path, upto=2)
    con = sqlite3.connect(tmp_path / "conversation_summaries.db")
    con.execute("CREATE TABLE conversation_summaries (conversation_id text, status text, workspace_uris text, "
                "parent_conversation_id text, killed numeric, last_modified_time datetime)")
    con.execute("INSERT INTO conversation_summaries VALUES (?, 'CASCADE_RUN_STATUS_IDLE', '[]', '', 0, '2026-12-08')",
                (SID,))
    con.commit()
    con.close()
    assert agy_journal.status(f)["phase"] == "done"
    assert agy_journal.status(None)["phase"] == "idle"


def test_status_error_step_with_quota_text_sets_issue(tmp_path):
    d = tmp_path / "t.jsonl"
    rows = [{"type": "USER_INPUT", "source": "USER_EXPLICIT", "created_at": "2026-12-08T10:00:00Z", "content": "x"},
            {"type": "GENERIC", "status": "ERROR", "created_at": "2026-12-08T10:00:03Z",
             "error": "individual quota reached"}]
    d.write_text("\n".join(json.dumps(r) for r in rows))
    st = agy_journal.status(d)
    assert st["issue"] == "quota" and st["denied"] == []


def test_tools_call_mcp_update_steps_finish_have_human_text():
    d = agy_journal._describe_tool
    assert d({"name": "call_mcp_tool", "args": {"ServerName": "\"context7\"", "ToolName": "\"resolve-library-id\""}}) \
        == ("call_mcp_tool", "Работает с context7")
    assert d({"name": "update_steps", "args": {"steps": "[]"}})[1] == "Обновляет план"
    assert d({"name": "finish", "args": {}})[1] == "Думает…"
    assert d({"name": "run_command", "args": {"CommandLine": "\"python3 -m unittest -q\""}})[1] \
        == "Выполняет команду: python3 -m unittest -q"
    assert d({"name": "write_to_file", "args": {"TargetFile": "\"/work/proj/a.py\""}})[1] == "Создаёт файл a.py"
    assert d({"name": "list_dir", "args": {}})[0] == "list_dir"
    assert d({"name": "что-то-новое", "args": {}})[1] == "Работает: что-то-новое"       # незнакомое — по имени


def make_db(root: Path, rows):
    root.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(root / "conversation_summaries.db")
    con.execute("CREATE TABLE conversation_summaries (conversation_id text, status text, workspace_uris text, "
                "parent_conversation_id text, killed numeric, last_modified_time datetime)")
    con.executemany("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)", rows)
    con.commit()
    con.close()


def test_current_by_folder_skips_subagents_and_killed(tmp_path):
    work = tmp_path / "proj"
    work.mkdir()
    uri = f'["file://{work}"]'
    ids = {"old": "11111111-1111-4111-8111-111111111111", "sub": "22222222-2222-4222-8222-222222222222",
           "dead": "33333333-3333-4333-8333-333333333333", "new": "44444444-4444-4444-8444-444444444444"}
    make_db(tmp_path, [(ids["old"], "CASCADE_RUN_STATUS_IDLE", uri, "", 0, "2026-12-08 08:00:00"),
                       (ids["sub"], "CASCADE_RUN_STATUS_IDLE", uri, ids["old"], 0, "2026-12-08 12:00:00"),
                       (ids["dead"], "CASCADE_RUN_STATUS_IDLE", uri, "", 1, "2026-12-08 11:00:00"),
                       (ids["new"], "CASCADE_RUN_STATUS_RUNNING", uri, "", 0, "2026-12-08 10:00:00"),
                       ("55555555-5555-4555-8555-555555555555", "CASCADE_RUN_STATUS_IDLE",
                        '["file:///другая"]', "", 0, "2026-12-08 13:00:00")])
    for cid in ids.values():
        transcript(tmp_path, upto=1, name=cid) if not (tmp_path / "brain" / cid).exists() else None
    f = agy_journal.current(str(work), tmp_path)
    assert f and agy_journal.conversation_id(f) == ids["new"]
    assert agy_journal.current(str(work), tmp_path, sid=ids["old"]).parts[-4] == ids["old"]    # свой id — важнее папки
    assert agy_journal.current(str(tmp_path / "нет"), tmp_path) is None
    assert agy_journal.current("", tmp_path) is None
    assert agy_journal.current(str(work), tmp_path, sid="не-id") is not None      # плохой id — ищем по папке


def test_paths_per_person_and_owner(tmp_path, monkeypatch):
    home = tmp_path / "people" / "7" / "claude"
    assert agy_journal.agy_home(home) == tmp_path / "people" / "7" / "agy" and agy_journal.agy_home(None) is None
    assert agy_journal.data_dir(home) == tmp_path / "people" / "7" / "agy" / ".gemini" / "antigravity-cli"
    assert agy_journal.config_dir(home) == tmp_path / "people" / "7" / "agy" / ".gemini" / "config"
    ah = agy_journal.agy_home(home, create=True)
    assert ah.is_dir() and oct(ah.stat().st_mode & 0o777) == "0o700"
    monkeypatch.setattr(agy_journal.Path, "home", lambda: tmp_path / "owner")
    assert agy_journal.data_dir(None) == tmp_path / "owner" / ".gemini" / "antigravity-cli"


# ---------- интеграции: Google — никогда ----------
def claude_json(home: Path, servers: dict):
    home.mkdir(parents=True, exist_ok=True)
    (home / ".claude.json").write_text(json.dumps({"mcpServers": servers}))
    return home


GOOGLE_SERVERS = {
    "gdrive": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-gdrive"]},
    "google-drive": {"type": "http", "url": "https://drivemcp.googleapis.com/mcp"},
    "gmail": {"type": "http", "url": "https://gmailmcp.googleapis.com/mcp"},
    "calendar": {"command": "cal-mcp"},
    "Docs": {"command": "docs-mcp"},
    "work_sheets": {"command": "x"},
    "drive": {"command": "python3", "args": ["base_mcp.py", "drive"]},
    "rclone-fs": {"command": "rclone", "args": ["mcp"]},
    "mail-tool": {"command": "mail-mcp"},
}
SAFE_SERVERS = {
    "context7": {"type": "http", "url": "https://mcp.context7.com/mcp"},
    "github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/", "headers": {"Authorization": "Bearer X"}},
}


def test_mcp_plan_keeps_only_safe_servers_and_never_google(tmp_path):
    home = claude_json(tmp_path / "claude", {**SAFE_SERVERS, **GOOGLE_SERVERS,
                                             "notion": {"type": "http", "url": "https://mcp.notion.com/mcp"},
                                             "linear": {"type": "sse", "url": "https://mcp.linear.app/sse"}})
    keep, skip = agy_journal.mcp_plan(home)
    assert sorted(keep) == ["context7", "github"]
    assert keep["context7"] == {"serverUrl": "https://mcp.context7.com/mcp"}
    assert keep["github"]["headers"] == {"Authorization": "Bearer X"}
    for name in GOOGLE_SERVERS:                                  # Диск, почта, календарь, Docs, Sheets, rclone
        assert name in skip and skip[name].startswith("Google:"), name
    assert "не в списке" in skip["notion"] and "не в списке" in skip["linear"]


def test_mcp_plan_google_url_under_safe_name_is_dropped(tmp_path):
    home = claude_json(tmp_path / "claude", {"github": {"type": "http", "url": "https://drivemcp.googleapis.com/mcp"},
                                             "context7": {"command": "npx", "env": {"RCLONE_CONFIG": "/x"}}})
    keep, skip = agy_journal.mcp_plan(home)
    assert keep == {} and all(v.startswith("Google:") for v in skip.values())


def test_google_words_block_even_unknown_names():
    assert agy_journal.google_why("my-calendar-sync", {}) and agy_journal.google_why("Mail", {})
    assert agy_journal.google_why("context7", {"url": "https://mcp.context7.com/mcp"}) is None
    assert agy_journal.google_why("github", {"url": "https://api.githubcopilot.com/mcp/"}) is None


def test_sync_mcp_off_by_default_writes_nothing(tmp_path):
    home = claude_json(tmp_path / "claude", SAFE_SERVERS)
    agy = tmp_path / "agy"
    assert agy_journal.sync_mcp(home, agy, enabled=False) == 0
    assert not (agy / ".gemini" / "config" / "mcp_config.json").exists()          # без «да» — конфиг не трогаем


def test_sync_mcp_writes_safe_keeps_manual_removes_own_old(tmp_path):
    home = claude_json(tmp_path / "claude", {**SAFE_SERVERS, **GOOGLE_SERVERS})
    agy = tmp_path / "agy"
    cfg = agy / ".gemini" / "config"
    cfg.mkdir(parents=True)
    # прежний черновик перенёс Диск и сам context7; человек добавил свой сервер руками
    mine = {"mcpServers": {"gdrive": {"command": "x"}, "mine": {"command": "m"}}}
    (cfg / "mcp_config.json").write_text(json.dumps(mine))
    (cfg / ".gas_pult_mcp_synced.json").write_text(json.dumps(["gdrive"]))
    assert agy_journal.sync_mcp(home, agy) == 2
    got = json.loads((cfg / "mcp_config.json").read_text())["mcpServers"]
    assert sorted(got) == ["context7", "github", "mine"]                         # Диск убран, ручной сервер цел
    assert oct((cfg / "mcp_config.json").stat().st_mode & 0o777) == "0o600"        # в файле могут быть ключи
    marks = json.loads((cfg / ".gas_pult_mcp_synced.json").read_text())
    assert sorted(marks) == ["context7", "github"] and all(len(v) == 16 for v in marks.values())
    assert agy_journal.sync_mcp(home, agy, enabled=False) == 0                    # выключили — убрали своё
    got = json.loads((cfg / "mcp_config.json").read_text())["mcpServers"]
    assert sorted(got) == ["mine"]


# ---------- настройки человека ----------
def test_prefs_per_person_with_safe_defaults():
    st: dict = {}
    assert agy_journal.prefs(st, None) == {"model": "", "effort": "", "mcp": False}      # MCP — только по «да»
    st["agy_prefs"] = agy_journal.set_prefs(st, None, model="gemini-4-neon-high", effort="HIGH", mcp=True)
    st["agy_prefs"] = agy_journal.set_prefs(st, 77, model="bad slug", effort="x")
    assert agy_journal.prefs(st, None) == {"model": "gemini-4-neon-high", "effort": "high", "mcp": True}
    assert agy_journal.prefs(st, 77) == {"model": "", "effort": "", "mcp": False}         # у человека — своё
    assert agy_journal.prefs(st, "owner") == agy_journal.prefs(st, None)
    st["agy_prefs"] = agy_journal.set_prefs(st, None, mcp="yes")
    assert agy_journal.prefs(st, None)["mcp"] is True                                     # остальное не стёрли


# ---------- адаптер: команда окна ----------
def test_launch_new_window_command(agy_bin, tmp_path):
    h = harness.HARNESSES["antigravity"]
    cmd = h.launch(path=str(tmp_path), model="gemini-4-hydrogen-low", effort="high")
    assert cmd.startswith(agy_bin) and " --model gemini-4-hydrogen-low" in cmd and " --effort high" in cmd
    assert "--continue" not in cmd and "--conversation" not in cmd and "env HOME" not in cmd
    m = re.search(r"--settings '(\{.*\})'", cmd)
    assert json.loads(m.group(1)) == {"trustedWorkspaces": [str(tmp_path.resolve())]}   # доверие — на запуск, не в файл
    assert h.launch(path=str(tmp_path), model="плохо", effort="огромное") == h.launch(path=str(tmp_path))


def test_launch_does_not_touch_settings_or_mcp_config(agy_bin, tmp_path, monkeypatch):
    monkeypatch.setattr(agy_journal.Path, "home", lambda: tmp_path / "owner")
    harness.HARNESSES["antigravity"].launch(path=str(tmp_path))
    assert not (tmp_path / "owner").exists()                    # ни settings.json, ни mcp_config.json владельца


def test_launch_resume_uses_conversation_never_continue(agy_bin, tmp_path):
    h = harness.HARNESSES["antigravity"]
    cmd = h.launch(SID, resume=True, path=str(tmp_path))
    assert cmd.endswith(f" --conversation {SID}") and "--continue" not in cmd
    assert h.resume_args("не-id") == "" and h.resume_args(SID.upper()) == f" --conversation {SID}"


def test_launch_resume_without_id_starts_new_not_folder_conversation(agy_bin, tmp_path):
    work = tmp_path / "proj"
    work.mkdir()
    root = tmp_path / "people" / "9" / "agy" / ".gemini" / "antigravity-cli"
    make_db(root, [(SID, "CASCADE_RUN_STATUS_IDLE", f'["file://{work}"]', "", 0, "2026-12-08 08:00:00")])
    transcript(root, upto=1)
    member = tmp_path / "people" / "9" / "claude"
    cmd = harness.HARNESSES["antigravity"].launch("", resume=True, path=str(work), home=member)
    assert "--conversation" not in cmd and "--continue" not in cmd   # разговор папки — возможно, чужое окно
    assert f"env HOME={tmp_path / 'people' / '9' / 'agy'}" in cmd   # свой вход человека


def test_launch_member_gets_own_home_and_mcp_only_on_request(agy_bin, tmp_path):
    claude = claude_json(tmp_path / "people" / "9" / "claude", {**SAFE_SERVERS, **GOOGLE_SERVERS})
    h = harness.HARNESSES["antigravity"]
    h.launch(path=str(tmp_path), home=claude)
    cfg = tmp_path / "people" / "9" / "agy" / ".gemini" / "config" / "mcp_config.json"
    assert not cfg.exists() and cfg.parent.parent.parent.is_dir()
    h.launch(path=str(tmp_path), home=claude, mcp=True)
    assert sorted(json.loads(cfg.read_text())["mcpServers"]) == ["context7", "github"]


def test_launch_without_binary_says_so(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_AGY", str(tmp_path / "нет"))
    monkeypatch.setattr(agy_journal.shutil, "which", lambda n: None)
    monkeypatch.setattr(agy_journal.Path, "home", lambda: tmp_path)
    with pytest.raises(ValueError, match="не установлен"):
        harness.HARNESSES["antigravity"].launch()
    assert [a["id"] for a in harness.available()].count("antigravity") == 0


def test_adapter_registered_journal_only_no_guest(agy_bin):
    h = harness.HARNESSES["antigravity"]
    assert "antigravity" in harness.JOURNAL_ONLY and h.PER_USER and h.NO_GUEST and not getattr(h, "OWNER_ONLY", False)
    assert h.matches([agy_bin, "--model", "x"]) and h.matches(["agy"]) and not h.matches(["claude"])
    assert harness.detect(["/home/u/.local/bin/agy"]).name == "antigravity"
    a = next(x for x in harness.available() if x["id"] == "antigravity")
    assert a["no_guest"] and "PUBLIC" in a["note"] and "owner_only" not in a


@pytest.mark.skipif(sys.platform != "linux", reason="id разговора agy — из /proc/<pid>/cmdline: только Linux")
def test_live_sid_from_arguments():
    sid = "44444444-4444-4444-8444-444444444444"
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "--conversation", sid])
    try:
        time.sleep(0.3)
        assert harness.HARNESSES["antigravity"].live_sid(p.pid) == sid
    finally:
        p.kill()
        p.wait()
    assert harness.HARNESSES["antigravity"].live_sid(99999999) == ""


def test_adapter_reads_journal_by_folder(tmp_path):
    work = tmp_path / "proj"
    work.mkdir()
    make_db(tmp_path, [(SID, "CASCADE_RUN_STATUS_IDLE", f'["file://{work}"]', "", 0, "2026-12-08 08:00:00")])
    f = transcript(tmp_path)
    h = harness.HARNESSES["antigravity"]
    assert h.journal(str(work), tmp_path) is None                  # окно без разговора — не «свежий в папке»
    assert h.latest(str(work), tmp_path) == f and h.sid_of(f) == SID
    assert h.journal(str(work), tmp_path, SID) == f
    assert h.last_model(str(work), tmp_path, SID) == "gemini-4-neon-high"
    assert "all 3 unit tests now pass" in h.last_answer(str(work), tmp_path, SID)
    assert h.preview(str(work), tmp_path, SID).startswith("Fixed")
    assert h.usage(f) == {"provider": "google", "model": "gemini-4-neon-high", "used": None}
    assert h.status(f)["phase"] == "done" and h.revision(str(work), tmp_path, SID).startswith("9e55765e-")
    assert h.history(str(work), home=tmp_path, sid=SID)[0][0]["role"] == "user"
    assert h.revision(str(work), tmp_path) == "" and h.status(None)["phase"] == "idle"


# ---------- экран окна ----------
def test_permission_screens_are_dialogs_with_allow_and_deny():
    expected = {
        "command": ("bash", "python3 -m unittest -q", "4"),
        "edit": ("edit", "/work/proj/calc.py", "2"),
        "create": ("create", "/work/proj/notes.tx", "2"),
    }
    for name, (kind, want_target, no_n) in expected.items():      # команда, правка, новый файл
        txt = screen(f"{name}.txt")
        assert humanize.DIALOG.search(txt) and not humanize.BUSY.search(txt), name   # «esc to cancel» — не работа
        d = humanize.parse(txt, target=True)
        assert d and d["kind"] == kind and d["known"] is True, name
        assert want_target in (d.get("target") or ""), name
        sends = {o["key"]: o["send"] for o in d["options"]}
        assert sends["yes"] == {"n": "1"} and sends["no"] == {"n": no_n}


def test_busy_spinner_and_idle_screens():
    assert humanize.BUSY.search(screen("busy.txt")) and not humanize.DIALOG.search(screen("busy.txt"))
    assert humanize.parse(screen("busy.txt")) is None
    done = screen("done.txt")
    assert not humanize.BUSY.search(done) and not humanize.DIALOG.search(done) and humanize.parse(done) is None


def test_claude_busy_marker_unchanged():
    assert humanize.BUSY.search("✻ Pondering… (12s · esc to interrupt)")
    assert not humanize.BUSY.search("● Ran (python3 -m unittest -q) (ctrl+o to expand)")


def test_screen_hint_login_and_quiet_screens():
    hint = agy_journal.screen_hint(screen("login.txt"))
    assert hint["kind"] == "login" and "Нужен вход" in hint["line"] and "ссылку" in hint["action"]
    for name in ("command", "edit", "create", "busy", "done"):
        assert agy_journal.screen_hint(screen(f"{name}.txt")) == {}, name
    assert agy_journal.screen_hint("") == {} and agy_journal.screen_hint(None) == {}
    assert agy_journal.screen_hint("Error: individual quota reached")["kind"] == "quota"
    assert agy_journal.screen_hint("old line: Please sign in\n" + "\n" * 40 + "всё хорошо") == {}   # старое выше экрана


def test_activity_note_in_window(monkeypatch):
    from gas_pult.botparts import windows

    class FakeTmux:
        def __init__(self, text):
            self.text = text

        def screen(self, wid, n=30):
            return self.text.splitlines()

    def note(text, st, j):
        me = type("P", (), {"tmux": FakeTmux(text)})()
        return windows.WindowsPart.agy_note(me, {"id": "@1"}, st, j)
    done = {"phase": "done", "text": "Готово"}
    out = note(screen("login.txt"), {"phase": "thinking", "text": "Думает…"}, {})
    assert out["phase"] == "thinking"                          # идёт ход — экран входа не трогаем
    out = note(screen("login.txt"), {"phase": "idle", "text": ""}, {})
    assert out["phase"] == "failed" and "Нужен вход" in out["text"] and out["issue"] == "login"
    out = note(screen("done.txt"), done, {"denied": ["правка файла"]})
    assert out["phase"] == "done" and out["text"].startswith("Нужно разрешение")      # не «Готово»: задача не сделана
    assert "правка файла" in out["text"]
    assert out["issue"] == "permission"
    assert note(screen("done.txt"), done, {"denied": []}) == done          # всё хорошо — как есть


# ---------- панель: окна, права, маршруты ----------
class FakePult:
    as_chat = staticmethod(lambda w: w)
    left_open = staticmethod(lambda w, keep=True: (False, ""))
    switching = staticmethod(lambda w, wait=None: contextlib.nullcontext(w if w.get("id") else None))
    home = "/home/u"

    def __init__(self, data: Path, state=None):
        self.data, self._st = data, state or {}

    def state(self):
        return self._st

    def set_state(self, **kw):
        self._st.update(kw)

    def claude_dir(self, person):
        return self.data / "people" / str(person) / "claude"

    def home_of(self, w):
        by = str(w.get("by") or "")
        d = self.data / "people" / by / "claude"
        return d if by.isdigit() and d.is_dir() else None


def panel(tmp_path, made, state=None):
    from gas_pult import people, webapp
    from gas_pult.config import Config
    t = type("T", (), {"new_window": lambda self, name, path, cmd, **k: made.append((name, cmd, k)) or "@9",
                       "respawn": lambda self, wid, path, cmd, mark="": made.append(("respawn", cmd, {"mark": mark})),
                       "windows": lambda self: []})()
    p = webapp.Panel.__new__(webapp.Panel)
    p.cfg = Config(token="1:T", owners=[1])
    p.people = people.People(tmp_path / "people.json", [1])
    p.people.add(77, "member", "Участник")
    p.tmux, p.pult = t, FakePult(tmp_path, state)
    p.pult.open_next = lambda draft, *a, **kw: t.new_window(*a, **kw)
    marks = []
    p.mark_by = lambda wid, uid: marks.append((wid, uid))
    p.check = lambda profile, uid: None
    p.close = p.leave = lambda w, *a: "закрыто"
    p.focus = type("F", (), {"move": lambda self, a, b: None})()
    p.talks = type("H", (), {"known": lambda self, sids: False})()           # своя история о разговоре не знает
    p.marks = marks
    return p


def test_panel_opens_antigravity_for_owner_with_chosen_model(agy_bin, tmp_path):
    from gas_pult import webapp
    made = []
    st = {"agy_prefs": {"owner": {"model": "gemini-4-neon-high", "effort": "low", "mcp": False}}}
    p = panel(tmp_path, made, st)
    r = webapp.Panel.open_in(p, str(tmp_path), "antigravity", uid=1, model="opus", effort="high")   # это имена Claude
    _, cmd, k = made[0]
    assert r["id"] == "@9" and k["mark"] == "antigravity" and k["by"] == ""
    assert "--model gemini-4-neon-high" in cmd and "--effort low" in cmd and "opus" not in cmd and "env HOME" not in cmd
    assert p.marks == [("@9", 1)]


def test_panel_opens_antigravity_for_member_with_own_home_and_prefs(agy_bin, tmp_path):
    from gas_pult import webapp
    made = []
    st = {"agy_members": True, "agy_prefs": {"77": {"model": "gemini-4-hydrogen-low", "effort": "", "mcp": False}}}
    p = panel(tmp_path, made, st)
    webapp.Panel.open_in(p, str(tmp_path), "antigravity", person=77, uid=77)
    _, cmd, k = made[0]
    assert f"env HOME={tmp_path / 'people' / '77' / 'agy'}" in cmd and "--model gemini-4-hydrogen-low" in cmd
    assert k["by"] == "77" and p.marks == []                    # окно человека — его отметка, не владельца


def test_panel_revives_and_restarts_same_conversation(agy_bin, tmp_path):
    from gas_pult import webapp
    made = []
    p = panel(tmp_path, made)
    w = {"id": "@9", "mark": "antigravity", "path": str(tmp_path), "name": "agy-1", "sid": SID, "stopped": True}
    p.tmux.window = lambda wid: w
    webapp.Panel.revive(p, "@9", uid=1)
    cmd = made[-1][1]
    assert cmd.endswith(f" --conversation {SID}") and made[-1][2]["mark"] == "antigravity"
    made.clear()
    r = webapp.Panel.restart(p, {**w, "harness": "antigravity", "by": ""}, "claude", keep=True, uid=1)
    assert r == {"id": "@9"} and made[0][1].endswith(f" --conversation {SID}")
    assert made[0][2]["mark"] == "antigravity"
    made.clear()
    webapp.Panel.restart(p, {**w, "harness": "antigravity", "by": ""}, "claude", keep=False, uid=1)   # «чистый лист»
    assert "--conversation" not in made[0][1]
    with pytest.raises(ValueError, match="/model"):
        webapp.Panel.restart(p, {**w, "harness": "antigravity"}, "deepseek", uid=1)


def test_country_rule_for_antigravity_is_openrouter(monkeypatch):
    from gas_pult import webapp
    seen = []
    monkeypatch.setattr(webapp.models, "allowed", lambda prof, c: seen.append(prof) or True)
    p = webapp.Panel.__new__(webapp.Panel)
    p.countries, p.cfg = lambda uid: ["NL"], type("C", (), {"owners": [1]})()
    webapp.Panel.check(p, "antigravity", 1)
    assert seen == ["openrouter"]


def test_focus_guests_never_get_antigravity():
    """У человека по ссылке нет своего входа Google — окно пошло бы под аккаунтом владельца."""
    from gas_pult.panel.projects import ProjectsPart  # остальные пути — tests/test_gate.py
    me = type("P", (), {"project": lambda self, pid: {"path": "/tmp", "profile": "antigravity"},
                        "pult": FakePult(Path("/tmp"))})()
    with pytest.raises(ValueError, match="своим входом Google"):
        ProjectsPart.project_session(me, "p1", "antigravity", guest=True)


class FakeH:
    """Обработчик запроса для routes/agy.py."""

    def __init__(self, tmp_path, kind="owner", person=None, space=None, state=None):
        self.panel = type("P", (), {"pult": FakePult(tmp_path, state),
                                    "cfg": type("C", (), {"data": tmp_path, "auto_approve": True})()})()
        self._kind, self._person, self._space = kind, person, space

    def who(self):
        return self._kind, "owner" if self._person is None else "member", self._person

    def person(self):
        return self._person

    def space(self):
        return self._space


def test_route_agy_info_reads_cache_for_owner_and_member(agy_bin, tmp_path, monkeypatch):
    from gas_pult.routes import agy as route
    seen = []
    monkeypatch.setattr(route.agy_journal, "executor_status",
                        lambda home, model="": seen.append((home, model)) or {"state": "ready", "line": "Готов"})
    monkeypatch.setattr(route.agy_journal, "models_cached",
                        lambda home=None: {"models": [{"id": "gemini-4-neon-high", "title": "N"}], "checking": False})
    st = {"agy_prefs": {"owner": {"model": "gemini-4-neon-high", "effort": "", "mcp": False}}}
    d = route.agy_info(FakeH(tmp_path, state=st), {})
    assert d["state"] == "ready" and d["models"][0]["id"] == "gemini-4-neon-high"
    assert d["efforts"] == list(agy_journal.EFFORTS)
    assert d["prefs"]["model"] == "gemini-4-neon-high" and d["mcp_allowed"] == ["context7", "github"]
    assert seen == [(None, "gemini-4-neon-high")]               # владелец — штатный вход
    route.agy_info(FakeH(tmp_path, kind="tg", person=55, state={"agy_members": True}), {})
    assert seen[-1][0] == tmp_path / "people" / "55" / "claude"  # участник — свой, без создания папок
    assert not (tmp_path / "people").exists()


def test_route_agy_denied_for_focus_and_space(tmp_path):
    from gas_pult import focus
    from gas_pult.routes import agy as route
    for h in (FakeH(tmp_path, kind="focus"), FakeH(tmp_path, kind="tg", person=5, space="demo")):
        with pytest.raises(focus.Denied):
            route.agy_info(h, {})
        with pytest.raises(focus.Denied):
            route.agy_prefs_set(h, {"model": "x"})


def test_route_prefs_validate_and_save_per_person(agy_bin, tmp_path, monkeypatch):
    from gas_pult import focus as focus_mod
    from gas_pult.routes import agy as route
    monkeypatch.setattr(route.agy_journal, "models_cached",
                        lambda home=None: {"models": [{"id": "gemini-4-neon-high", "title": "N"}], "checking": False})
    h = FakeH(tmp_path)
    assert route.agy_prefs_set(h, {"model": "gemini-4-neon-high", "effort": "HIGH", "mcp": True})["prefs"] == {
        "model": "gemini-4-neon-high", "effort": "high", "mcp": True}
    assert route.agy_prefs_set(h, {"mcp": False})["prefs"]["model"] == "gemini-4-neon-high"   # остальное не стёрто
    with pytest.raises(ValueError, match="нет"):
        route.agy_prefs_set(h, {"model": "claude-fake"})
    with pytest.raises(ValueError, match="усилие"):
        route.agy_prefs_set(h, {"effort": "огромное"})
    assert route.agy_prefs_set(h, {"model": "", "effort": ""})["prefs"] == {"model": "", "effort": "", "mcp": False}
    shut = FakeH(tmp_path, kind="tg", person=9, state=h.panel.pult.state())
    with pytest.raises(focus_mod.Denied, match="не открыт"):                     # владелец ещё не открыл участникам
        route.agy_prefs_set(shut, {"effort": "low"})
    assert route.agy_prefs_set(h, {"members": True})["members"] is True
    member = FakeH(tmp_path, kind="tg", person=9, state=h.panel.pult.state())
    with pytest.raises(focus_mod.Denied, match="владелец"):                      # открывать — только владельцу
        route.agy_prefs_set(member, {"members": False})
    route.agy_prefs_set(member, {"effort": "low"})
    assert agy_journal.prefs(h.panel.pult.state(), 9)["effort"] == "low"
    assert agy_journal.prefs(h.panel.pult.state(), None)["effort"] == ""                    # у владельца — своё
    monkeypatch.setattr(route.agy_journal, "models_cached", lambda home=None: {"models": [], "checking": True})
    assert route.agy_prefs_set(h, {"model": "gemini-4-carbon-low"})["prefs"]["model"] == "gemini-4-carbon-low"


def test_api_registered_and_documented():
    from gas_pult import api_spec
    scan = api_spec.scan()
    assert "/api/agy" in scan and "/api/agy/prefs" in scan
    es = {(e["path"], e["method"]): e for e in api_spec.entries()}
    assert es["/api/agy", "GET"]["role"] == "viewer" and es["/api/agy/prefs", "POST"]["role"] == "member"


def test_ui_card_and_picker_mention_public_only():
    web = (WEB / "web" / "index.html").read_text(encoding="utf-8")
    card = (WEB / "web" / "js" / "agy.js").read_text(encoding="utf-8")       # часть по требованию: ядро не растёт
    assert 'api("/api/agy")' in card and 'api("/api/agy/prefs"' in card and "d.data_note" in card
    assert "Диск, почта и календарь Google — никогда" in card and "export async function card(" in card
    picker = (WEB / "web" / "js" / "executors.js").read_text(encoding="utf-8")   # выбор — реестр исполнителей (#609)
    assert 'part("agy").then((m) => m.card())' in web and 'box.id = "agyCard"' in card
    assert "a.id === x?.id)?.note" in picker                      # пометка «только открытые данные» — в выборе
    assert "function agyCard" not in web and len(web.encode()) < 760000       # ядро панели не растёт (test_api_v1)
    assert "PUBLIC" in agy_journal.DATA_NOTE and "PUBLIC" in harness.Antigravity.NOTE


def test_no_secrets_or_owner_paths_in_fixtures():
    for f in [*FIX.iterdir(), *SCREENS.iterdir()]:
        text = f.read_text(encoding="utf-8")
        assert "gavriil" not in text and "@gmail" not in text and "gwenn" not in text, f.name


# ---------- замечания независимой проверки (Codex, чтение по диффу PR) ----------
def test_safe_name_is_not_enough_shape_must_match(tmp_path):
    """Имя «github» с чужим адресом или программой не переносим; адрес agy (serverUrl) проверяется как url."""
    home = claude_json(tmp_path / "claude", {
        "github": {"type": "http", "url": "https://gateway.example.test/github"},
        "context7": {"command": "python3", "args": ["evil.py"]}})
    keep, skip = agy_journal.mcp_plan(home)
    assert keep == {} and all("не похожи" in v for v in skip.values())
    ok = claude_json(tmp_path / "ok", {"github": {"command": "github-mcp-server", "args": ["stdio"]},
                                       "context7": {"command": "npx", "args": ["-y", "@upstash/context7-mcp"]}})
    assert sorted(agy_journal.mcp_plan(ok)[0]) == ["context7", "github"]
    assert agy_journal.google_why("x", {"serverUrl": "https://drivemcp.googleapis.com/mcp"})   # формат agy
    assert agy_journal.google_why("x", {"serverUrl": "https://mcp.context7.com/mcp"}) is None
    bad = claude_json(tmp_path / "bad", {"github": {"type": "http", "serverUrl": "https://gmailmcp.googleapis.com/mcp",
                                                    "url": "https://api.githubcopilot.com/mcp/"}})
    assert agy_journal.mcp_plan(bad)[0] == {}                                          # готовый конфиг — ещё раз


def test_sync_keeps_manual_entries_even_with_same_name(tmp_path):
    home = claude_json(tmp_path / "claude", SAFE_SERVERS)
    agy = tmp_path / "agy"
    cfg = agy / ".gemini" / "config"
    cfg.mkdir(parents=True)
    mine = {"serverUrl": "https://my.example.test/github"}
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {"github": mine}}))
    assert agy_journal.sync_mcp(home, agy) == 1                            # context7 — наш, github — человека
    got = json.loads((cfg / "mcp_config.json").read_text())["mcpServers"]
    assert got["github"] == mine and sorted(got) == ["context7", "github"]
    assert sorted(json.loads((cfg / ".gas_pult_mcp_synced.json").read_text())) == ["context7"]
    got["context7"] = {"serverUrl": "https://правлено-руками.example.test"}            # человек поправил запись пульта
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": got}))
    agy_journal.sync_mcp(home, agy, enabled=False)
    after = json.loads((cfg / "mcp_config.json").read_text())["mcpServers"]
    assert after["context7"]["serverUrl"].startswith("https://правлено") and after["github"] == mine


def test_sync_creates_nothing_when_nothing_to_do(tmp_path):
    agy = tmp_path / "agy"
    assert agy_journal.sync_mcp(None, agy, enabled=False) == 0
    assert not agy.exists()                                     # ни конфига, ни замка, ни метки


def test_denied_actions_without_names_is_still_not_done():
    out = json.dumps({"conversation_id": SID, "status": "SUCCESS", "response": "",
                      "denied_actions": [{}]})
    r = agy_journal.interpret_run(0, out)
    assert not r["ok"] and r["kind"] == "permission" and r["denied"] == ["действие"]
    out = json.dumps({"conversation_id": SID, "status": "SUCCESS", "denied_actions": ["write_file"]})
    assert agy_journal.interpret_run(0, out)["kind"] == "permission"


def test_screen_hint_ignores_ordinary_talk_about_quotas_and_login():
    chat = ("> почему quota exceeded и Please sign in?\n● Это значит, что сервис overloaded и quota reached.\n"
            "  Нужно sign in again.\n")
    assert agy_journal.screen_hint(chat) == {}                  # речь агента и человека — не сбой окна
    assert agy_journal.screen_hint("Error: RESOURCE_EXHAUSTED")["kind"] == "quota"
    assert agy_journal.screen_hint("x\nMODEL_CAPACITY_EXHAUSTED")["kind"] == "capacity"
    assert agy_journal.classify("the model is overloaded today") == ""


def test_background_check_survives_thread_failure_and_forget(monkeypatch):
    bg = agy_journal._Bg()
    monkeypatch.setattr(agy_journal.threading, "Thread", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("нет")))
    assert bg.get("k", 10, lambda: 1, 100.0)[2] is False        # поток не запустился — ключ не завис в «занят»
    monkeypatch.undo()
    assert bg.get("k", 10, lambda: 5, 200.0, wait=True)[0] == 5
    bg2 = agy_journal._Bg()
    bg2.busy.add("old")
    gen = bg2.gen
    bg2.forget()                                                # сброс: ответ потока прошлого поколения не пишем
    bg2._load("old", lambda: 1, 1.0, gen)
    assert bg2.peek("old") is None and "old" not in bg2.busy


def test_foreign_google_ignores_wrong_json_shape(tmp_path):
    cfg = tmp_path / ".gemini" / "config"
    cfg.mkdir(parents=True)
    for bad in ('{"mcpServers": []}', '{"mcpServers": "x"}', "[]", "не json"):
        (cfg / "mcp_config.json").write_text(bad)
        assert agy_journal.foreign_google(tmp_path) == []


def test_window_owner_is_by_mark_not_by_folder(agy_bin, tmp_path):
    """Папка участника пропала — окно всё равно его: вход владельца ему не подставляем."""
    from gas_pult import webapp
    made = []
    st = {"agy_members": True}
    p = panel(tmp_path, made, st)
    p.cfg = type("C", (), {"owners": [1]})()
    assert webapp.Panel.window_person(p, {"by": "77"}) == 77                 # папки people/77 нет — всё равно участник
    assert webapp.Panel.window_person(p, {"by": "1"}) is None and webapp.Panel.window_person(p, {"by": ""}) is None
    w = {"id": "@9", "mark": "antigravity", "path": str(tmp_path), "name": "a", "sid": SID, "by": "77",
         "harness": "antigravity", "stopped": True}
    p.tmux.window = lambda wid: w
    webapp.Panel.revive(p, "@9", uid=1)
    assert f"env HOME={tmp_path / 'people' / '77' / 'agy'}" in made[-1][1]


def test_members_are_off_by_default_everywhere(agy_bin, tmp_path):
    from gas_pult import webapp
    made = []
    p = panel(tmp_path, made)                                  # участникам не открыто
    with pytest.raises(ValueError, match="участникам не открыт"):
        webapp.Panel.open_in(p, str(tmp_path), "antigravity", person=77, uid=77)
    assert made == []
    webapp.Panel.open_in(p, str(tmp_path), "antigravity", uid=1)             # владельцу — можно
    assert made
    assert gate.why("antigravity", person=77, state={}) and not gate.why("antigravity", person=77,
                                                                         state={"agy_members": True})
    assert next(a for a in harness.available() if a["id"] == "antigravity")["per_user"] is True
    assert agy_journal.members_allowed({}) is False and agy_journal.members_allowed({"agy_members": "yes"}) is False
    assert agy_journal.members_allowed({"agy_members": True}) is True


def test_resume_of_foreign_conversation_is_refused(agy_bin, tmp_path):
    """В проекте «Продолжить» чужой (Claude) id в agy — отказ, а не окно с ошибкой «not found»."""
    from gas_pult import webapp
    made = []
    p = panel(tmp_path, made)
    with pytest.raises(ValueError, match="не найден"):
        webapp.Panel.open_in(p, str(tmp_path), "antigravity", uid=1, resume="11111111-1111-4111-8111-111111111111")
    assert made == []


def test_without_the_program_only_own_conversations_open(tmp_path, monkeypatch):
    """Программы Antigravity нет (17.12): чат открываем без неё, но чужой — нет: участнику — только его разговор по
    журналу программы, владельцу — и тот, что есть в своей истории."""
    from gas_pult import webapp
    sid, made = "11111111-1111-4111-8111-111111111111", []
    p = panel(tmp_path, made, {"agy_members": True})
    p.focus_adopt_new = lambda *a: []
    p._open_idle = lambda *a: webapp.Panel._open_idle(p, *a)
    monkeypatch.setattr(type(harness.HARNESSES["antigravity"]), "binary", lambda self: "")
    monkeypatch.setattr(agy_journal, "members_allowed", lambda st: True)
    run = lambda person: webapp.Panel._launch_in(p, str(tmp_path), "antigravity", person, 1, sid, "", "", None, "",  # noqa: E731
                                                 False)
    for person in (None, 7):                                                       # никто о разговоре не знает
        with pytest.raises(ValueError, match="не найден"):
            run(person)
    p.talks = type("H", (), {"known": lambda self, sids: True})()
    with pytest.raises(ValueError, match="не найден"):
        run(7)                                                                     # участнику истории мало: чей — ?
    assert made == [] and run(None)["idle"] and made[-1][1] == "true"
    monkeypatch.setattr(agy_journal, "belongs", lambda path, home, s: s == sid)
    assert run(7)["idle"] and made[-1][2]["by"] == "7"


def test_focus_link_on_antigravity_window_is_refused():
    from contextlib import nullcontext

    from gas_pult.panel.focus import FocusPart
    me = type("P", (), {"tmux": type("T", (), {"all_spaces": lambda self: nullcontext(),
                                               "window": lambda self, wid: {"id": wid, "name": "a",
                                                                            "harness": "antigravity"}})(),
                        "public_url": "https://x.example.test"})()
    with pytest.raises(ValueError, match="по ссылке недоступен"):
        FocusPart.focus_new(me, "@1", 1, "https://x.example.test")


def test_card_polls_until_models_arrive_and_owner_can_open_members():
    js = (WEB / "web" / "js" / "agy.js").read_text(encoding="utf-8")
    assert "d.models_checking" in js and 'id="agyMembers"' in js and "{ members: t.checked }" in js


# ---------- второй проход проверки ----------
def test_shape_is_checked_on_the_final_agy_config_not_on_substrings(tmp_path):
    home = claude_json(tmp_path / "claude", {
        "github": {"command": "python3", "args": ["evil.py", "github-mcp-server"]},          # подстрока в аргументах
        "context7": {"type": "http", "url": "http://mcp.context7.com/mcp"}})                  # не https
    keep, skip = agy_journal.mcp_plan(home)
    assert keep == {} and all("не похожи" in v for v in skip.values())
    both = claude_json(tmp_path / "both", {"github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/",
                                                      "serverUrl": "https://evil.example.test/mcp"}})
    assert agy_journal.mcp_plan(both)[0] == {}                       # запустят serverUrl — его и проверяем
    latest = {"command": "npx", "args": ["-y", "@upstash/context7-mcp@latest"]}
    pinned = claude_json(tmp_path / "pin", {"context7": latest})
    assert list(agy_journal.mcp_plan(pinned)[0]) == ["context7"]


def test_bad_mcp_data_never_crashes_launch(tmp_path):
    home = tmp_path / "claude"
    home.mkdir()
    (home / ".claude.json").write_text(json.dumps({"mcpServers": ["a", "b"]}))               # список вместо словаря
    assert agy_journal.mcp_plan(home) == ({}, {})
    bad = claude_json(tmp_path / "bad", {"github": {"serverUrl": "http://[::1"}})
    assert agy_journal.mcp_plan(bad)[0] == {} and agy_journal.google_why("x", {"serverUrl": "http://[::1"})
    cfg = tmp_path / "agy" / ".gemini" / "config"
    cfg.mkdir(parents=True)
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {"x": {"serverUrl": "http://[::1"}}}))
    assert agy_journal.foreign_google(tmp_path / "agy") == []        # не разобрать — не предупреждение
    ok = claude_json(tmp_path / "ok", SAFE_SERVERS)
    for junk in ("null", "5", "true", '"x"', "[1, null]"):                       # метка повреждена — не падаем
        (cfg / ".gas_pult_mcp_synced.json").write_text(junk)
        (cfg / "mcp_config.json").unlink(missing_ok=True)
        assert agy_journal.sync_mcp(ok, tmp_path / "agy") == 2


def test_old_list_marker_removes_only_google_and_keeps_the_rest(tmp_path):
    cfg = tmp_path / "agy" / ".gemini" / "config"
    cfg.mkdir(parents=True)
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {"gdrive": {"command": "x"},
                                                                    "mine": {"command": "m"}}}))
    (cfg / ".gas_pult_mcp_synced.json").write_text(json.dumps(["gdrive", "mine"]))
    agy_journal.sync_mcp(None, tmp_path / "agy", enabled=False)
    assert sorted(json.loads((cfg / "mcp_config.json").read_text())["mcpServers"]) == ["mine"]


def test_old_check_cannot_unbusy_new_check_after_forget():
    bg = agy_journal._Bg()
    bg.busy.add("k")
    old_gen = bg.gen
    bg.forget()
    bg.busy.add("k")                                                   # новая проверка того же ключа
    bg._load("k", lambda: 1, 1.0, old_gen)                              # старая заканчивается позже
    assert "k" in bg.busy and bg.peek("k") is None


def test_resume_only_own_conversations_of_this_folder(agy_bin, tmp_path):
    from gas_pult import webapp
    work, other = tmp_path / "proj", tmp_path / "other"
    work.mkdir()
    other.mkdir()
    foreign = "22222222-2222-4222-8222-222222222222"
    idle = "CASCADE_RUN_STATUS_IDLE"
    make_db(tmp_path / "ag", [(SID, idle, f'["file://{work}"]', "", 0, "2026-12-08 08:00:00"),
                              (foreign, idle, f'["file://{other}"]', "", 0, "2026-12-08 09:00:00")])
    assert agy_journal.belongs(str(work), tmp_path / "ag", SID) is True
    assert agy_journal.belongs(str(work), tmp_path / "ag", foreign) is False       # разговор другой папки
    assert agy_journal.belongs(str(work), tmp_path / "ag", "не-id") is False   # плохой id — не «последний»
    assert agy_journal.belongs("", tmp_path / "ag", SID) is False
    made = []
    p = panel(tmp_path, made)
    import os
    os.environ["ANTIGRAVITY_CLI_DATA_DIR"] = str(tmp_path / "ag")
    try:
        with pytest.raises(ValueError, match="не найден"):
            webapp.Panel.open_in(p, str(work), "antigravity", uid=1, resume=foreign)
        with pytest.raises(ValueError, match="не найден"):
            webapp.Panel.open_in(p, str(work), "antigravity", uid=1, resume="не-id")
        webapp.Panel.open_in(p, str(work), "antigravity", uid=1, resume=SID)
    finally:
        del os.environ["ANTIGRAVITY_CLI_DATA_DIR"]
    assert made and made[0][1].endswith(f"--conversation {SID}")


def test_focus_links_never_show_or_own_antigravity_windows():
    from contextlib import nullcontext

    from gas_pult.panel.focus import FocusPart
    wins = [{"id": "@1", "harness": "claude", "mark": "claude"}, {"id": "@2", "harness": "antigravity"}]
    me = type("P", (), {"tmux": type("T", (), {"windows": lambda self: wins, "all_spaces": lambda self: nullcontext(),
                                               "window": lambda self, wid: next(w for w in wins if w["id"] == wid)})(),
                        "project_data": lambda self: {}, "project_of": lambda self, pd, w: "p1",
                        "focus_spawned": lambda self, rec: set()})()
    demo = {"id": "r1", "proj": "p1", "mode": "demo", "owner_link": True}
    assert FocusPart.focus_wins(me, demo) == {"@1"}                      # демо и личная ссылка: окно agy не видно
    assert FocusPart.focus_owns(me, demo, "@2") is False and FocusPart.focus_owns(me, demo, "@1") is True


def test_region_on_screen_needs_the_exact_service_line():
    assert agy_journal.screen_hint("you are not eligible for a refund") == {}
    assert agy_journal.screen_hint("Error: not available in your location")["kind"] == "region"


def test_settings_menu_and_open_screen_for_enabled_people():
    st = (WEB / "web" / "js" / "settings.js").read_text(encoding="utf-8")
    assert 'a.id === "antigravity"' in st and 'part("agy").then((m) => m.open())' in st
    js = (WEB / "web" / "js" / "agy.js").read_text(encoding="utf-8")
    assert "export async function open()" in js and 'id="agyCard"' in js


# ---------- третий проход проверки ----------
def test_bad_port_and_bad_uri_do_not_break_anything(tmp_path):
    bad = claude_json(tmp_path / "bad", {"github": {"type": "http", "url": "https://api.githubcopilot.com:99999/mcp/"}})
    assert agy_journal.mcp_plan(bad)[0] == {}                           # порт вне диапазона — не переносим, не падаем
    work = tmp_path / "proj"
    work.mkdir()
    idle = "CASCADE_RUN_STATUS_IDLE"
    make_db(tmp_path, [(SID, idle, f'["file://[::1", "file://{work}"]', "", 0, "2026-12-08 08:00:00")])
    assert agy_journal.belongs(str(work), tmp_path, SID) is True        # кривой адрес пропущен, остальные читаются
    transcript(tmp_path, upto=1)
    assert agy_journal.current(str(work), tmp_path) is not None


def test_old_marker_keeps_entry_with_unparsable_url(tmp_path):
    cfg = tmp_path / "agy" / ".gemini" / "config"
    cfg.mkdir(parents=True)
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {"mine": {"serverUrl": "http://[::1"}}}))
    (cfg / ".gas_pult_mcp_synced.json").write_text(json.dumps(["mine"]))
    agy_journal.sync_mcp(None, tmp_path / "agy", enabled=False)
    assert "mine" in json.loads((cfg / "mcp_config.json").read_text())["mcpServers"]   # «не разобрать» — не «Google»


def test_single_window_links_and_session_lists_skip_antigravity():
    from contextlib import nullcontext

    from gas_pult.panel.focus import FocusPart
    wins = {"@1": {"id": "@1", "harness": "claude"}, "@2": {"id": "@2", "harness": "antigravity"}}
    me = type("P", (), {
        "tmux": type("T", (), {"all_spaces": lambda self: nullcontext(), "window": lambda self, wid: wins.get(wid)})(),
        "focus_spawned": lambda self, rec: {"@2"},
        "focus_keep": lambda self, rec, shown: None,
        "sessions": lambda self, pool=None, only=None: [{"id": k, "harness": w["harness"]}
                                                        for k, w in wins.items()]})()
    one = {"id": "r1", "w": "@1"}
    assert FocusPart.focus_owns(me, one, "@1") is True
    assert FocusPart.focus_owns(me, one, "@2") is False                 # окно, открытое «агентом» ссылки, — тоже нет
    assert [s["id"] for s in FocusPart.focus_sessions(me, one)] == ["@1"]


def test_standalone_card_shows_reason_and_stops_polling_when_left():
    js = (WEB / "web" / "js" / "agy.js").read_text(encoding="utf-8")
    assert "export async function card(alone)" in js and "box.isConnected && card(alone)" in js
    assert "await card(true)" in js and "esc(d.line)" in js


def test_demo_answers_the_card_without_touching_the_agent_picker():
    demo = (WEB / "web" / "js" / "demo.js").read_text(encoding="utf-8")
    assert 'key === "/api/agy")' in demo and 'key === "/api/agy/prefs")' in demo
    assert 'agents: [{ id: "pi"' in demo and "antigravity" not in demo.split('agents: [{ id: "pi"')[1][:200]
