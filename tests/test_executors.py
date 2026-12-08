"""Единый реестр исполнителей и поставщиков (GAS-79, шаг 7): ``executors.py`` и ``GET /api/executors``.

Владелец 08.12: «на компьютере в Telegram видны только китайские поставщики; не вижу Antigravity, Codex и других
исполнителей». Причины (воспроизведено на ``main`` 08.12): смена поставщика у открытого чата прятала всех агентов
(``pickProfile(go, exclude)`` → ``agents = []``) и Claude (текущий), а Codex не запускался ни в одной стране —
``models.allowed("openai")`` считал поставщика неизвестным. Здесь — статусы по каждому источнику, права, «Авто»,
словари и вызов из панели. Сеть, tmux и настоящие программы агентов не нужны.
"""

import importlib.util
import json
import re
import shutil
import threading
import time
import types
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from gas_pult import agy_journal, datapolicy, executors, focus, harness, models, providers, webapp, webauth
from gas_pult.config import Config

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
RU = json.loads((WEB / "i18n" / "ru.json").read_text(encoding="utf-8"))
EN = json.loads((WEB / "i18n" / "en.json").read_text(encoding="utf-8"))
KEYS = {"openrouter": "sk-or-test", "zai": "zai-test", "deepseek": "sk-test"}
SETUP = {"claude": {"installed": True}, "auth": {"logged_in": True}, "at": 1000.0}
NOW = 2_000_000_000.0


class Run:
    """Подмена subprocess.run для ``codex login status``: код ответа и сколько раз звали."""

    def __init__(self, code=0, boom=False):
        self.code, self.boom, self.calls = code, boom, 0

    def __call__(self, argv, **kw):
        self.calls += 1
        if self.boom:
            raise OSError("нет программы")
        return types.SimpleNamespace(returncode=self.code, stdout="Logged in using ChatGPT\n" if not self.code else "",
                                     stderr="" if not self.code else "Not logged in\n")


@pytest.fixture(autouse=True)
def world(monkeypatch, tmp_path):
    """Все агенты «установлены», FCC запущена, подписки нет в журналах — каждый тест меняет своё."""
    bins = {n: f"/opt/bin/{n}" for n in ("pi", "opencode", "hermes", "codex", "antigravity")}
    monkeypatch.setattr(executors, "binary", lambda name: bins.get(name, ""))
    monkeypatch.setattr(executors, "_subs", None)
    monkeypatch.setattr(executors, "_agy", None)         # настоящий agy и его кэш тесты не трогают (см. ниже)
    monkeypatch.setattr(executors, "_acc", {"t": 0.0, "v": None})
    monkeypatch.setattr(models, "local_token", lambda p: "tok")
    monkeypatch.setattr(models, "local_up", lambda p: True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("GAS_PULT_PROVIDERS_POLICY", raising=False)
    executors._login.clear()
    return bins


def reg(owner=True, countries=("NL",), state=None, setup=SETUP, keys=KEYS, tests=None, tmp=None, run=None, **kw):
    data = None
    if tests is not None:
        data = tmp
        (data / "selftest.json").write_text(json.dumps({"results": tests}))
    return executors.registry(state=state or {}, countries=set(countries), owner=owner,
                              setup_st=setup if owner else None, data=data, names=["opus", "sonnet", "haiku"],
                              keys=keys, now=NOW, run=run or Run(), **kw)


def by(r, kind="providers"):
    return {x["id"]: x for x in r[kind]}


# ---------- форма ответа ----------
def test_every_item_has_status_reason_action_source_and_time(tmp_path):
    r = reg(tests={}, tmp=tmp_path)
    assert [x["id"] for x in r["executors"]] == ["claude", "codex", "antigravity", "pi", "opencode", "hermes"]
    assert [x["id"] for x in r["providers"]] == ["claude", "openrouter", "zai", "deepseek", "fcc", "gigachat",
                                                  "yandexgpt", "nvidia"]
    for x in [*r["executors"], *r["providers"]]:
        assert x["status"] in executors.STATUSES and x["why"] in executors.REASONS, x
        assert x["usable"] is (x["status"] in ("available", "unknown"))
        assert x["reason"] and x["source"] and x["policy"]["class"] == "unknown"
        assert x["vars"]["name"]                                     # имя — для словаря, латиницу в словарь не кладём
        assert x["action"] is None or {"do", "text", "url", "cmd", "target"} <= set(x["action"])
    assert r["statuses"] == list(executors.STATUSES) and r["ttl"] == executors.TTL
    assert set(r["auto"]) >= {"provider", "status", "usable", "chain", "skipped", "title"}


def test_battle_like_owner_nl_shows_everything(tmp_path):
    """Как в бою 08.12: ключи OpenRouter, Z.ai, DeepSeek, суточная проверка вчера — без ошибок, агенты установлены."""
    t = NOW - 23 * 3600
    r = reg(tests={k: {"t": t, "error": ""} for k in KEYS}, tmp=tmp_path)
    ex, pr = by(r, "executors"), by(r)
    assert ex["codex"]["status"] == "available" and ex["codex"]["owner_only"] is True     # вход выполнен
    assert (ex["antigravity"]["status"], ex["antigravity"]["why"]) == ("needs_auth", "no_login")   # адаптер есть (#610)
    assert {ex[n]["status"] for n in ("pi", "opencode", "hermes")} == {"unknown"}          # не проверено, но можно
    assert ex["claude"]["status"] == "available" and ex["claude"]["vars"]["n"] == 5
    assert {pr[n]["status"] for n in ("claude", "openrouter", "zai", "deepseek", "fcc")} == {"available"}
    assert pr["gigachat"]["status"] == pr["yandexgpt"]["status"] == "blocked_by_policy"   # только Россия
    assert pr["nvidia"]["status"] == "not_connected" and pr["nvidia"]["action"]["do"] == "pick_or"


# ---------- поставщики ----------
def test_claude_subscription_states(monkeypatch):
    assert by(reg(setup={"claude": {"installed": False}, "at": 1}))["claude"]["status"] == "not_connected"
    x = by(reg(setup={"claude": {"installed": True}, "auth": {"logged_in": False}, "at": 1}))["claude"]
    assert (x["status"], x["action"]["do"]) == ("needs_auth", "login")
    assert by(reg(setup={"claude": {"installed": True}, "auth": {"logged_in": None}, "at": 1}))["claude"]["status"] \
        == "unknown"                                                  # не удалось проверить — не «доступен»
    monkeypatch.setattr(executors, "_subs", types.SimpleNamespace(claude_access=lambda: {
        "state": "closed", "at": NOW - 60, "url": "https://claude.ai/settings/billing"}))
    x = by(reg())["claude"]
    assert (x["status"], x["why"], x["source"]) == ("limit_exhausted", "sub_closed", "journal")
    assert x["action"] == {"do": "pay", "text": "Оплатить подписку", "url": "https://claude.ai/settings/billing",
                           "cmd": "", "target": ""}


def test_claude_week_limit_from_statusline(monkeypatch):
    monkeypatch.setattr(executors.ctxsnap, "limits", lambda now=None: {
        "limits": {"seven_day": {"used": 100, "resets_at": NOW + 86400}}, "at": NOW - 5})
    x = by(reg())["claude"]
    assert (x["status"], x["why"], x["action"]["do"]) == ("limit_exhausted", "limit", "wait")
    assert x["vars"]["when"] and x["vars"]["when"] in x["reason"]


def test_claude_for_member_is_not_checked():
    x = by(reg(owner=False))["claude"]
    assert (x["status"], x["why"]) == ("unknown", "member_login")


def test_key_providers_no_key_balance_and_selftest(tmp_path):
    t = NOW - 3600
    r = reg(keys={"zai": "k", "deepseek": "k"}, state={"no_balance": {"deepseek": NOW - 60}},
            tests={"zai": {"t": t, "error": "API Error: 401 authentication_error"}}, tmp=tmp_path)
    pr = by(r)
    assert (pr["openrouter"]["status"], pr["openrouter"]["action"]["do"]) == ("not_connected", "key")
    assert pr["openrouter"]["action"]["url"] == "https://openrouter.ai/settings/keys"
    assert (pr["deepseek"]["status"], pr["deepseek"]["action"]["do"]) == ("limit_exhausted", "topup")
    assert (pr["zai"]["status"], pr["zai"]["why"], pr["zai"]["action"]["do"]) == ("needs_auth", "bad_key", "fix_key")


@pytest.mark.parametrize("error,status,why", [
    ("API Error: 429 Too Many Requests", "limit_exhausted", "rate"),
    ("API Error: 529 overloaded_error", "temporarily_unavailable", "server"),
    ("нет ответа за 240 с — connection error", "connection_error", "net"),
    ("модель не вызвала инструмент", "connection_error", "check_failed"),
    ("", "available", "selftest_ok"),
])
def test_selftest_error_kinds(tmp_path, error, status, why):
    x = by(reg(tests={"openrouter": {"t": NOW - 60, "error": error}}, tmp=tmp_path))["openrouter"]
    assert (x["status"], x["why"], x["source"]) == (status, why, "selftest")


def test_selftest_before_key_change_does_not_count(tmp_path, monkeypatch):
    """Ключ сменили после проверки — её «прошло» и «ключ не подошёл» уже не про этот ключ: «не проверено»."""
    f = tmp_path / "secrets.json"
    f.write_text("{}")
    monkeypatch.setattr(providers, "secrets_file", lambda: f)
    t = NOW - 3600
    import os
    os.utime(f, (t + 60, t + 60))                                         # ключи записаны после проверки
    pr = by(reg(tests={"openrouter": {"t": t, "error": ""}, "zai": {"t": t, "error": "API Error: 401"}}, tmp=tmp_path))
    assert pr["openrouter"]["status"] == pr["zai"]["status"] == "unknown"
    os.utime(f, (t - 60, t - 60))                                         # ключи старше проверки — итог в силе
    pr = by(reg(tests={"openrouter": {"t": t, "error": ""}}, tmp=tmp_path))
    assert pr["openrouter"]["status"] == "available"


def test_old_or_missing_selftest_is_unknown_not_available(tmp_path):
    x = by(reg(tests={"openrouter": {"t": NOW - 5 * 86400, "error": ""}}, tmp=tmp_path))["openrouter"]
    assert (x["status"], x["why"], x["action"]["do"]) == ("unknown", "unverified_key", "selftest")
    assert by(reg())["zai"]["status"] == "unknown"                    # проверки нет вовсе


def test_fcc_service_states(monkeypatch):
    monkeypatch.setattr(models, "local_up", lambda p: False)
    assert by(reg())["fcc"]["status"] == "temporarily_unavailable"    # установлена, но не отвечает — видна, не скрыта
    monkeypatch.setattr(models, "local_token", lambda p: "")
    assert by(reg())["fcc"]["status"] == "not_connected"


def test_country_blocks_but_keeps_everything_visible():
    r = reg(countries=("RU",))
    pr, ex = by(r), by(r, "executors")
    assert {pr[n]["status"] for n in ("claude", "openrouter", "zai", "deepseek", "fcc")} == {"blocked_by_policy"}
    assert pr["gigachat"]["status"] == "not_connected"                # Россия: нужен ключ шлюза
    assert ex["codex"]["status"] == "blocked_by_policy" and ex["pi"]["status"] == "blocked_by_policy"
    assert len(r["providers"]) == 8 and len(r["executors"]) == 6      # ничего не спрятано


def test_member_gets_ask_owner_and_no_codex(world):
    r = reg(owner=False, keys={})
    ex = by(r, "executors")
    assert "codex" not in ex                                          # подписка владельца — не показываем
    assert by(r)["openrouter"]["action"]["do"] == "ask_owner"
    world["opencode"] = ""
    assert "opencode" not in by(reg(owner=False), "executors")        # не установлен — участнику не показываем
    assert by(reg(), "executors")["opencode"]["status"] == "not_connected"   # владельцу — с причиной


# ---------- исполнители ----------
def test_codex_login_cached_and_states():
    run = Run()
    ok, _ = executors.codex_login("/opt/bin/codex", NOW, run)
    assert ok is True and run.calls == 1
    executors._login["/opt/bin/codex"] = (NOW, True)
    assert executors.codex_login("/opt/bin/codex", NOW + 10) == (True, NOW)       # из кэша: процесс не запускаем
    assert by(reg(run=Run(code=1)), "executors")["codex"]["status"] == "needs_auth"
    x = by(reg(run=Run(code=1)), "executors")["codex"]
    assert x["action"]["cmd"] == "codex login --device-auth"
    assert by(reg(run=Run(boom=True)), "executors")["codex"]["status"] == "unknown"


def test_antigravity_without_adapter(world, tmp_path, monkeypatch):
    monkeypatch.delitem(harness.HARNESSES, "antigravity", raising=False)    # адаптера в пульте нет — запасной показ
    assert by(reg(), "executors")["antigravity"]["why"] == "adapter_wip"
    tok = tmp_path / "home" / executors.AGY_TOKEN
    tok.parent.mkdir(parents=True)
    tok.write_text("x")
    assert by(reg(), "executors")["antigravity"]["signed_in"] is True    # владельцу: вход в Google есть
    assert "signed_in" not in by(reg(owner=False), "executors")["antigravity"]   # остальным — не их дело
    world["antigravity"] = ""
    assert "antigravity" not in by(reg(), "executors")                # нет ни адаптера, ни программы — не показываем


@pytest.mark.parametrize("state,status", [("ready", "available"), ("login", "needs_auth"),
                                          ("quota", "limit_exhausted"), ("region", "blocked_by_policy"),
                                          ("unknown", "unknown"), ("что-то новое", "unknown")])
def test_antigravity_with_adapter_uses_its_status(monkeypatch, state, status):
    """Когда адаптер Antigravity (PR #610) в main: состояние — из его кэша, класс данных — его (только открытые)."""
    monkeypatch.setitem(harness.HARNESSES, "antigravity", types.SimpleNamespace(COUNTRY_AS="openrouter"))
    seen = []
    fake = types.SimpleNamespace(executor_status=lambda binary=None, model="": seen.append(binary) or {
        "state": state, "line": "Antigravity: " + state, "action": "Войдите: agy" if state == "login" else "",
        "checked_at": NOW - 30, "data_class": "PUBLIC", "data_note": "личный аккаунт Google"})
    monkeypatch.setattr(executors, "_agy", fake)
    x = by(reg(), "executors")["antigravity"]
    assert x["status"] == status and x["source"] == "adapter" and x["reason"] == "Antigravity: " + state
    assert seen == ["/opt/bin/antigravity"]                              # программа — та, что нашёл реестр
    assert x["policy"]["class"] == "PUBLIC"
    assert (x["action"] or {}).get("do") == ("info" if state == "login" else None)
    m = by(reg(owner=False), "executors")["antigravity"]
    assert (m["status"], m["why"]) == ("unknown", "own_login")         # вход у каждого свой — не владельцу не судим


AGY_USAGE = Path(__file__).parent / "fixtures" / "agy" / "usage.json"


def agy_run(err="", fraction=None, third=None):
    """``subprocess.run`` вместо настоящего ``agy``: версия и квота (как в tests/test_antigravity.py). ``fraction`` —
    остаток квоты Gemini (если ``third`` не задан — у всех групп), ``third`` — Claude и GPT."""
    def usage():
        d = json.loads(AGY_USAGE.read_text(encoding="utf-8"))
        if fraction is not None:
            for i, g in enumerate(d["command"]["data"]["groups"]):
                for b in g["buckets"]:
                    left = third if (i == 1 and third is not None) else fraction
                    b["remaining_fraction"], b["reset_time"] = left, "2026-12-14T22:24:02Z"
        return json.dumps(d)

    def run(argv, **kw):
        out, code, e = "", 0, ""
        if argv[1:] == ["--version"]:
            out = "1.5.26\n"
        elif argv[1:] == ["usage", "--json"]:
            out, code, e = ("", 1, err) if err else (usage(), 0, "")
        return types.SimpleNamespace(stdout=out, stderr=e, returncode=code)
    return run


@pytest.mark.parametrize("kw,state,status,why", [
    ({}, "ready", "available", "logged_in"),
    ({"err": "Error: Please sign in to view account usage."}, "login", "needs_auth", "no_login"),
    ({"err": "not eligible: Antigravity is not available in your location"}, "region", "blocked_by_policy",
     "country"),
    ({"fraction": 0.0}, "quota", "limit_exhausted", "quota")])
def test_antigravity_registry_takes_status_from_agy_journal(world, tmp_path, monkeypatch, kw, state, status, why):
    """Сшивка #609 + #610: реестр читает настоящий ``agy_journal.executor_status`` (его кэш), а не заглушку
    «адаптер в работе». Кэш греем сами (``wait=True``): в запросе панели agy не запускается — это проверяет
    tests/test_antigravity.py (``test_status_first_call_does_not_wait_for_agy``)."""
    b = tmp_path / "bin" / "agy"
    b.parent.mkdir()
    b.write_text("#!/bin/sh\n")
    b.chmod(0o755)
    world["antigravity"] = str(b)
    agy_journal.forget_status()
    agy_journal._versions.clear()
    monkeypatch.setattr(executors, "_agy", agy_journal)
    assert isinstance(harness.HARNESSES["antigravity"], harness.Antigravity)   # адаптер есть — заглушки нет
    try:
        assert agy_journal.executor_status(binary=str(b), run=agy_run(**kw), wait=True)["state"] == state
        x = by(reg(), "executors")["antigravity"]
        assert (x["status"], x["why"], x["source"]) == (status, why, "adapter")
        assert x["reason"] == agy_journal.executor_status(binary=str(b))["line"]      # текст — адаптера
        assert x["policy"]["class"] == "PUBLIC" and x["policy"]["source"] == "agy"    # личный Google — открытые данные
        assert x["checked_at"] > 0 and x["usable"] is (status == "available")
        assert bool(x["action"]) is (status != "available")                           # что сделать — текстом адаптера
        assert "antigravity" not in by(reg(owner=False), "executors")                 # участнику — по «да» владельца
        m = by(reg(owner=False, state={"agy_members": True}), "executors")["antigravity"]
        assert (m["status"], m["why"]) == ("unknown", "own_login")                    # открыли — его вход, не владельца
        assert "antigravity" not in by(reg(owner=False, state={"agy_members": True}, guest=True), "executors")
    finally:
        agy_journal.forget_status()


def test_antigravity_quota_is_checked_for_the_chosen_model(world, tmp_path, monkeypatch):
    """Квота — по группе выбранной модели (как карточка ``/api/agy``): Claude и GPT кончились, Gemini есть."""
    b = tmp_path / "bin" / "agy"
    b.parent.mkdir()
    b.write_text("#!/bin/sh\n")
    b.chmod(0o755)
    world["antigravity"] = str(b)
    agy_journal.forget_status()
    agy_journal._versions.clear()
    monkeypatch.setattr(executors, "_agy", agy_journal)
    try:
        agy_journal.executor_status(binary=str(b), run=agy_run(fraction=1.0, third=0.0), wait=True)
        assert by(reg(), "executors")["antigravity"]["status"] == "available"        # модель по умолчанию — Gemini
        mine = {"agy_prefs": {"owner": {"model": "claude-sonnet-5-5-low"}}}
        x = by(reg(state=mine), "executors")["antigravity"]
        assert (x["status"], x["why"]) == ("limit_exhausted", "quota")               # у Claude и GPT квоты нет
        card = agy_journal.executor_status(binary=str(b), model="claude-sonnet-5-5-low")
        assert x["reason"] == card["line"]                                           # реестр и карточка — одно и то же
    finally:
        agy_journal.forget_status()


def test_antigravity_hidden_from_members_and_guests_like_meta(world, monkeypatch):
    """Как ``/api/meta``: участнику — только после «да» владельца (``agy_members``), по фокус-ссылке — никогда."""
    assert "antigravity" in by(reg(), "executors")                                   # владельцу — всегда
    assert "antigravity" not in by(reg(owner=False), "executors")
    assert "antigravity" in by(reg(owner=False, state={"agy_members": True}), "executors")
    assert "antigravity" not in by(reg(owner=False, state={"agy_members": True}, guest=True), "executors")
    for n in ("pi", "opencode", "hermes"):                                           # прочие агенты — как раньше
        assert n in by(reg(owner=False, guest=True), "executors")


def test_selftest_failed_checks_without_error_are_not_available(tmp_path):
    """«Обзор» и экран проверки поставщиков (selftest.public) считают сбой, когда проверки не прошли, хотя текста ошибки
    нет; реестр не пишет «проверен» там, где «Обзор» — «не работает». Выбор не закрываем: сбой одной проверки (например,
    WebFetch) не должен выключать поставщика и из «Авто» — «Запасные» (fallback.py) переключают на него и так."""
    t = NOW - 3600
    ok = dict.fromkeys(("memory", "tools", "tool", "webfetch"), True)
    bad = {**ok, "tool": False}
    r = reg(tests={"openrouter": {"t": t, "error": "", "checks": ok}, "zai": {"t": t, "error": "", "checks": bad},
                   "deepseek": {"t": t, "error": ""}}, tmp=tmp_path)           # у DeepSeek checks нет — как прежде
    pr = by(r)
    assert pr["openrouter"]["status"] == "available" and pr["openrouter"]["why"] == "selftest_ok"
    assert (pr["zai"]["status"], pr["zai"]["why"]) == ("unknown", "check_failed")    # не «проверен»…
    assert pr["zai"]["usable"]                                                 # …но выбрать можно, «Авто» не меняется
    assert pr["deepseek"]["status"] == "available"


def test_claude_executor_follows_its_providers(monkeypatch):
    nologin = {"claude": {"installed": True}, "auth": {"logged_in": False}, "at": 1}
    r = reg(setup=nologin, keys={})
    pr = by(r)
    assert not any(pr[n]["usable"] for n in ("claude", "openrouter", "zai", "deepseek")) and pr["fcc"]["usable"]
    assert by(r, "executors")["claude"]["status"] == "available"      # остался FCC — Claude Code работает
    monkeypatch.setattr(models, "local_up", lambda p: False)
    x = by(reg(setup=nologin, keys={}), "executors")["claude"]
    assert (x["status"], x["why"]) == ("temporarily_unavailable", "no_provider")   # видно, а не спрятано
    assert by(reg(setup={"claude": {"installed": False}, "at": 1}), "executors")["claude"]["status"] == "not_connected"


def test_auto_follows_fallback_chain(monkeypatch):
    monkeypatch.setattr(executors, "_subs", types.SimpleNamespace(claude_access=lambda: {"state": "closed"}))
    a = reg(state={"fallback_chain": ["claude", "openrouter", "zai"]}, tests=None)["auto"]
    assert a["provider"] == "openrouter" and a["status"] == "unknown"   # ключ есть, но не проверен
    assert [x["id"] for x in a["skipped"]] == ["claude"] and a["skipped"][0]["status"] == "limit_exhausted"
    a = reg(state={"fallback_chain": ["claude"]})["auto"]
    assert a["provider"] == "" and a["usable"] is False                   # подписка закрыта, других в цепочке нет


# ---------- политика данных: файл штаба (datapolicy.py) ----------
def test_policy_file_optional(tmp_path, monkeypatch):
    f = tmp_path / "policy.json"
    f.write_text(json.dumps({"items": {"deepseek": {"class": "PUBLIC", "why": "учится на данных"},
                                       "fcc": {"class": "public", "blocked": True, "why": "бесплатные модели"},
                                       "claude": {"class": "CONFIDENTIAL"}, "zai": {"class": "SECRET"}}}))
    pr = by(reg(policy_file=str(f)))
    assert pr["deepseek"]["policy"] == {"class": "PUBLIC", "why": "учится на данных", "source": ""}
    assert pr["fcc"]["status"] == "blocked_by_policy" and pr["fcc"]["why"] == "policy"
    assert pr["claude"]["policy"]["class"] == "CONFIDENTIAL" and pr["zai"]["policy"]["class"] == "unknown"
    assert by(reg())["deepseek"]["policy"]["class"] == "unknown"        # файла нет — «не известно»
    (tmp_path / "bad.json").write_text("{")
    assert datapolicy.load(tmp_path / "bad.json") == {} and datapolicy.load(tmp_path / "nope.json") == {}
    f.write_text(json.dumps([{"id": "pi", "class": "INTERNAL"}]))
    assert datapolicy.load(f) == {"pi": {"class": "INTERNAL", "blocked": False, "why": "", "source": ""}}


def test_policy_broken_file_keeps_last_good_and_member_sees_only_class(tmp_path):
    """Файл политики испортили — закрытое не открывается (последняя разобранная); не владельцу — только класс."""
    import os
    f = tmp_path / "policy.json"
    f.write_text(json.dumps({"items": {"fcc": {"class": "PUBLIC", "blocked": True, "why": "внутреннее"}}}))
    assert datapolicy.blocked("fcc", datapolicy.load(f))
    f.write_text("{ битый")
    os.utime(f, (NOW, NOW))
    assert datapolicy.blocked("fcc", datapolicy.load(f))                  # не «ничего не закрыто»
    f.write_text(json.dumps({"items": {"fcc": {"class": "PUBLIC", "blocked": True, "why": "внутреннее",
                                               "source": "https://example.com/p"}}}))
    x = by(reg(owner=False, policy_file=str(f)))["fcc"]
    assert x["status"] == "blocked_by_policy" and x["policy"] == {"class": "PUBLIC", "why": "", "source": ""}
    assert by(reg(policy_file=str(f)))["fcc"]["policy"]["why"] == "внутреннее"   # владельцу — с причиной


def test_policy_blocked_is_enforced_not_only_shown(tmp_path, monkeypatch):
    """«Ограничен политикой» — по-настоящему: панель не запускает, запасные не выбирают (не только серая строка)."""
    f = tmp_path / "policy.json"
    f.write_text(json.dumps({"items": {"zai": {"blocked": True, "why": "клиентские данные"},
                                       "codex": {"blocked": True}}}))
    monkeypatch.setenv("GAS_PULT_PROVIDERS_POLICY", str(f))
    p = webapp.Panel(Config(token="1:T", owners=[1], region="NL"))
    p.people.accept(1)
    p.people.set_country(1, chosen="NL")
    with pytest.raises(ValueError, match="ограничен политикой данных: клиентские данные"):
        p.check("zai", 1)
    with pytest.raises(ValueError, match="ограничен политикой данных"):
        p.check("codex", 1)
    p.check("openrouter", 1)                                              # остальные — как раньше
    from gas_pult import fallback
    assert fallback.reason("zai", {"NL"}, {"zai": "k"}) == "ограничен политикой данных: клиентские данные"
    assert fallback.next_ok(["claude", "zai", "openrouter"], "claude",
                            lambda x: not fallback.reason(x, {"NL"}, {"zai": "k", "openrouter": "k"})) == "openrouter"
    assert by(reg(), "executors")["codex"]["status"] == "blocked_by_policy"


# ---------- страна Codex: причина «Codex не запускается» ----------
def test_codex_country_rule_is_openai_list():
    assert models.allowed("openai", {"NL"}) and models.allowed("openai", {"US", "DE"})
    assert not models.allowed("openai", {"RU"}) and not models.allowed("openai", {"CN"})
    assert not models.allowed("openai", set()) and not models.allowed("nope", {"NL"})
    assert harness.HARNESSES["codex"].COUNTRY_AS == "openai" and len(models.OPENAI) == 208


def test_panel_check_lets_codex_start_in_nl():
    p = webapp.Panel(Config(token="1:T", owners=[1], region="NL"))
    p.people.accept(1)
    p.people.set_country(1, chosen="NL")
    p.check("codex", 1)                                               # 08.12 на main: ValueError(DENY)
    p.people.set_country(1, chosen="RU")
    with pytest.raises(ValueError, match="недоступен в вашей стране"):
        p.check("codex", 1)


# ---------- словари и панель ----------
def test_dictionary_has_every_status_reason_action_and_source():
    srcs = set(re.findall(r'source="([a-z_]+)"', (Path(executors.__file__)).read_text(encoding="utf-8")))
    need = {*(f"ex.st.{s}" for s in executors.STATUSES), *(f"ex.why.{w}" for w in executors.REASONS),
            *(f"ex.do.{a}" for a in executors.ACTIONS), *(f"ex.source.{s}" for s in srcs)}
    assert need <= RU.keys() and need <= EN.keys(), need - RU.keys()
    js = (WEB / "js" / "executors.js").read_text(encoding="utf-8")
    used = set(re.findall(r'T\("(ex\.[a-z_.]+)"', js)) - {"ex.st.", "ex.why.", "ex.do.", "ex.source.", "ex.model."}
    assert used <= RU.keys(), used - RU.keys()


def test_core_delegates_choice_to_registry_part():
    s = (WEB / "index.html").read_text(encoding="utf-8")
    f = s[s.index("function pickProfile("):]
    f = f[:f.index("\n")]
    assert 'part("executors").then((m) => m.pick(go, exclude, opt))' in f
    assert "agents = exclude ? []" not in s                          # агенты больше не прячутся при смене поставщика
    js = (WEB / "js" / "executors.js").read_text(encoding="utf-8")
    assert 'api("/api/executors")' in js and "aria-expanded" in js and '"ex.auto"' in js
    assert 'pickProfile(draftPick, undefined, { all: true })' in (WEB / "js" / "picker.js").read_text(encoding="utf-8")


# ---------- API: права как у /api/meta ----------
@pytest.fixture
def server(monkeypatch):
    panel = webapp.Panel(Config(token="1:T", owners=[1], region="NL"))
    panel.people.add(2, "member", "Иван")
    panel.people.add(3, "viewer", "Анна")
    for uid in (1, 2, 3):
        panel.people.accept(uid)
        panel.people.set_country(uid, chosen="NL")
    panel._setup = (time.time(), {"claude": {"installed": True}, "auth": {"logged_in": True}})
    monkeypatch.setattr(panel, "setup_status", lambda fresh=False: panel._setup[1])
    monkeypatch.setattr(executors, "codex_login", lambda b, now=None, run=None: (True, NOW))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield panel, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def call(base, path, body=None, token=""):
    h = {"Cookie": f"{webauth.COOKIE}={token}" if token else ""}
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, h)
    try:
        r = urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        r = e
    return (r.status if hasattr(r, "status") else r.code), json.loads(r.read() or b"{}")


def test_api_rights_like_meta(server):
    panel, base = server
    st, d = call(base, "/api/executors", token=panel.auth.issue(1))
    assert st == 200 and [x["id"] for x in d["executors"]][:2] == ["claude", "codex"]
    assert {x["id"] for x in d["providers"]} >= {"claude", "openrouter", "zai", "deepseek", "nvidia"}
    assert by(d)["claude"]["status"] == "available"                  # вход владельца — из setup.status
    st, d = call(base, "/api/executors", token=panel.auth.issue(2))
    assert st == 200 and "codex" not in by(d, "executors")             # участнику — без подписки владельца
    assert by(d)["claude"]["why"] == "member_login"
    assert call(base, "/api/executors", token=panel.auth.issue(3))[0] == 200     # наблюдатель видит, не меняет
    assert call(base, "/api/executors")[0] == 401
    meta = call(base, "/api/meta", token=panel.auth.issue(1))[1]
    assert {"profiles", "agents"} <= set(meta)                         # /api/meta — как раньше


def test_api_space_tester_gets_empty_lists(server, monkeypatch):
    panel, base = server
    monkeypatch.setattr(type(panel), "space_info", lambda self, uid: {"slug": "demo", "title": "Демо"} if uid == 2
                        else None)
    st, d = call(base, "/api/executors", token=panel.auth.issue(2))
    assert st == 200 and d["executors"] == [] and d["providers"] == [] and d["auto"] is None   # как в /api/meta


@pytest.mark.skipif(not shutil.which("tmux"), reason="нужен tmux: запуск окна проверяет сервер tmux")
def test_api_project_session_starts_codex_for_owner_in_nl(server, monkeypatch, tmp_path):
    """Причина 08.12: «Новый чат» с Codex отвечал 400 «недоступен в вашей стране» — теперь доходит до запуска."""
    panel, base = server
    proj = tmp_path / "proj"
    proj.mkdir()
    pid = panel.projects.create(str(proj), "Проект")
    panel._proj = (0.0, {})
    seen = []
    monkeypatch.setattr(type(panel), "open_in", lambda self, path, profile, *a, **k: seen.append(profile) or
                        {"id": "@9", "sid": ""})
    st, d = call(base, "/api/project/session", {"id": pid, "profile": "codex"}, panel.auth.issue(1))
    assert st == 200 and seen == ["codex"], d


# ---------- в браузере: настоящий сервер, все места выбора (tests/e2e/executors_live.py) ----------
def test_e2e_executors_live():
    pytest.importorskip("playwright.sync_api")
    if not shutil.which("google-chrome") and not shutil.which("chrome"):
        pytest.skip("нет Chrome для Playwright")
    spec = importlib.util.spec_from_file_location("executors_live", Path(__file__).parent / "e2e" / "executors_live.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.run()


# ---------- фокус-ссылки: как /api/meta по ним ----------
class FocusWins:
    def __init__(self):
        self.w = {"@1": {"id": "@1", "name": "shop", "path": "/srv/shop", "cmd": "claude"},
                  "@2": {"id": "@2", "name": "demo-1", "path": "/srv/t/demo", "cmd": "claude", "space": "demo"}}

    def window(self, wid):
        return self.w.get(str(wid))

    def windows(self):
        return list(self.w.values())

    def set_focus(self, wid, rid):
        self.w[wid]["focus"] = rid

    def all_spaces(self):
        import contextlib
        return contextlib.nullcontext()

    def scope(self, slug):
        import contextlib
        return contextlib.nullcontext()


def test_focus_links_get_guest_view_and_space_gets_nothing(monkeypatch):
    p = webapp.Panel(Config(token="1:T", owners=[1], region="NL"))
    p.people.accept(1)
    p.people.set_country(1, chosen="NL")
    wins = FocusWins()
    monkeypatch.setattr(p, "tmux", wins)
    monkeypatch.setattr(p, "window", lambda wid: wins.window(wid))
    monkeypatch.setattr(executors, "codex_login", lambda b, now=None, run=None: (True, NOW))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        def link(wid):
            rec = p.focus.new(wins.window(wid), by=1)
            req = urllib.request.Request(base + "/api/focus/open", json.dumps({"token": rec["token"],
                                         "privacy": True}).encode(), {focus.HEADER: "1"})
            with urllib.request.urlopen(req) as r:
                return r.headers.get("Set-Cookie", "").split(";")[0]

        def get(cookie):
            req = urllib.request.Request(base + "/api/executors", None, {"Cookie": cookie, focus.HEADER: "1"})
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())

        p.pult.set_state(agy_members=True)                          # участникам Antigravity открыт, по ссылке — нет
        d = get(link("@1"))
        assert "antigravity" not in by(d, "executors") and "pi" in by(d, "executors")   # как /api/meta
        assert "codex" not in by(d, "executors") and by(d)["claude"]["why"] == "member_login"   # не вход владельца
        assert all(x["action"] is None or x["action"]["do"] in ("ask_owner", "wait", "new_chat")
                   for x in [*d["executors"], *d["providers"]])            # ключи и оплата — у владельца
        assert all("signed_in" not in x for x in d["executors"])
        d = get(link("@2"))
        assert d["executors"] == [] and d["providers"] == []               # окно пространства — как focus_meta
    finally:
        srv.shutdown()
