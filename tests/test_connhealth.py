"""T072 п.8 (04.12): «Подключения» — не терять соединение. Проверка работой (а не списком), запасной путь,
повтор 1-2-4-8 с, обновление токена заранее, предупреждение за сутки, «Переподключить»."""
import json

import pytest

from gas_pult import connhealth, tasks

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
def _journal(path, service, results):
    """Журнал сессии: на каждый результат — tool_use mcp__<service>__x и tool_result (True — ошибка с текстом)."""
    rows = []
    for i, (is_err, text) in enumerate(results):
        tid = f"t{i}"
        rows.append({"type": "assistant", "timestamp": "2026-12-04T10:00:00Z", "message": {"content": [
            {"type": "tool_use", "id": tid, "name": f"mcp__{service}__list_recent_files", "input": {}}]}})
        rows.append({"type": "user", "timestamp": "2026-12-04T10:00:01Z", "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "is_error": is_err, "content": text}]}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def test_journal_probe_all_auth_errors_is_authfailed(tmp_path):
    _journal(tmp_path / "projects" / "p" / "s.jsonl", "gdrive", [(True, "MCP server needs you to sign in again")] * 5)
    probe = connhealth.journal_probe("gdrive", tmp_path, now=lambda: NOW, since=10**12)
    with pytest.raises(connhealth.AuthFailed):
        probe({})


def test_journal_probe_recent_success_is_ok_and_no_calls_is_no_evidence(tmp_path):
    results = [(True, "401 Unauthorized"), (False, "ok"), (False, "ok")]
    _journal(tmp_path / "projects" / "p" / "s.jsonl", "github", results)
    assert connhealth.journal_probe("github", tmp_path, now=lambda: NOW, since=10**12)({}) is None
    with pytest.raises(connhealth.NoEvidence):
        connhealth.journal_probe("linear", tmp_path, now=lambda: NOW, since=10**12)({})


def test_run_all_probes_by_work_not_by_list(tmp_path):
    """Список говорит «Connected», журнал — 23 из 23 с «sign in again»: статус needs_reauth, не ok."""
    claude = tmp_path / "claude" / "projects"
    _journal(claude / "p" / "s.jsonl", "gdrive", [(True, "MCP server needs you to sign in again")] * 23)
    items = [{"harness": "claude", "name": "gdrive", "state": "ok", "detail": ""},
             {"harness": "claude", "name": "linear", "state": "ok", "detail": ""}]
    h = connhealth.Health(tmp_path / "data", clock=Clock(), sleep=lambda s: None, rng=lambda: 0.0)
    out = connhealth.run_all(h, items, claude_dir=claude.parent, since=10**12)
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
