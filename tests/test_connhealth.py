"""T072 п.8 (04.12): «Подключения» — не терять соединение. Проверка работой (а не списком), запасной путь,
повтор 1-2-4-8 с, обновление токена заранее, предупреждение за сутки, «Переподключить»."""
import json
import os
from datetime import UTC, datetime

import pytest

from gas_pult import connhealth, connwatch, tasks

NOW = 1_800_000_000.0


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    clock, sleeps = Clock(), []
    h = connhealth.Health(tmp_path, clock=clock, sleep=sleeps.append, rng=lambda: 0.0)
    return h, clock, sleeps, tmp_path


def events(data, name=None):
    p = data / "chat-events.jsonl"
    rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [r for r in rows if not name or r.get("ev") == name]


def open_tasks(data):
    return [t for t in tasks.Tasks(data / "tasks.json").list() if t.get("status") != "done"]


def ok(_c):
    return None


def auth_fail(_c):
    raise connhealth.AuthFailed("401 Unauthorized")


def test_list_ok_but_probe_401_is_needs_reauth(env):
    """Сегодняшний gdrive: `claude mcp list` — Connected, а 23/23 вызовов падали → работой — needs_reauth, а не ok."""
    h, _clock, sleeps, data = env
    h.register("gdrive", "claude", auth_kind="oauth", account="g@example.com", scopes=["drive.readonly"])
    c = h.check("claude:gdrive", auth_fail, listed_ok=True)
    assert c["status"] == "needs_reauth" and c["fail_count"] == 1 and "401" in c["last_error"]
    assert c["last_check"] == NOW and c["last_ok"] is None
    assert [e["state"] for e in events(data, "connector_down")] == ["needs_reauth"]
    assert [t["title"] for t in open_tasks(data)] == ["Войти заново: gdrive (Claude Code)"]
    assert sleeps == []                                              # 401 — не повторяем в цикле


def test_watcher_already_waits_no_second_task(env):
    """Сторож (``connwatch``) уже завёл задачу на вход в две оболочки: отказ вызова второй не заводит, а удачный вызов
    не закрывает её, пока сторож ждёт."""
    h, _clock, _, data = env
    both = [{"harness": x, "name": "gdrive", "state": "needs_auth", "detail": ""} for x in ("claude", "pi")]
    connwatch.Watch(data).run(both)
    h.register("gdrive", "claude", auth_kind="oauth")
    h.check("claude:gdrive", auth_fail, listed_ok=True)
    assert [t["title"] for t in open_tasks(data)] == ["Войти заново: gdrive (Claude Code, Pi)"]
    h.check("claude:gdrive", ok, listed_ok=True)
    assert len(open_tasks(data)) == 1
    connwatch.Watch(data).run([{**c, "state": "ok"} for c in both])
    assert open_tasks(data) == []


def test_refresh_before_expiry_saves_new_refresh_at_once(env):
    h, _clock, _, _data = env
    h.register("gdrive", "claude", auth_kind="oauth")
    h.set_expiry("claude:gdrive", expires_at=NOW + 600, refresh_expires_at=NOW + 90 * 86400)   # до конца — 10 минут
    saved = []

    def refresher(c):
        return {"expires_at": NOW + 3600, "refresh_expires_at": NOW + 180 * 86400, "refresh_token": "NEW"}
    r = h.refresh_due("claude:gdrive", refresher, margin=15 * 60, save=saved.append)
    assert saved == [{"expires_at": NOW + 3600, "refresh_expires_at": NOW + 180 * 86400, "refresh_token": "NEW"}]
    assert r["expires_at"] == NOW + 3600 and r["status"] == "ok"
    assert "NEW" not in json.dumps(h.state())                        # сам токен в состояние сторожа не пишем
    called = []
    h.refresh_due("claude:gdrive", lambda c: called.append(1), margin=15 * 60)   # срок далеко — не трогаем
    assert called == []


def test_refresh_revoked_is_one_task_no_retries(env):
    h, _clock, sleeps, data = env
    h.register("gdrive", "claude", auth_kind="oauth")
    h.set_expiry("claude:gdrive", expires_at=NOW + 60)

    def revoked(c):
        raise connhealth.Revoked("invalid_grant")
    for _ in range(3):                                               # сколько ни проверяй — задача одна
        c = h.refresh_due("claude:gdrive", revoked, margin=900)
    assert c["status"] == "needs_reauth" and sleeps == []
    assert len(open_tasks(data)) == 1 and len(events(data, "connector_down")) == 1


def test_mcp_down_uses_fallback(env):
    h, _clock, sleeps, data = env
    h.register("gdrive", "claude", auth_kind="oauth", fallback="rclone ~/drive")

    def down(_c):
        raise connhealth.Transient(503)
    c = h.check("claude:gdrive", down, fallback_probe=ok)
    assert c["status"] == "degraded" and c["fallback_active"] is True and c["fallback"] == "rclone ~/drive"
    assert len(sleeps) == 4                                          # 1-2-4-8 с перед запасным путём
    assert events(data, "connector_down") == []                      # работает через запасной путь — не авария
    assert [e["state"] for e in events(data, "connector_degraded")] == ["degraded"]
    assert open_tasks(data) == []


def test_recovery_after_outage_backoff_1_2_4(env):
    h, clock, sleeps, data = env
    h.register("github", "claude", auth_kind="token")
    attempts = {"n": 0}

    def flaky(_c):
        attempts["n"] += 1
        if attempts["n"] <= 3:
            raise connhealth.Transient(503)
    c = h.check("claude:github", flaky)
    assert c["status"] == "ok" and attempts["n"] == 4 and sleeps == [1, 2, 4]
    # длительный отказ → потом восстановление: connector_up и задача закрыта
    h.check("claude:github", lambda _c: (_ for _ in ()).throw(connhealth.Failed("не запускается")))
    assert open_tasks(data)
    clock.t += 1800
    c = h.check("claude:github", ok)
    assert c["status"] == "ok" and open_tasks(data) == [] and len(events(data, "connector_up")) == 1


def test_two_failures_message_once_not_a_loop(env):
    h, clock, _sleeps, data = env
    h.register("github", "claude", auth_kind="token")
    for _ in range(5):
        h.check("claude:github", lambda _c: (_ for _ in ()).throw(connhealth.Failed("упал")))
        clock.t += 1800
    assert len(events(data, "connector_alert")) == 1 and len(open_tasks(data)) == 1


def test_warn_before_expiry_once(env):
    h, _clock, _, data = env
    h.register("gdrive", "claude", auth_kind="oauth")
    h.set_expiry("claude:gdrive", expires_at=NOW + 3600, refresh_expires_at=NOW + 20 * 3600)   # refresh — через 20 ч
    assert h.warn_expiry("claude:gdrive") is True
    assert h.warn_expiry("claude:gdrive") is False                   # второй раз за тот же срок — нет
    assert len(events(data, "connector_expiring")) == 1
    h.register("linear", "claude", auth_kind="oauth")
    h.set_expiry("claude:linear", refresh_expires_at=NOW + 30 * 86400)
    assert h.warn_expiry("claude:linear") is False                   # до срока далеко


def test_reconnect_gives_one_action_and_listing_has_model(env):
    h, _clock, _, _data = env
    h.register("claude.ai Notion", "claude", auth_kind="oauth")
    h.check("claude:claude.ai Notion", auth_fail)
    rc = h.reconnect("claude:claude.ai Notion")
    assert rc["action"] == "login" and "claude.ai" in rc["hint"]
    row = h.listing()[0]
    assert {"id", "service", "harness", "account", "scopes", "auth_kind", "status", "expires_at", "refresh_expires_at",
            "last_check", "last_ok", "last_error", "fail_count", "fallback", "fallback_active",
            "owner_task_id"} <= set(row)
    assert h.attention() == 1                                        # плашка «Требуют внимания: N»


def test_error_text_has_no_secrets(env):
    h, *_ = env
    h.register("github", "claude", auth_kind="token")
    msg = "401 token=ghp_" + "a" * 36 + " " + "x" * 400
    c = h.check("claude:github", lambda _x: (_ for _ in ()).throw(connhealth.Failed(msg)))
    assert "ghp_" not in c["last_error"] and len(c["last_error"]) <= 200


# ---------- проба по журналам Claude Code (вызовы инструментов) ----------
def _rows(service, results, at=NOW - 60):
    """На каждый результат — tool_use mcp__<service>__x и tool_result (True — ошибка с текстом), с шагом в секунду."""
    rows = []
    for i, (is_err, text) in enumerate(results):
        tid, when = f"{service}{at:.0f}-{i}", datetime.fromtimestamp(at + i, UTC).isoformat()
        rows.append({"type": "assistant", "timestamp": when, "message": {"content": [
            {"type": "tool_use", "id": tid, "name": f"mcp__{service}__list_recent_files", "input": {}}]}})
        rows.append({"type": "user", "timestamp": when, "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "is_error": is_err, "content": text}]}})
    return rows


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    os.utime(path, (NOW, NOW))
    return path


def _journal(path, service, results):
    return _write(path, _rows(service, results))


def _probe(service, claude_dir, since=connhealth.SINCE):
    return connhealth.journal_probe(service, connhealth.journal_calls(claude_dir, NOW, since))({})


def test_journal_probe_all_auth_errors_is_authfailed(tmp_path):
    _journal(tmp_path / "projects" / "p" / "s.jsonl", "gdrive", [(True, "MCP server needs you to sign in again")] * 5)
    with pytest.raises(connhealth.AuthFailed):
        _probe("gdrive", tmp_path)


def test_journal_probe_recent_success_is_ok_and_no_calls_is_no_evidence(tmp_path):
    results = [(True, "401 Unauthorized"), (False, "ok"), (False, "ok")]
    _journal(tmp_path / "projects" / "p" / "s.jsonl", "github", results)
    assert _probe("github", tmp_path) is None
    with pytest.raises(connhealth.NoEvidence):
        _probe("linear", tmp_path)


def test_all_connections_are_checked_by_one_reading(tmp_path, monkeypatch):
    """31.12: каждое подключение само читало все журналы — 4,4 с и 2 ГБ памяти, и так 17 раз каждые полчаса."""
    claude, opened, back = tmp_path / "claude", [], connhealth.jsonl.lines_back
    for i, svc in enumerate(("gdrive", "github", "claude_ai_Notion")):
        _journal(claude / "projects" / "p" / f"{i}.jsonl", svc, [(True, "401 Unauthorized")] * 3)
    monkeypatch.setattr(connhealth.jsonl, "lines_back", lambda f: opened.append(f.name) or back(f))
    h = connhealth.Health(tmp_path / "data", clock=Clock(), sleep=lambda s: None, rng=lambda: 0.0)
    names = ("gdrive", "github", "claude.ai Notion", "linear", "mail")
    connhealth.run_all(h, [{"harness": "claude", "name": n, "state": "ok"} for n in names], claude_dir=claude)
    assert sorted(opened) == ["0.jsonl", "1.jsonl", "2.jsonl"]
    st = {x["service"]: x["status"] for x in h.listing()}
    # «claude.ai Notion» в журнале — claude_ai_Notion: из-за точки такие подключения не проверялись ни разу
    assert [st[n] for n in names] == ["needs_reauth"] * 3 + ["ok"] * 2


@pytest.mark.parametrize("text", [
    "The user doesn't want to proceed with this tool use. The tool use was rejected",
    "Permission for this action was denied by the Claude Code auto mode classifier. Reason: …",
    "Claude requested permissions to use mcp__mail__mail_apply, but you haven't granted it yet.",
    "<tool_use_error>notes.wav is over the 5 MB limit for uploads from here</tool_use_error>",
    "Input validation error: Invalid arguments for tool SearchEntities: queries: Invalid input",
    "нет подтверждения человека для этого черновика — покажите его человеку",
    "### Error\nTimeoutError: locator.click: Timeout 5000ms exceeded.\nCall log:\n - waiting for getByText('Да')",
])
def test_refusal_or_model_mistake_is_not_a_broken_connection(tmp_path, text):
    _journal(tmp_path / "projects" / "p" / "s.jsonl", "mail", [(False, "ok")] * 3 + [(True, text)] * 5)
    assert _probe("mail", tmp_path) is None


@pytest.mark.parametrize("text", [
    "RuntimeError: WhatsApp: Connection Closed", "почтовый сервер imap.example.com недоступен", "Not connected",
    "### Error\nError: browserType.connectOverCDP: connect ECONNREFUSED 127.0.0.1:9222",
])
def test_lost_connection_is_a_failure(tmp_path, text):
    _journal(tmp_path / "projects" / "p" / "s.jsonl", "mail", [(False, "ok")] * 3 + [(True, text)] * 3)
    with pytest.raises(connhealth.Failed):
        _probe("mail", tmp_path)


def test_only_the_last_day_is_read(tmp_path, monkeypatch):
    """Вчерашние сбои сегодня не считаются, и до начала большого журнала не доходим."""
    old = _rows("mail", [(True, "Not connected")] * 500, at=NOW - 3 * 86400)
    _write(tmp_path / "projects" / "p" / "s.jsonl", old + _rows("mail", [(False, "ok")] * 3))
    taken, back = [], connhealth.jsonl.lines_back
    monkeypatch.setattr(connhealth.jsonl, "lines_back", lambda f: (taken.append(1) or raw for raw in back(f)))
    assert connhealth.journal_calls(tmp_path, NOW) == [("mcp__mail__list_recent_files", False, "")] * 3
    assert len(taken) < 10


def test_copied_journal_is_counted_once(tmp_path):
    """Ветка разговора и смена модели копируют журнал: один сбой в трёх файлах — это один сбой, а не «три подряд»."""
    for name in ("a", "b", "c"):
        _journal(tmp_path / "projects" / "p" / f"{name}.jsonl", "mail", [(True, "Not connected")])
    assert len(connhealth.journal_calls(tmp_path, NOW)) == 1
    with pytest.raises(connhealth.NoEvidence):
        _probe("mail", tmp_path)


def test_service_copies_and_dates_inside_answers_do_not_mislead(tmp_path):
    """Claude Code пишет рядом служебные копии с номером вызова, но без времени: ошибку они не превращают в успех.
    Старая дата внутри ответа — не время записи: на ней чтение не кончается."""
    rows = []
    for use, result in zip(*[iter(_rows("mail", [(True, "Not connected")] * 3))] * 2, strict=True):
        tid = use["message"]["content"][0]["id"]
        rows += [use, {"type": "data-flow-records", "records": [{"tool_use_id": tid}]},
                 {"type": "api-request-blob", "message": result["message"] | {"content": [
                     {"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}, result]
    dated = {"type": "user", "toolUseResult": {"timestamp": "2020-01-01T00:00:00Z"}, "timestamp": rows[-1]["timestamp"]}
    _write(tmp_path / "projects" / "p" / "s.jsonl", [*rows, dated])
    assert connhealth.journal_calls(tmp_path, NOW) == [("mcp__mail__list_recent_files", True, "Not connected")] * 3


def test_successful_answer_is_not_parsed(tmp_path, monkeypatch):
    """Удачный ответ бывает снимком страницы на мегабайты: из него нужен только номер вызова."""
    _journal(tmp_path / "projects" / "p" / "s.jsonl", "browser", [(False, "x" * 300_000)] * 3)
    parsed, parse = [], connhealth.jsonl.parse
    monkeypatch.setattr(connhealth.jsonl, "parse", lambda raw: parsed.append(len(raw)) or parse(raw))
    assert len(connhealth.journal_calls(tmp_path, NOW)) == 3 and max(parsed) < 1000


def test_run_all_probes_by_work_not_by_list(tmp_path):
    """Список говорит «Connected», журнал — 23 из 23 с «sign in again»: статус needs_reauth, не ok."""
    claude = tmp_path / "claude" / "projects"
    _journal(claude / "p" / "s.jsonl", "gdrive", [(True, "MCP server needs you to sign in again")] * 23)
    items = [{"harness": "claude", "name": "gdrive", "state": "ok", "detail": ""},
             {"harness": "claude", "name": "linear", "state": "ok", "detail": ""}]
    h = connhealth.Health(tmp_path / "data", clock=Clock(), sleep=lambda s: None, rng=lambda: 0.0)
    out = connhealth.run_all(h, items, claude_dir=claude.parent)
    st = {x["service"]: x["status"] for x in h.listing()}
    assert st["gdrive"] == "needs_reauth" and st["linear"] == "ok"          # linear — вызовов нет: доверяем списку
    assert any("gdrive" in x and "needs_reauth" in x for x in out)


def test_needs_reauth_but_fallback_works_is_marked(env):
    h, _clock, _s, data = env
    h.register("gdrive", "claude", auth_kind="oauth", fallback="rclone ~/drive")
    c = h.check("claude:gdrive", auth_fail, fallback_probe=ok)
    assert c["status"] == "needs_reauth" and c["fallback_active"] is True      # вход нужен, чтение — через ~/drive
    assert open_tasks(data)                                                    # задача владельцу всё равно есть


def test_drive_fallback_probe(tmp_path):
    (tmp_path / "proj").mkdir()
    assert connhealth.drive_fallback(tmp_path)({}) is None
    with pytest.raises(connhealth.Failed):
        connhealth.drive_fallback(tmp_path / "нет")({})
    with pytest.raises(connhealth.Failed):
        connhealth.drive_fallback(None)({})


def test_api_owner_only_and_reconnect(tmp_path):
    from gas_pult import access
    assert {"/api/connhealth", "/api/connhealth/check", "/api/connhealth/reconnect"} <= access.OWNER_ONLY
    h = connhealth.Health(tmp_path, clock=Clock(), sleep=lambda s: None, rng=lambda: 0.0)
    with pytest.raises(KeyError):
        h.reconnect("claude:нет-такого")
