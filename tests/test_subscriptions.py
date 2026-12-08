"""«Подписки и лимиты» (GAS-78): реестр сроков, доступ Claude Code по журналам, неделя подписки, сводка и
``GET /api/subscriptions`` — только владельцу. Сеть и платёжные сервисы не нужны: файлы — во временной папке."""

import datetime as dt
import json
import os
import time

import pytest
from test_project_chats import call
from test_project_chats import server as server

from gas_pult import access, ctxsnap, subscriptions, transcripts

TODAY = dt.date(2026, 12, 8)

MD = """# Реестр

## Сроки

| Что | Где | Когда кончается | Сколько стоит | Баланс |
|---|---|---|---|---|
| **Сервер А** | https://example.com/pay , бот | 08.12.2026 | 37,5 $ / 30 дней | — |
| Просроченный | панель | 01.12.2026 (было 24.11) | 10 $ | — |
| Домен б | reg | 10.12.2026 | 5 338 ₽ | — |
| Хостинг в | https://example.org/hosting. | 14.12.2026 | 1 | — |
| Касса г | x | 05.03.2027 | — | — |
| Подписка д | https://example.net | не найдено (письмо без даты) | не найдено | — |
| Кредиты е | x | — (предоплата) | — | 16 $ |
| Домен ж | reg | 31.02.2027 | — | — |
| Длинная сумма | x | 20.12.2026 | """ + "я" * 80 + """ | — |
| Страшная ссылка | javascript:alert(1) | 20.12.2026 | — | — |

## Ключи

| Ключ | Срок |
|---|---|
| gh | 09.12.2026 |
"""


@pytest.fixture
def reg(tmp_path):
    f = tmp_path / "сроки.md"
    f.write_text(MD, encoding="utf-8")
    return f


def by_name(rows):
    return {r["name"]: r for r in rows}


def test_registry_dates_levels_urls(reg):
    before = reg.read_bytes()
    rows = subscriptions.registry(str(reg), today=TODAY)
    r = by_name(rows)
    a = r["Сервер А"]
    assert (a["date"], a["days"], a["level"]) == ("2026-12-08", 0, "bad")             # сегодня — красный
    assert a["url"] == "https://example.com/pay" and a["amount"] == "37,5 $ / 30 дней"   # ссылка — без пробела
    over = r["Просроченный"]
    assert (over["date"], over["days"], over["level"]) == ("2026-12-01", -7, "bad")   # просрочено
    assert (r["Домен б"]["days"], r["Домен б"]["level"]) == (2, "warn")
    assert (r["Хостинг в"]["days"], r["Хостинг в"]["level"]) == (6, "info")
    assert r["Хостинг в"]["url"] == "https://example.org/hosting"                      # точка в конце — не ссылка
    assert (r["Касса г"]["days"], r["Касса г"]["level"]) == (87, "ok")
    assert reg.read_bytes() == before                                                  # только чтение


def test_registry_unknown_date_is_kept(reg):
    r = by_name(subscriptions.registry(str(reg), today=TODAY))
    for name in ("Подписка д", "Кредиты е", "Домен ж"):                                # «не найдено», «—», 31.02
        assert (r[name]["date"], r[name]["days"], r[name]["level"]) == ("", None, "unknown"), name
    assert r["Подписка д"]["url"] == "https://example.net"
    assert "javascript" not in r["Страшная ссылка"]["url"] and r["Страшная ссылка"]["url"] == ""
    assert len(r["Длинная сумма"]["amount"]) == 60


def test_registry_only_tables_with_deadline_column(reg):
    names = {x["name"] for x in subscriptions.registry(str(reg), today=TODAY)}
    assert "gh" not in names and "Что" not in names and not any(n.startswith("---") for n in names)
    assert len(names) == 10


def test_registry_missing_file_is_empty(tmp_path):
    assert subscriptions.registry(str(tmp_path / "нет.md")) == []
    assert subscriptions.registry("") == []


def test_boundary_levels():
    lv = {d: subscriptions.level(d) for d in (-1, 0, 1, 2, 3, 4, 7, 8)}
    assert lv == {-1: "bad", 0: "bad", 1: "bad", 2: "warn", 3: "warn", 4: "info", 7: "info", 8: "ok"}
    assert subscriptions.level(None) == "unknown"


def entry(kind, at, **kw):
    """Запись журнала: ``err`` — ошибка доступа (как в журнале Claude Code 07.12), ``ok`` — обычный ответ."""
    ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at))
    if kind == "err":
        text = kw.get("text", "Claude Code can't use your Claude subscription, usually because a payment is past due "
                      "· Pay or renew at https://claude.ai/settings/billing")
        return {"type": "assistant", "timestamp": ts, "error": kw.get("error", "oauth_org_not_allowed"),
                "isApiErrorMessage": True,
                "message": {"model": "<synthetic>", "role": "assistant", "content": [{"type": "text", "text": text}]}}
    return {"type": "assistant", "timestamp": ts,
            "message": {"model": kw.get("model", "claude-opus-5-5"), "role": "assistant",
                        "content": [{"type": "text", "text": "готово"}]}}


def log(root, name, rows, age=0.0, now=None):
    d = root / "-proj"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.jsonl"
    f.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")
    t = (now or time.time()) - age
    os.utime(f, (t, t))
    return f


def test_access_closed_when_error_is_newer(tmp_path):
    now = time.time()
    log(tmp_path, "a", [entry("ok", now - 7200), entry("err", now - 600)], now=now)
    got = subscriptions.claude_access(tmp_path, now=now)
    assert got["state"] == "closed" and got["url"] == "https://claude.ai/settings/billing"
    assert abs(got["at"] - (now - 600)) < 2 and "не оплачена" in got["text"]


def test_access_ok_when_reply_is_newer(tmp_path):
    now = time.time()
    log(tmp_path, "a", [entry("err", now - 7200), entry("ok", now - 600)], now=now)
    assert subscriptions.claude_access(tmp_path, now=now)["state"] == "ok"


def test_access_across_files_and_text_match(tmp_path):
    now = time.time()
    log(tmp_path, "a", [entry("ok", now - 3000)], now=now)
    log(tmp_path, "b", [entry("err", now - 100, error="unknown")], now=now)           # по тексту «payment is past due»
    assert subscriptions.claude_access(tmp_path, now=now)["state"] == "closed"
    log(tmp_path, "c", [entry("ok", now - 10)], now=now)                              # другое окно уже отвечает
    assert subscriptions.claude_access(tmp_path, now=now)["state"] == "ok"


def test_access_ignores_foreign_errors_synthetic_and_old_files(tmp_path):
    now = time.time()
    log(tmp_path, "a", [entry("err", now - 50, error="unknown", text="API Error: 422 Failed to deserialize")], now=now)
    log(tmp_path, "b", [entry("ok", now - 40, model="<synthetic>")], now=now)         # <synthetic> — не ответ модели
    assert subscriptions.claude_access(tmp_path, now=now)["state"] == "unknown"       # чужая ошибка — не «закрыт»
    log(tmp_path, "c", [entry("err", now - 200000)], age=200000, now=now)               # файл старше 48 ч — не смотрим
    assert subscriptions.claude_access(tmp_path, now=now)["state"] == "unknown"
    log(tmp_path, "d", [entry("err", now - 60), entry("ok", now - 70, model="<synthetic>")], now=now)
    assert subscriptions.claude_access(tmp_path, now=now)["state"] == "closed"
    assert subscriptions.claude_access(tmp_path / "нет", now=now)["state"] == "unknown"


def test_access_reads_only_the_tail(tmp_path):
    """Журнал в мегабайты: берём хвост до 256 КБ, оборванная первая строка не ломает разбор."""
    now = time.time()
    pad = [{"type": "user", "timestamp": "2026-12-07T10:00:00.000Z", "message": {"content": "х" * 4000}}] * 150
    log(tmp_path, "a", [entry("err", now - 5000), *pad, entry("err", now - 100)], now=now)
    assert os.path.getsize(tmp_path / "-proj" / "a.jsonl") > subscriptions.TAIL
    got = subscriptions.claude_access(tmp_path, now=now)
    assert got["state"] == "closed" and abs(got["at"] - (now - 100)) < 2


def test_week_levels_from_limits():
    now = 1_800_000_000.0
    reset = now + 2 * 86400                                                          # прошло 5 из 7 суток
    out = subscriptions.week({"limits": {"seven_day": {"used": 90, "resets_at": reset}}}, now=now)
    assert out["level"] == "bad" and out["out_at"] and out["out_at"] < reset and out["proj"] > 100
    low = subscriptions.week({"limits": {"seven_day": {"used": 30, "resets_at": reset}}}, now=now)
    assert low["level"] == "ok" and low["out_at"] is None and low["proj"] <= 100 and low["used"] == 30
    warn = subscriptions.week({"limits": {"seven_day": {"used": 72, "resets_at": now + 43200}}}, now=now)
    assert warn["level"] == "warn" and warn["out_at"] is None and warn["proj"] <= 100   # 70 % и больше — предупреждение
    assert subscriptions.week({"limits": {}}, now=now) is None and subscriptions.week(None, now=now) is None


def test_week_reads_snapshots(tmp_path, monkeypatch):
    now = time.time()
    monkeypatch.setenv("GAS_PULT_CTX_DIR", str(tmp_path))
    snap = {"rate_limits": {"seven_day": {"used_percentage": 80, "resets_at": now + 86400}}}
    (tmp_path / "11111111-2222-3333-4444-555555555555.json").write_text(json.dumps(snap), encoding="utf-8")
    assert ctxsnap.limits(now=now)["limits"]["seven_day"]["used"] == 80
    assert subscriptions.week(now=now)["used"] == 80


class Cfg:
    def __init__(self, **kw):
        self.deadlines_file, self.deadlines = "", []
        self.__dict__.update(kw)


def test_report_sorted_and_worst(reg, tmp_path, monkeypatch):
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "нет")
    out = subscriptions.report(Cfg(deadlines_file=str(reg)), today=TODAY)
    assert set(out) == {"access", "week", "items", "worst"}
    days = [x["days"] for x in out["items"]]
    known = [d for d in days if d is not None]
    assert known == sorted(known) and known[0] == -7                                  # просроченные сверху
    assert days[len(known):] == [None] * (len(days) - len(known))                     # «дата не известна» — в конце
    assert out["worst"] == "bad" and out["access"]["state"] == "unknown"


def test_report_worst_and_registry_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "проекты")
    monkeypatch.delenv("GAS_PULT_DEADLINES", raising=False)
    assert subscriptions.report(Cfg())["items"] == [] and subscriptions.report(Cfg())["worst"] == "ok"
    far = tmp_path / "far.md"
    far.write_text("| Что | Где | Когда кончается | Сколько стоит |\n|---|---|---|---|\n"
                   f"| Далеко | x | {(dt.date.today() + dt.timedelta(days=90)):%d.%m.%Y} | 1 |\n", encoding="utf-8")
    assert subscriptions.report(Cfg(deadlines=[str(far)]))["items"][0]["name"] == "Далеко"   # прежний список deadlines
    other = tmp_path / "other.md"
    other.write_text(far.read_text(encoding="utf-8").replace("Далеко", "Другой"), encoding="utf-8")
    assert subscriptions.report(Cfg(deadlines_file=str(other), deadlines=[str(far)]))["items"][0]["name"] == "Другой"
    monkeypatch.setenv("GAS_PULT_DEADLINES", str(far))                                # переменная важнее настроек
    assert subscriptions.report(Cfg(deadlines_file=str(other)))["items"][0]["name"] == "Далеко"
    now = time.time()
    log(tmp_path / "проекты", "a", [entry("err", now - 60)], now=now)                  # доступ закрыт — всё красное
    assert subscriptions.report(Cfg(deadlines_file=str(far)))["worst"] == "bad"


def test_api_owner_only(server, reg, monkeypatch):
    p, base, *_ = server
    monkeypatch.setenv("GAS_PULT_DEADLINES", str(reg))
    now = time.time()
    log(transcripts.CLAUDE_PROJECTS, "a", [entry("err", now - 60)], now=now)
    code, body = call(base, "/api/subscriptions", tok=p.auth.issue(1))
    assert code == 200 and set(body) == {"access", "week", "items", "worst"}
    assert body["access"]["state"] == "closed" and body["worst"] == "bad" and len(body["items"]) == 10
    for uid in (2, 3):                                                                # участник и наблюдатель — нет
        assert call(base, "/api/subscriptions", tok=p.auth.issue(uid))[0] == 403
    assert call(base, "/api/subscriptions")[0] in (401, 403)
    assert "/api/subscriptions" in access.OWNER_ONLY


# --- устойчивость: один битый источник не роняет весь ответ ---

def test_registry_table_without_optional_columns(tmp_path):
    f = tmp_path / "r.md"
    f.write_text("| Что | Когда кончается |\n|---|---|\n| Сервис | 10.12.2026 |\n", encoding="utf-8")
    r = subscriptions.registry(str(f), today=TODAY)
    assert r[0]["days"] == 2 and r[0]["amount"] == "" and r[0]["url"] == ""


def test_registry_bad_bytes(tmp_path):
    f = tmp_path / "r.md"
    head = "| Что | Когда кончается |\n|---|---|\n| Серв"
    f.write_bytes(head.encode() + b"\xff\xfe" + "ис | 10.12.2026 |\n".encode())
    assert subscriptions.registry(str(f), today=TODAY)[0]["days"] == 2


def test_access_string_message_does_not_crash(tmp_path):
    now = time.time()
    bad = {"type": "assistant", "timestamp": "2026-12-08T10:00:00.000Z", "isApiErrorMessage": True, "message": "строка"}
    bad2 = {"type": "assistant", "message": "claude-строка"}
    log(tmp_path, "a", [bad, bad2, entry("ok", now - 5)], now=now)
    assert subscriptions.claude_access(tmp_path, now=now)["state"] == "ok"


def test_access_unknown_without_logs(tmp_path):
    got = subscriptions.claude_access(tmp_path / "нет")
    assert got["state"] == "unknown" and "не проверено" in got["reason"]
    now = time.time()
    log(tmp_path, "old", [entry("ok", now - 300000)], age=300000, now=now)
    assert subscriptions.claude_access(tmp_path, now=now)["state"] == "unknown"
    log(tmp_path, "new", [entry("ok", now - 5)], now=now)
    assert "ключ API" in subscriptions.claude_access(tmp_path, now=now)["hint"]


def test_seen_cleanup_tolerates_concurrent_removal(tmp_path, monkeypatch):
    class Racy(dict):
        def pop(self, k, *a):                          # другой запрос уже убрал ключ
            return super().pop(k, *a)

        def __delitem__(self, k):
            raise KeyError(k)
    racy = Racy({"/ушёл": ((0, 0), 0.0, 0.0)})
    monkeypatch.setattr(subscriptions, "_seen", racy)
    assert subscriptions.claude_access(tmp_path, now=time.time())["state"] == "unknown" and not racy


def test_week_broken_snapshot_is_unknown():
    w = subscriptions.week({"limits": {"seven_day": "строка"}}, now=1.8e9)
    assert w["level"] == "unknown" and "не проверено" in w["reason"]


def test_report_survives_broken_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "нет")
    monkeypatch.setattr(subscriptions, "registry", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(ctxsnap, "limits", lambda **k: {"limits": {"seven_day": 5}})
    out = subscriptions.report(Cfg(deadlines_file="x.md"))
    assert out["items"] == [] and "не проверено" in out["items_reason"]
    assert out["week"]["level"] == "unknown" and out["access"]["state"] == "unknown" and out["worst"] == "ok"
