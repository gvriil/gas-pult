"""Изолированный пользователь и галочка владельца «Разрешить использовать оплаченные модели» (GAS-84).

Проверяем на сервере (fail-closed, без обходов и без изменения UI фокус-ссылок):
1. Отсутствие подтверждённой личности (uid=None, невалидный ID, запрос без cookie) всегда блокирует платный запуск.
2. По умолчанию оплаченные подключения владельца недоступны (paid_models=False).
3. Включать/снимать галочку может только владелец (POST /api/people/paid-models — OWNER_ONLY; admin/member/space → 403).
4. Отдельная папка 0700 под тем же Linux-пользователем НЕ считается изоляцией — запуск заблокирован даже с галочкой.
5. Личный Claude Max (claude) и личные подписки (codex, antigravity) не передаются другому аккаунту даже с галочкой.
6. Два тестовых аккаунта в отдельных пространствах (разные Linux-пользователи pult_t_test_a / pult_t_test_b):
   - без галочки запуск закрыт (new, revive, space/resume);
   - с галочкой работает разрешённая API-модель (openrouter/zai) в пределах дневного лимита;
   - при исчерпании дневного лимита запуск блокируется;
   - после снятия галочки новые запуски и оживления сразу блокируются.
7. Ни в одном случае (с галочкой и без) тестовый пользователь не видит ключей, чатов, памяти и файлов владельца или
   другого тестового аккаунта.
8. Действующая фокус-ссылка сохраняет только явно выданные ей права (проверяется живая focus_rec на сервере);
   поддельная/отозванная/демо/только-чтение/чужое-пространство или попытка переключиться на личный claude — отказ.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer

import pytest

from gas_pult import access, focus, paid_access, people, space_budget, space_sessions, spaces, tenants, webapp, webauth
from gas_pult.config import Config

OWNER = 1001
USER_A = 9001
USER_B = 9002
ADMIN = 9003
MEMBER_NO_OS = 9004
VIEWER_A = 9005
CANARY = "OWNER_SECRET_CANARY_9911"


def http_call(base: str, path: str, body=None, cookie: str = "", headers: dict | None = None):
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    if cookie:
        hdrs["Cookie"] = cookie
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, hdrs)
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, json.loads(raw or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            data = {"raw": raw.decode("utf-8", errors="replace")}
        return e.code, data


# ---------------------------------------------------------------------------
# 1. Fail-closed unit tests: missing identity, fake/revoked focus, OS isolation
# ---------------------------------------------------------------------------
def test_missing_identity_always_blocked(tmp_path):
    store = people.People(tmp_path / "people.json", [OWNER])
    store.add(USER_A, "member", "Тест A", tenant="test-a")
    store.set_paid_models(USER_A, True, daily_usd=1.0)

    for bad_uid in (None, "", "abc", 0, False, True, -1, 999999):
        with pytest.raises(ValueError, match=r"Личность|не найден"):
            paid_access.verify_launch(store, bad_uid, [OWNER], "openrouter", tenant_slug="test-a")


def test_0700_dir_same_linux_user_is_not_isolation(tmp_path):
    store = people.People(tmp_path / "people.json", [OWNER])
    store.add(MEMBER_NO_OS, "member", "Без пространства")
    store.set_paid_models(MEMBER_NO_OS, True, daily_usd=5.0)
    # Даже если у пользователя есть своя папка 0700, без отдельного Linux-пользователя запуск запрещён
    d = people.claude_dir(tmp_path, MEMBER_NO_OS, [OWNER])
    assert d is not None and (d.stat().st_mode & 0o777) == 0o700

    with pytest.raises(ValueError, match=r"отдельное пространство|пользователем Linux"):
        paid_access.verify_launch(store, MEMBER_NO_OS, [OWNER], "openrouter", tenant_slug=None)

    # Даже при указанном slug: если текущий пользователь ОС совпадает с пользователем пространства — отказ
    with pytest.raises(ValueError, match="того же пользователя Linux"):
        paid_access.verify_launch(
            store, MEMBER_NO_OS, [OWNER], "openrouter",
            tenant_slug="test-a", os_user=tenants.user_of("test-a"),
        )


def test_personal_subscriptions_never_shared_even_with_toggle(tmp_path):
    store = people.People(tmp_path / "people.json", [OWNER])
    store.add(USER_B, "member", "Тест B", tenant="test-b")
    store.set_paid_models(USER_B, True, daily_usd=5.0)

    for personal in ("", "claude"):
        with pytest.raises(ValueError, match=r"Claude Max"):
            paid_access.verify_launch(store, USER_B, [OWNER], personal, tenant_slug="test-b")
    for agent in ("codex", "antigravity"):             # кому открыт агент — решает ``gate.why`` (test_gate.py)
        paid_access.verify_launch(store, USER_B, [OWNER], agent, tenant_slug="test-b")

    # Разрешённые API-поставщики проходят в изолированном пространстве в пределах лимита
    paid_access.verify_launch(store, USER_B, [OWNER], "openrouter", tenant_slug="test-b", spent_usd=0.25)
    paid_access.verify_launch(store, USER_B, [OWNER], "zai", tenant_slug="test-b", spent_usd=0.25)

    # Неразрешённый для общего доступа поставщик (например deepseek) и чужое пространство — отказ
    with pytest.raises(ValueError, match="не разрешён"):
        paid_access.verify_launch(store, USER_B, [OWNER], "deepseek", tenant_slug="test-b")
    with pytest.raises(ValueError, match="чужом пространстве"):
        paid_access.verify_launch(store, USER_B, [OWNER], "openrouter", tenant_slug="test-a")


def test_focus_rec_checked_strictly_on_server(tmp_path):
    store = people.People(tmp_path / "people.json", [OWNER])
    now = int(time.time())

    # Отозванная, истёкшая, демо, встреча, только-чтение — всегда отказ
    bad_recs = [
        {},
        {"id": "f1", "state": "active", "exp": now - 10},
        {"id": "f2", "state": "revoked", "exp": now + 3600},
        {"id": "f3", "state": "active", "exp": now + 3600, "mode": focus.DEMO},
        {"id": "f4", "state": "active", "exp": now + 3600, "mode": focus.MEETING},
        {"id": "f5", "state": "active", "exp": now + 3600, "mode": focus.SPACE, "space": "test-a", "rights": "read"},
    ]
    for rec in bad_recs:
        with pytest.raises(ValueError):
            paid_access.verify_launch(store, None, [OWNER], "openrouter", focus_rec=rec, tenant_slug="test-a")

    # Ссылка пространства test-a не может запускать в чужом пространстве test-b
    space_rec = {"id": "fs1", "state": "active", "exp": now + 3600, "mode": focus.SPACE,
                 "space": "test-a", "rights": "full"}
    paid_access.verify_launch(store, None, [OWNER], "openrouter", focus_rec=space_rec, tenant_slug="test-a")
    with pytest.raises(ValueError, match="указанном пространстве"):
        paid_access.verify_launch(store, None, [OWNER], "openrouter", focus_rec=space_rec, tenant_slug="test-b")

    # Чат-ссылка на openrouter: оставить openrouter можно, переключить на личный claude — нет (codex — по gate.why)
    chat_rec = {"id": "fc1", "state": "active", "exp": now + 3600, "w": "@1", "by": OWNER}
    paid_access.verify_launch(store, None, [OWNER], "openrouter", focus_rec=chat_rec, window_profile="openrouter")
    with pytest.raises(ValueError, match="личный Claude Max"):
        paid_access.verify_launch(store, None, [OWNER], "claude", focus_rec=chat_rec, window_profile="openrouter")
    paid_access.verify_launch(store, None, [OWNER], "codex", focus_rec=chat_rec, window_profile="openrouter")  # gate


def test_access_tables_keep_toggle_strictly_owner_only():
    assert "/api/people/paid-models" in access.OWNER_ONLY
    assert "/api/people/paid-models" not in access.ADMIN_OK
    assert "/api/people/paid-models" not in access.SPACE_OK
    assert "/api/people/paid-models" not in access.MEMBER_ONLY
    assert "/api/people/paid-models" not in access.FOCUS_POST
    assert "/api/people/paid-models" in access.V1_NEVER


# ---------------------------------------------------------------------------
# 2. Full HTTP server verification on two isolated test accounts
# ---------------------------------------------------------------------------
@pytest.fixture
def stand(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    (tmp_path / "data").mkdir()
    (tmp_path / "cfg").mkdir()

    root = tmp_path / "tenants"
    monkeypatch.setenv("GAS_PULT_TENANTS_ROOT", str(root))
    root.mkdir()
    (root / tenants.MARKER).write_text("{}")

    for slug, title, prof in (("test-a", "Тест A", "openrouter"), ("test-b", "Тест B", "openrouter")):
        (root / slug / "home" / "projects").mkdir(parents=True)
        (root / slug / "config/claude/projects").mkdir(parents=True)
        (root / slug / tenants.META).write_text(json.dumps({"title": title, "profile": prof}))
        (root / slug / "home" / "projects" / "old-chat").mkdir(parents=True)

    owner_proj = tmp_path / "projects" / "owner-secret"
    owner_proj.mkdir(parents=True)
    (owner_proj / "CLAUDE.md").write_text(f"# Secret\n{CANARY}\n", encoding="utf-8")
    (tmp_path / "data" / "inbox").mkdir(parents=True)
    (tmp_path / "data" / "inbox" / "secret.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    cfg = Config(token="1:TEST", owners=[OWNER], region="NL", project_roots=[str(tmp_path / "projects")])
    p = webapp.Panel(cfg)
    p.people.add(USER_A, "member", "Тестовый A", tenant="test-a")
    p.people.add(USER_B, "member", "Тестовый B", tenant="test-b")
    p.people.add(ADMIN, "admin", "Админ")
    p.people.add(MEMBER_NO_OS, "member", "Участник без пространства")
    p.people.add(VIEWER_A, "viewer", "Наблюдатель A", tenant="test-a")
    for uid in (OWNER, USER_A, USER_B, ADMIN, MEMBER_NO_OS, VIEWER_A):
        p.people.accept(uid)
        p.people.set_country(uid, chosen="NL")

    # Записываем секрет владельца в ключи поставщиков (тестовые аккаунты не должны его видеть)
    monkeypatch.setattr(webapp.setup, "installed", lambda *a, **k: True)
    monkeypatch.setattr(tenants, "ready", lambda slug, base_root=None, runner=None, now=None: True)
    monkeypatch.setattr(tenants, "command", lambda t, base="claude", base_root=None: "claude")
    monkeypatch.setattr(p, "space_claude_check", lambda slug, raw, wait=2.0: None)

    launches: list[tuple[str, str, str]] = []
    respawns: list[tuple[str, str]] = []

    def fake_new_window(slug, name, path="", session="main", base_root=None, args="", **kw):
        launches.append((slug, tenants.user_of(slug), name))
        return f"@{10 + len(launches)}"

    monkeypatch.setattr(tenants, "new_window", fake_new_window)

    owner_win = {"id": "@1", "name": "owner-chat", "path": str(owner_proj), "cmd": "claude",
                 "mark": "openrouter", "profile": "openrouter", "channel": False, "stopped": False, "by": str(OWNER)}
    stopped_a = {"id": spaces.wid_of("test-a", "@2"), "name": "a-old",
                 "path": str(root / "test-a/home/projects/old-chat"),
                 "cmd": "bash", "mark": "openrouter", "profile": "openrouter", "channel": False,
                 "stopped": True, "space": "test-a"}
    stopped_b = {"id": spaces.wid_of("test-b", "@3"), "name": "b-old",
                 "path": str(root / "test-b/home/projects/old-chat"),
                 "cmd": "bash", "mark": "openrouter", "profile": "openrouter", "channel": False,
                 "stopped": True, "space": "test-b"}
    all_wins = [owner_win, stopped_a, stopped_b]

    def scoped_wins():
        sc = p.tmux.scoped
        if sc:
            return [w for w in all_wins if w.get("space") == sc]
        return list(all_wins)

    def scoped_win(wid):
        return next((w for w in scoped_wins() if w["id"] == wid), None)

    monkeypatch.setattr(p.tmux, "windows", scoped_wins)
    monkeypatch.setattr(p.tmux, "window", scoped_win)
    monkeypatch.setattr(p.tmux, "screen", lambda wid, n=40: [f"{CANARY} private"] if wid == "@1" else ["ok"])
    monkeypatch.setattr(p.tmux, "respawn", lambda wid, path, cmd, mark="claude", sid=None: respawns.append((wid, mark)))
    monkeypatch.setattr(p.tmux, "new_window", lambda name, path, cmd, mark="claude", by="", sid="":
                        launches.append(("host", paid_access.current_os_user(), mark)) or "@99")
    monkeypatch.setattr(p, "close", lambda w: "закрыто")
    monkeypatch.setattr(space_sessions, "open_paths", lambda slug: set())
    monkeypatch.setattr(space_sessions, "is_open", lambda slug, path: False)

    def fake_create(slug, name):
        d = root / slug / "home" / "projects" / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr(space_sessions, "create", fake_create)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    cookies = {u: f"{webauth.COOKIE}={p.auth.issue(u)}" for u in (OWNER, USER_A, USER_B, ADMIN, MEMBER_NO_OS, VIEWER_A)}
    yield {
        "p": p, "base": base, "root": root, "cookies": cookies,
        "launches": launches, "respawns": respawns,
        "owner_win": owner_win, "stopped_a": stopped_a, "stopped_b": stopped_b,
    }
    srv.shutdown()


def test_two_test_accounts_toggle_limit_revoke_and_isolation(stand):
    base, ck, launches, respawns = stand["base"], stand["cookies"], stand["launches"], stand["respawns"]
    root, p = stand["root"], stand["p"]

    # 1. Без подтверждённой личности — 401 на HTTP и ValueError напрямую
    code, _ = http_call(base, "/api/new", {"name": "anon"})
    assert code == 401
    with pytest.raises(ValueError, match="Личность"):
        p.new_in_space("test-a", "direct-no-uid", uid=None)
    assert not launches

    # 2. Только владелец может менять галочку (USER_A, ADMIN, MEMBER_NO_OS → 403)
    for who in (USER_A, USER_B, ADMIN, MEMBER_NO_OS):
        code, _ = http_call(base, "/api/people/paid-models", {"id": USER_A, "allow": True}, ck[who])
        assert code == 403, f"expected 403 for uid={who}, got {code}"

    # 3. Аккаунт A (галочка по умолчанию выключена): все пути запуска заблокированы
    code, d = http_call(base, "/api/new", {"name": "a1"}, ck[USER_A])
    assert code == 400 and "отключены" in d["error"], (code, d)
    code, d = http_call(base, "/api/revive", {"w": stand["stopped_a"]["id"]}, ck[USER_A])
    assert code == 400 and "отключены" in d["error"], (code, d)     # #781: оживление своего окна — до проверки оплаты
    with pytest.raises(ValueError, match="отключены"):
        p.revive(stand["stopped_a"]["id"], uid=USER_A)
    code, d = http_call(base, "/api/space/resume", {"folder": "old-chat"}, ck[USER_A])
    assert code == 400 and "отключены" in d["error"], (code, d)
    assert not launches and not respawns

    # 4. Участник без отдельного Linux-пользователя (только папка 0700): даже с галочкой запуск заблокирован
    code, _ = http_call(base, "/api/people/paid-models",
                        {"id": MEMBER_NO_OS, "allow": True, "daily_usd": 1.0}, ck[OWNER])
    assert code == 200
    code, d = http_call(base, "/api/new", {"i": 0, "profile": "openrouter"}, ck[MEMBER_NO_OS])
    assert code == 400 and "пользователем Linux" in d["error"], (code, d)
    assert not launches

    # 5. Аккаунт B: владелец включает галочку с лимитом $1.00/день
    code, d = http_call(base, "/api/people/paid-models", {"id": USER_B, "allow": True, "daily_usd": 1.0}, ck[OWNER])
    assert code == 200
    rec_b = next(x for x in d["people"] if x["id"] == USER_B)
    assert rec_b["paid_models"] is True and rec_b["paid_daily_usd"] == 1.0

    # С галочкой разрешённая модель OpenRouter запускается под отдельным Linux-пользователем pult_t_test_b
    code, d = http_call(base, "/api/new", {"name": "b1"}, ck[USER_B])
    assert code == 200 and d["id"].startswith("t:test-b:@"), (code, d)
    assert launches[-1] == ("test-b", "pult_t_test_b", "b1")

    # Личный Claude Max заблокирован для USER_B даже при включённой галочке!
    (root / "test-b" / tenants.META).write_text(
        json.dumps({"title": "Тест B", "profile": "claude", "claude_login": True})
    )
    tenants._cache.clear()
    code, d = http_call(base, "/api/new", {"name": "b-claude"}, ck[USER_B])
    assert code == 400 and "Claude Max" in d["error"], (code, d)
    # Возвращаем openrouter
    (root / "test-b" / tenants.META).write_text(json.dumps({"title": "Тест B", "profile": "openrouter"}))
    tenants._cache.clear()

    # Исчерпание дневного лимита ($1.00) блокирует новый запуск на сервере
    today = date.today().isoformat()
    space_budget.save_store("test-b", {"days": {today: 1.05}})
    code, d = http_call(base, "/api/new", {"name": "b-over-limit"}, ck[USER_B])
    assert code == 400 and "лимит" in d["error"], (code, d)
    space_budget.save_store("test-b", {"days": {today: 0.10}})

    # 6. Проверка изоляции чужих данных на сервере для ОБОИХ аккаунтов (USER_A без галочки, USER_B с галочкой)
    for who, foreign_win in ((USER_A, stand["stopped_b"]["id"]), (USER_B, stand["stopped_a"]["id"])):
        for owner_path in ("/api/keys", "/api/providers", "/api/fallback", "/api/people", "/api/spaces",
                           "/api/project/file?p=CLAUDE.md", "/api/media?p=secret.png"):
            code, resp = http_call(base, owner_path, None, ck[who])
            assert code == 403, (who, owner_path, code, resp)
            assert CANARY not in json.dumps(resp, ensure_ascii=False)
        code, resp = http_call(base, "/api/sessions", None, ck[who])
        assert code == 200
        ids = [s["id"] for s in resp["sessions"]]
        assert "@1" not in ids and foreign_win not in ids
        assert CANARY not in json.dumps(resp, ensure_ascii=False)
        for target in ("@1", foreign_win):
            q_w = urllib.parse.quote(target, safe="")
            assert http_call(base, f"/api/history?w={q_w}", None, ck[who])[0] == 404
            assert http_call(base, f"/api/screen?w={q_w}", None, ck[who])[0] == 404

    # 7. После снятия галочки новые запуски и оживления USER_B блокируются немедленно
    code, d = http_call(base, "/api/people/paid-models", {"id": USER_B, "allow": False}, ck[OWNER])
    assert code == 200
    assert next(x for x in d["people"] if x["id"] == USER_B)["paid_models"] is False

    n_before = len(launches)
    code, d = http_call(base, "/api/new", {"name": "b-after-revoke"}, ck[USER_B])
    assert code == 400 and "отключены" in d["error"], (code, d)
    code, d = http_call(base, "/api/revive", {"w": stand["stopped_b"]["id"]}, ck[USER_B])
    assert code == 400 and "отключены" in d["error"], (code, d)     # #781: оживление своего окна — до проверки оплаты
    with pytest.raises(ValueError, match="отключены"):
        p.revive(stand["stopped_b"]["id"], uid=USER_B)
    code, d = http_call(base, "/api/space/resume", {"folder": "old-chat"}, ck[USER_B])
    assert code == 400 and "отключены" in d["error"], (code, d)
    assert len(launches) == n_before and not respawns


def test_focus_link_preserves_granted_rights_and_blocks_escalation(stand, monkeypatch):
    base, p = stand["base"], stand["p"]
    monkeypatch.setattr(webapp.models, "command", lambda *a, **k: "claude --settings /tmp/or.json")
    f = p.focus.new(stand["owner_win"], OWNER)
    val, _ = p.focus.open(f["token"], "", "Safari")
    fck = f"{focus.COOKIE}={val}"
    fx = {focus.HEADER: "1"}

    # Попытка переключить чат фокус-ссылки с openrouter на личный Claude Max владельца → отказ 400
    code, d = http_call(base, "/api/restart", {"w": "@1", "profile": "claude", "keep": True}, fck, fx)
    assert code == 400 and "Claude Max" in d["error"], (code, d)

    # Перезапуск с выданным этой ссылке openrouter — работает
    code, d = http_call(base, "/api/restart", {"w": "@1", "profile": "openrouter", "keep": True}, fck, fx)
    assert code == 200, (code, d)

    # После отзыва ссылки — 410 Gone
    p.focus.revoke(f["id"])
    code, _ = http_call(base, "/api/restart", {"w": "@1", "profile": "openrouter", "keep": True}, fck, fx)
    assert code == 410


def test_test_phase_allows_claude_only_with_space_token(tmp_path, monkeypatch):
    """decisions/0014 (Б1): в фазе теста Claude участнику — только на долгом входе своего пространства."""
    root = tmp_path / "tenants"
    monkeypatch.setenv("GAS_PULT_TENANTS_ROOT", str(root))
    (root / "test-b" / "config/claude").mkdir(parents=True)
    store = people.People(tmp_path / "people.json", [OWNER])
    store.add(USER_B, "member", "Тест B", tenant="test-b")

    for personal in ("", "claude"):        # файла входа нет — прежний отказ и в фазе теста
        with pytest.raises(ValueError, match=r"Claude Max"):
            paid_access.verify_launch(store, USER_B, [OWNER], personal, tenant_slug="test-b", test_phase=True)

    (root / "test-b" / "config/claude" / tenants.OAUTH_FILE).write_text("x")
    for personal in ("", "claude"):        # вход пространства есть, фаза теста — запуск разрешён
        paid_access.verify_launch(store, USER_B, [OWNER], personal, tenant_slug="test-b", test_phase=True)
        with pytest.raises(ValueError, match=r"Claude Max"):          # фаза теста выключена — отказ
            paid_access.verify_launch(store, USER_B, [OWNER], personal, tenant_slug="test-b")

    with pytest.raises(ValueError, match="того же пользователя Linux"):   # изоляция ОС по-прежнему нужна
        paid_access.verify_launch(store, USER_B, [OWNER], "claude", tenant_slug="test-b", test_phase=True,
                                  os_user=tenants.user_of("test-b"))
    store.add(VIEWER_A, "viewer", "Наблюдатель", tenant="test-b")
    with pytest.raises(ValueError, match="Наблюдатель"):               # наблюдатель — нет и в фазе теста
        paid_access.verify_launch(store, VIEWER_A, [OWNER], "claude", tenant_slug="test-b", test_phase=True)


def test_config_test_phase_defaults_on():
    assert Config(token="t", owners=[OWNER]).test_phase is True
