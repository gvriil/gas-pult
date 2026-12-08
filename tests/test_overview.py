"""Экран «Обзор» (GAS-79): файл сборщика (формат v1) и источники пульта; «Не проверено» по умолчанию, устаревший файл,
нет файла, без дублей со сборщиком; ``GET /api/overview`` — только владельцу. Сеть не нужна: всё во временной папке."""

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_project_chats import call
from test_project_chats import server as server

from gas_pult import access, overview

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "gas_pult" / "web"
JS = (WEB / "js" / "overview.js").read_text(encoding="utf-8")
CORE = (WEB / "index.html").read_text(encoding="utf-8")
RU = json.loads((WEB / "i18n" / "ru.json").read_text(encoding="utf-8"))
EN = json.loads((WEB / "i18n" / "en.json").read_text(encoding="utf-8"))
NOW = 1_800_000_000.0                                   # 15.01.2027: «сейчас» во всех проверках


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Папка данных пульта, файл сборщика, сводка расхода — всё во временной папке."""
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("GAS_PULT_STATUS_FILE", str(tmp_path / "status.json"))
    monkeypatch.setenv("GAS_PULT_SPEND_FILE", str(tmp_path / "queue.jsonl"))
    overview._tail.clear()
    return SimpleNamespace(data=data, deadlines=[], status_file="", root=tmp_path)


def put(env, d):
    (env.root / "status.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def collector(gen: float = NOW - 120, **kw) -> dict:
    return {"version": 1, "generated_at": iso(gen), "host": "ubuntu", "sections": [
        {"id": "infra", "title": "Инфраструктура", "items": [
            {"id": "mem", "title": "Память", "status": "ok", "value": "занято 61 %", "detail": "",
             "source": "/proc/meminfo", "checked_at": iso(NOW - 60), "action": None,
             "history": [[NOW - 120, 60], [NOW - 60, 61], ["x", 1]]},
            {"id": "disk", "title": "Диск", "status": "bad", "value": "занято 99 %", "source": "statvfs /",
             "checked_at": iso(NOW - 60), "action": {"text": "Почистить", "url": "javascript:alert(1)"}},
            {"id": "gw", "title": "Шлюз", "status": "ok", "source": "curl"},                    # без времени
            {"id": "odd", "title": "Странный", "status": "green", "checked_at": iso(NOW - 60)},  # не из списка
            {"id": "warm", "title": "Нагрев", "status": "warn", "checked_at": iso(NOW - 60)}]},
        {"id": "projects", "title": "Проекты", "items": [
            {"id": "p1", "title": "Второй склад", "status": "warn", "value": "ждёт договор",
             "checked_at": iso(NOW - 600), "action": {"text": "Доска", "url": "https://example.com/board"}}]},
        {"id": "custom", "title": "Своё", "items": [{"id": "c", "title": "Что-то", "status": "ok",
                                                     "checked_at": iso(NOW - 60)}]}],
        "events": [{"at": iso(NOW - 3600), "level": "recovered", "title": "Сайт снова отвечает", "source": "watch"},
                   {"at": iso(NOW - 8 * 86400), "level": "bad", "title": "Давно", "source": "watch"},
                   {"at": iso(NOW - 60), "level": "weird", "title": "Без уровня", "source": "watch"}],
        "decisions": [{"title": "Продлить хостинг", "why": "через 2 дня", "action": "Оплатить",
                       "url": "https://example.com/pay"}, {"title": "", "why": "без заголовка — не берём"}], **kw}


def by_id(d: dict) -> dict:
    return {f"{s['id']}/{x['id']}": x for s in d["sections"] for x in s["items"]}


# ---------- файл сборщика ----------
def test_item_honesty_and_cleaning(env):
    put(env, collector())
    d = overview.build(env, {}, [], now=NOW)
    it = by_id(d)
    assert it["infra/mem"]["status"] == "ok" and it["infra/mem"]["history"] == [[NOW - 120, 60], [NOW - 60, 61]]
    assert it["infra/disk"]["status"] == "bad"
    assert it["infra/disk"]["action"] == {"text": "Почистить", "url": ""}      # javascript: — не ссылка
    assert it["infra/gw"]["status"] == "unknown" and it["infra/gw"]["note"] == {"code": "no_time"}   # без времени
    assert it["infra/odd"]["status"] == "unknown" and it["infra/odd"]["note"] == {"code": "status"}
    assert [x["status"] for x in d["sections"][0]["items"]][:3] == ["bad", "warn", "unknown"]   # сначала существенное
    assert d["sections"][-1]["id"] == "custom"                     # неизвестный раздел — в конце, не теряется
    assert d["file"]["state"] == "ok" and d["file"]["age_min"] == 2 and d["file"]["host"] == "ubuntu"
    assert it["infra/status.file"]["status"] == "ok"                           # «Сборщик состояния»
    assert [e["title"] for e in d["events"]] == ["Без уровня", "Сайт снова отвечает"]   # старше недели — нет
    assert d["events"][0]["level"] == "info"
    assert [x["title"] for x in d["decisions"]] == ["Продлить хостинг"] and d["decisions"][0]["url"].startswith("https")


def test_helpers_reject_bad_input():
    assert overview.link("//evil.example/x") == "" and overview.link("/w/overview") == "/w/overview"
    assert overview.link("https://example.com/a b") == "" and overview.link("ftp://x") == ""
    assert overview.when("2026-12-08T10:00:00Z") == datetime(2026, 12, 8, 10, tzinfo=UTC).timestamp()
    assert overview.when("вчера") is None and overview.when(True) is None
    assert overview.when("1999-01-01T00:00:00Z") is None
    assert overview.when(NOW + 3600, NOW) is None                              # из будущего — не верим
    assert overview.history([[1, 2]]) is None
    assert overview.history([[3, 4], [1, float("nan")], [2, 1]]) == [[2, 1], [3, 4]]
    assert len(overview.history([[i, i] for i in range(2000)])) == overview.MAX["history"]
    assert overview.text("а" * 500, 10) == "а" * 9 + "…" and overview.text(1.0, 5) == "1"
    assert overview.worst({"unknown": 3}) == "unknown" and overview.worst({"unknown": 3, "ok": 1}) == "ok"


def test_stale_file_all_items_unknown(env):
    put(env, collector(gen=NOW - 22 * 60))
    d = overview.build(env, {}, [], now=NOW)
    it = by_id(d)
    files = [x for s in d["sections"] for x in s["items"] if x["origin"] == "file"]
    assert files and all(x["status"] == "unknown" and x["note"] == {"code": "stale", "n": 22} for x in files)
    assert it["infra/disk"]["was"] == "bad" and "was" not in it["infra/gw"]     # прежнее состояние — видно
    assert it["infra/status.file"]["status"] == "warn" and "22" in it["infra/status.file"]["detail"]
    assert d["file"]["state"] == "stale" and d["counts"]["bad"] == 0           # устаревшее «не работает» — не красное


def test_missing_file_shows_only_pult(env):
    d = overview.build(env, {}, [], now=NOW)
    assert d["file"]["state"] == "missing" and all(x["origin"] == "pult" for s in d["sections"] for x in s["items"])
    assert "infra/status.file" not in by_id(d)                                # у клиента сборщика нет — пункта нет


@pytest.mark.parametrize("raw,code", [(b"{broken", "json"), (b"[]", "shape"), (b'{"version": 2}', "version")])
def test_invalid_file_is_bad(env, raw, code):
    (env.root / "status.json").write_bytes(raw)
    d = overview.build(env, {}, [], now=NOW)
    it = by_id(d)["infra/status.file"]
    assert d["file"]["state"] == "invalid" and d["file"]["error"]["code"] == code and it["status"] == "bad"
    assert it["detail"] and not it["detail"].startswith("ov.")                 # текст из словаря, не ключ


def test_no_generated_at_is_stale(env):
    put(env, {**collector(), "generated_at": None})
    d = overview.build(env, {}, [], now=NOW)
    assert d["file"]["state"] == "stale" and by_id(d)["infra/mem"]["note"] == {"code": "no_gen"}


# ---------- источники пульта: «Не проверено» по умолчанию ----------
def test_unknown_by_default(env):
    (env.data / "connhealth.json").write_text(json.dumps({"conns": {"claude:gdrive": {"status": "ok"}}}))
    d = overview.build(env, {}, [], now=NOW)
    it = by_id(d)
    assert it["infra/pult.bot"]["status"] == "unknown" and it["infra/pult.bot"]["note"] == {"code": "no_beat"}
    assert it["integrations/conn.claude:gdrive"]["status"] == "unknown"   # «ok» без проверки — значение по умолчанию
    assert d["counts"]["ok"] == 0 and d["worst"] == "unknown"


def test_heartbeats(env):
    (env.data / "heartbeat-bot").write_text(f"{int(NOW - 30)} x\n")
    (env.data / "heartbeat-web").write_text(f"{int(NOW - 900)} x\n")
    it = by_id(overview.build(env, {}, [], now=NOW))
    assert it["infra/pult.bot"]["status"] == "ok" and it["infra/pult.bot"]["checked_at"] == int(NOW - 30)
    assert it["infra/pult.web"]["status"] == "bad" and "15" in it["infra/pult.web"]["detail"]


def test_connections_merge(env):
    (env.data / "connhealth.json").write_text(json.dumps({"conns": {
        "claude:browser": {"status": "failed", "last_check": NOW - 3 * 3600, "last_error": "TimeoutError"},
        "claude:notion": {"status": "needs_reauth", "last_check": NOW - 60, "owner_task_id": "t9"},
        "claude:off": {"status": "disabled", "last_check": NOW - 60}}}))
    (env.data / "connwatch_state.json").write_text(json.dumps({"checked": NOW - 600, "conns": {
        "claude:browser": {"state": "ok"}, "claude:notion": {"state": "ok"}, "pi:github": {"state": "needs_auth"}}}))
    it = by_id(overview.build(env, {}, [], now=NOW))
    assert it["integrations/conn.claude:browser"]["status"] == "warn"     # падало раньше, теперь отвечает — нестабильно
    assert it["integrations/conn.claude:notion"]["status"] == "bad"      # нужен вход — новее рукопожатия
    assert it["integrations/conn.claude:notion"]["action"] == {"text": RU["ov.act.task"], "task": "t9"}
    assert it["integrations/conn.pi:github"]["status"] == "bad" and "integrations/conn.claude:off" not in it
    assert it["integrations/conn.pi:github"]["title"] == "github · Pi"
    old = {"checked": NOW - 5 * 3600, "conns": {"pi:x": {"state": "ok"}}}
    (env.data / "connwatch_state.json").write_text(json.dumps(old))
    assert by_id(overview.build(env, {}, [], now=NOW))["integrations/conn.pi:x"]["note"] == {"code": "old"}


def test_models_selftest_and_money(env, monkeypatch):
    from gas_pult import selftest
    pub = {"t": NOW - 3600, "running": False, "checks": list(selftest.CHECKS), "profiles": [
        {"id": "zai", "title": "Z.ai", "t": NOW - 3600, "ok": True, "checks": dict.fromkeys(selftest.CHECKS, True)},
        {"id": "deepseek", "title": "DeepSeek", "t": NOW - 3600, "ok": True, "checks": {}},
        {"id": "openrouter", "title": "OpenRouter", "t": NOW - 3 * 86400, "ok": False,
         "checks": {"memory": True}, "error": "timeout"},
        {"id": "nvidia", "title": "NVIDIA", "t": None, "ok": False, "checks": {}}]}
    monkeypatch.setattr(selftest, "public", lambda data, state: pub)
    it = by_id(overview.build(env, {"no_balance": {"deepseek": NOW - 600}}, [], now=NOW))
    assert it["models/model.zai"]["status"] == "ok" and it["models/model.zai"]["profile"] == "zai"
    assert it["models/model.deepseek"]["status"] == "bad" and it["models/model.deepseek"]["value"] == RU["ov.mod.money"]
    assert it["models/model.openrouter"]["status"] == "unknown" and it["models/model.openrouter"]["was"] == "bad"
    assert it["models/model.nvidia"]["note"] == {"code": "never"}


def test_limits_and_registry(env, tmp_path):
    lim = {"at": NOW - 30, "limits": {"five_hour": {"used": 90, "resets_at": NOW + 3600}},
           "week": {"used": 72, "resets_at": NOW + 86400, "level": "warn", "proj": 96, "out_at": None}}
    xs = {x["id"]: x for x in overview.limit_items({"cost_limits": {"day": 10}, "cost_paused": {"@1": 1}},
                                                   {"today": {"usd": 8.5}}, NOW, lambda k, **kw: k, lim)}
    assert (xs["limit.five_hour"]["status"], xs["limit.seven_day"]["status"]) == ("bad", "warn")
    assert xs["limit.day"]["status"] == "warn" and xs["limit.day"]["meter"] == {"used": 8.5, "of": 10.0, "unit": "$"}
    assert xs["limit.paused"]["status"] == "warn"
    day = overview.limit_items({"cost_limits": {"day": 10}}, {"today": {"usd": None}}, NOW, lambda k, **kw: k, {})
    assert day[0]["status"] == "unknown"                                       # цена неизвестна — не «работает»
    today = datetime.fromtimestamp(NOW).date()
    reg = tmp_path / "сроки.md"
    reg.write_text("| Что | Когда кончается |\n|---|---|\n"
                   f"| Сервер | {(today.replace(day=1)).strftime('%d.%m.%Y')} |\n"
                   f"| Домен | {today.strftime('%d.%m.%Y')} |\n| Касса | 01.01.2099 |\n", encoding="utf-8")
    env.deadlines = [str(reg)]
    d = overview.build(env, {}, [], now=NOW)
    assert by_id(d)["finance/deadlines"]["status"] == "bad"
    assert [x["title"] for x in d["decisions"] if x["kind"] == "deadline"][:1] == ["Продлить: Сервер"]
    env.deadlines = [str(tmp_path / "нет.md")]
    assert by_id(overview.build(env, {}, [], now=NOW))["finance/deadlines"]["note"] == {"code": "no_file"}


def test_no_double_count_with_collector(env, tmp_path):
    """Сборщик уже читает selftest.json и реестр сроков — пульт свои пункты из них не добавляет."""
    reg = tmp_path / "сроки.md"
    reg.write_text("| Что | Когда кончается |\n|---|---|\n| Сервер | 01.01.2000 |\n", encoding="utf-8")
    env.deadlines = [str(reg)]
    data = collector()
    data["sections"].append({"id": "models", "items": [{"id": "st", "title": "zai — самопроверка", "status": "ok",
                                                         "source": "пульт selftest.json",
                                                         "checked_at": iso(NOW - 60)}]})
    data["sections"].append({"id": "finance", "items": [{"id": "due", "title": "Сервер", "status": "bad",
                                                          "source": "infra/сроки.md", "checked_at": iso(NOW - 60)}]})
    put(env, data)
    d = overview.build(env, {}, [], now=NOW)
    assert "finance/deadlines" not in by_id(d) and not [x for x in d["decisions"] if x["kind"] == "deadline"]
    assert all(x["origin"] == "file" for x in next(s for s in d["sections"] if s["id"] == "models")["items"])
    put(env, collector(gen=NOW - 3600))                                       # устарел — пульт показывает своё
    assert "finance/deadlines" in by_id(overview.build(env, {}, [], now=NOW))


def test_events_recovered_and_errors(env):
    log = [{"ts": str(NOW - 7200), "ev": "connector_down", "harness": "claude", "name": "notion", "state": "failed"},
           {"ts": str(NOW - 3600), "ev": "connector_up", "harness": "claude", "name": "notion", "state": "ok"},
           {"ts": str(NOW - 1800), "ev": "connector_relogin", "harness": "pi", "name": "x", "result": "needs_owner"},
           {"ts": str(NOW - 600), "ev": "server_error", "path": "/api/history/@3", "exc": "OSError"},
           {"ts": str(NOW - 9 * 86400), "ev": "connector_up", "harness": "claude", "name": "old"},
           {"ts": str(NOW - 60), "ev": "recv", "mid": "m1"}]
    (env.data / "chat-events.jsonl").write_text("\n".join(json.dumps(x) for x in log) + "\n")
    state = {"fallback_log": [{"ts": NOW - 300, "name": "штаб", "from": "claude", "to": "openrouter", "text": "…"}]}
    d = overview.build(env, state, [], now=NOW)
    rec = [e for e in d["events"] if e["level"] == "recovered"]
    assert [e["source"] for e in rec] == ["state.json · fallback_log", "chat-events.jsonl"]
    assert "OpenRouter" in rec[0]["title"] and "notion" in rec[1]["title"]
    assert [e["level"] for e in d["events"]] == ["recovered", "recovered", "bad"]   # relogin без «clicked» — не событие
    err = by_id(d)["incidents/errors.server"]
    assert err["status"] == "warn" and err["value"] == "1" and "/api/history" in err["detail"]
    assert by_id(d)["incidents/errors.js"]["status"] == "ok"


def test_tasks_and_spend(env):
    tasks = [{"id": "t1", "title": "Решить цену", "status": "waiting", "kind": "decision", "next": "выбрать"},
             {"id": "t2", "title": "Позже", "status": "todo"}, {"id": "t3", "title": "Команда", "status": "waiting",
                                                               "kind": "command"}]
    d = overview.build(env, {}, tasks, {"today": {"usd": 3.21, "estimate": True, "unknown": False}}, now=NOW)
    assert [(x["task"], x["task_kind"]) for x in d["decisions"]] == [("t1", "decision"), ("t3", "command")]
    assert d["decisions_total"] == 2
    assert d["spend"]["today"]["usd"] == 3.21 and d["spend"]["week"]["updated"] is None   # сводки нет — графика нет
    assert len(d["spend"]["week"]["days"]) == 7 and overview.brief(d) == {"now": NOW, "counts": d["counts"],
                                                                           "worst": d["worst"]}


def test_english_texts(env):
    d = overview.build(env, {}, [], lang="en", now=NOW)
    it = by_id(d)
    assert d["sections"][0]["title"] == EN["ov.sec.infra"] and it["infra/pult.bot"]["title"] == EN["ov.it.bot"]
    assert overview.build(env, {}, [], lang="de", now=NOW)["lang"] == "ru"


def test_path_precedence(monkeypatch, tmp_path):
    cfg = SimpleNamespace(status_file=str(tmp_path / "cfg.json"))
    monkeypatch.setenv(overview.ENV, str(tmp_path / "env.json"))
    assert overview.path(cfg) == tmp_path / "env.json"
    monkeypatch.delenv(overview.ENV)
    assert overview.path(cfg) == tmp_path / "cfg.json"
    assert overview.path(SimpleNamespace(status_file="")) == Path(overview.DEFAULT).expanduser()


# ---------- API ----------
def test_api_owner_only(server, monkeypatch, tmp_path):
    p, base, *_ = server
    monkeypatch.setenv("GAS_PULT_STATUS_FILE", str(tmp_path / "status.json"))
    monkeypatch.setenv("GAS_PULT_SPEND_FILE", str(tmp_path / "queue.jsonl"))
    (tmp_path / "status.json").write_text(json.dumps(collector(gen=time.time() - 60)), encoding="utf-8")
    code, d = call(base, "/api/overview", tok=p.auth.issue(1))
    assert code == 200 and d["file"]["state"] == "ok"
    assert {"counts", "worst", "sections", "events", "decisions", "spend", "limits", "file"} <= set(d)
    assert call(base, "/api/overview?brief=1", tok=p.auth.issue(1))[1].keys() == {"now", "counts", "worst"}
    assert call(base, "/api/overview?lang=en", tok=p.auth.issue(1))[1]["lang"] == "en"
    for uid in (2, 3):                                                         # участник и наблюдатель — нет
        assert call(base, "/api/overview", tok=p.auth.issue(uid))[0] == 403
    assert call(base, "/api/overview")[0] in (401, 403)
    assert "/api/overview" in access.OWNER_ONLY


def test_pop_window_serves_panel(server):
    import urllib.request
    _, base, *_ = server
    with urllib.request.urlopen(base + "/w/overview") as r, urllib.request.urlopen(base + "/") as root:
        assert r.status == 200 and r.read() == root.read()


# ---------- интерфейс ----------
def test_dictionary_has_every_key():
    keys = {"ov." + k for k in re.findall(r'\bt\("([a-z0-9_.]+)"', JS)}
    py = (ROOT / "src/gas_pult/overview.py").read_text(encoding="utf-8")
    keys |= set(re.findall(r'\bt\("(ov\.[a-z0-9_.]+)"', py))
    keys |= {f"ov.{p}.{s}" for p in ("s", "c") for s in overview.STATUSES} | {f"ov.lv.{x}" for x in overview.LEVELS}
    keys |= {f"ov.sec.{x}" for x in overview.SECTIONS} | {f"ov.src.{x}" for x in ("file", "deadline", "task")}
    keys |= {f"ov.note.{x}" for x in ("status", "no_time", "stale", "no_gen", "old", "never", "no_beat", "no_price",
                                       "no_file")}
    keys |= {f"ov.col.{x}" for x in ("read", "big", "json", "shape", "version", "ok", "stale")}
    keys |= {f"ov.ev.{x}" for x in ("down", "up", "degraded", "expiring", "relogin", "fallback")}
    keys -= {k for k in keys if k.endswith(".")}
    assert keys <= RU.keys() and keys <= EN.keys(), sorted(keys - RU.keys() - EN.keys())


def test_core_entry_and_part():
    assert 'if (meta?.role === "owner") part("overview").then((m) => m.init(), () => {});' in CORE   # только владельцу
    assert "(terminal|chat|browser|overview)" in CORE and 'if (POP_KIND === "overview") part("overview")' in CORE
    assert len(CORE.encode()) < 770_000
    assert 'document.getElementById("navToday").before(b)' in JS               # первым пунктом меню владельца
    assert 'api("/api/overview?brief=1")' in JS and "POLL = 300000" in JS      # красная точка — раз в 5 минут
    assert 'html[data-ov="bad"] #navOv::after' in JS
    assert "DEMO" not in JS                                                    # примеры — только в js/demo.js
    assert '"/api/overview") return demoOverview(path)' in (WEB / "js" / "demo.js").read_text(encoding="utf-8")


def _e2e(name: str):
    import importlib.util
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    pytest.importorskip("playwright.sync_api")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / "e2e" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.run(f"http://127.0.0.1:{srv.server_address[1]}/index.html?demo&dev")
    finally:
        srv.shutdown()


def test_e2e_overview_demo():
    _e2e("overview_demo")
