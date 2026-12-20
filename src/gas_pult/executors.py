"""Единый реестр исполнителей и поставщиков моделей (Linear GAS-79, шаг 7; владелец 08.12: «на компьютере в Telegram
видны только китайские поставщики… создай единый источник достоверной информации о поставщиках, моделях и
исполнителях»). Отдаётся ``GET /api/executors``; панель строит из него выбор «Исполнитель → Поставщик модели →
Модель → Авто (по политике)» и раздел «Подключения» → «ИИ-модели и агенты».

Два списка — раздельно:

- ``executors`` — исполнитель задачи, программа-агент на сервере: Claude Code, Codex, Antigravity, Pi, OpenCode,
  Hermes (``harness.py``);
- ``providers`` — поставщик модели для Claude Code (``models.PROFILES``): подписка Anthropic, OpenRouter, Z.ai,
  DeepSeek, бесплатно (FCC), GigaChat, YandexGPT; и NVIDIA — её модели пульт даёт только через OpenRouter и FCC.

У каждого — ``status`` (``STATUSES``), ``why`` (код причины: панель берёт текст из словаря ``ex.why.<код>``),
``reason`` (та же причина по-русски — боту и API), ``action`` (как восстановить: ``do`` — шаг панели, ``url``,
``cmd`` — команда в терминале сервера), ``source`` и ``checked_at`` (откуда статус и когда проверен), ``policy``
(класс данных). Неизвестное — ``unknown`` («Не проверено»), а не «доступен». Установленное не прячем: недоступное
остаётся в списке с причиной и способом включить.

Источники — только то, что пульт уже знает, без новых запросов в сеть: программа на сервере (``harness``), вход Claude
Code (``setup.status``, кэш панели 20 с), вход Codex (``codex login status`` — не чаще раза в ``LOGIN_TTL``), файл
входа Antigravity (только «есть ли», не читаем), подписка Claude (ошибка ``oauth_org_not_allowed`` в журналах —
``subscriptions.claude_access``, если модуль есть), лимиты подписки (``ctxsnap.limits``), ключи (``providers``),
баланс (``balance.marked``), суточная самопроверка (``selftest``), служба FCC (порт), страна (``models.allowed``),
политика данных (файл штаба, ``datapolicy.py``).

«Доступен» — проверено то, без чего не запустить: вход (Claude, Codex), ключ и свежая суточная проверка ответа
(поставщики по ключу), служба на сервере (FCC). Что не проверить — «не проверено». Политика данных — файл штаба
(``datapolicy.py``): класс данных и «закрыт совсем».
"""

from __future__ import annotations

import contextlib
import os
import shutil
import threading
import time
from pathlib import Path

from gas_pult import (
    balance,
    codex_journal,
    ctxsnap,
    datapolicy,
    fallback,
    gate,
    harness,
    models,
    providers,
    selftest,
    setup,
)

try:                                    # экран «Подписки и лимиты» (PR #607): нет модуля — подписку не проверяем
    from gas_pult import subscriptions as _subs
except ImportError:                     # pragma: no cover — зависит от того, что уже на main
    _subs = None
try:                                    # адаптер Antigravity (PR #610): его состояние — из его кэша (executor_status)
    from gas_pult import agy_journal as _agy
except ImportError:                     # pragma: no cover — зависит от того, что уже на main
    _agy = None
# executor_status() адаптера → статус реестра (соответствие — из его описания) и код причины для словаря
AGY_STATES = {"ready": ("available", "logged_in"), "login": ("needs_auth", "no_login"),
              "quota": ("limit_exhausted", "quota"), "region": ("blocked_by_policy", "country"),
              "not_installed": ("not_connected", "not_installed"), "unknown": ("unknown", "login_unknown")}

STATUSES = ("available", "not_connected", "needs_auth", "limit_exhausted", "temporarily_unavailable",
            "connection_error", "blocked_by_policy", "unknown")
USABLE = ("available", "unknown")       # можно выбрать: «не проверено» — попробовать можно, панель предупредит
CLASSES = datapolicy.CLASSES
FRESH = 2 * selftest.DAY                 # самопроверка старше — не в счёт: ключ мог смениться
LOGIN_TTL = 600                          # с: «codex login status» — не на каждый запрос
TTL = 30                                 # с: столько панель держит ответ у себя (поле ``ttl``)
EXECUTORS = ("claude", "codex", "antigravity", "pi", "opencode", "hermes")
TITLES = {"claude": "Claude Code", "codex": "Codex", "antigravity": "Google Antigravity", "pi": "Pi",
          "opencode": "OpenCode", "hermes": "Hermes"}
VENDOR = {"claude": "", "codex": "OpenAI (подписка ChatGPT)", "antigravity": "Google (аккаунт Google)",
          "pi": "DeepSeek", "opencode": "", "hermes": ""}
AGY_BIN = "agy"
AGY_TOKEN = Path(".gemini") / "antigravity-cli" / "antigravity-oauth-token"   # только «есть ли», не читаем
CODEX_URL = "https://developers.openai.com/codex/cli"
CODEX_LOGIN = "codex login --device-auth"   # вход на сервере без браузера: код на странице OpenAI (codex login --help)
CLAUDE_BILLING = "https://claude.ai/settings/billing"
NVIDIA = {"id": "nvidia", "title": "NVIDIA", "short": "NVIDIA"}

# Причины: код → текст по-русски (в панели — словарь ``ex.why.<код>``, подстановки {name}, {when}, {n}).
REASONS = {
    "ready": "Установлен, всё готово",
    "providers": "Готовых поставщиков: {n}",
    "no_provider": "Нет доступного поставщика модели — откройте «Поставщик модели»",
    "not_installed": "Не установлен на сервере",
    "adapter_wip": "Установлен, подключение к пульту — в работе",
    "unverified": "Вход и модель — в настройках самой программы",
    "logged_in": "Вход выполнен",
    "no_login": "Нужен вход",
    "login_unknown": "Вход проверить не удалось",
    "member_login": "Вход в Claude у каждого свой — пульт его не проверяет",
    "own_login": "Вход у каждого свой — пульт его не проверяет",
    "sub_closed": "Подписка Claude не оплачена — Claude Code не может ей пользоваться",
    "limit": "Лимит подписки исчерпан до {when}",
    "quota": "Квота исчерпана",
    "no_key": "Нет ключа",
    "unverified_key": "Ключ есть, но давно не проверялся",
    "selftest_ok": "Проверен {when}",
    "no_balance": "Закончились деньги у поставщика",
    "bad_key": "Ключ не подошёл или нет оплаты",
    "rate": "Поставщик ответил: лимит запросов",
    "server": "Сбой у поставщика",
    "net": "Нет связи с поставщиком",
    "check_failed": "Последняя проверка не прошла",
    "no_gateway": "Не задан адрес шлюза",
    "service_up": "Служба на сервере работает",
    "service_down": "Служба на сервере не отвечает",
    "service_missing": "Служба на сервере не установлена",
    "via_openrouter": "Модели {name} — через OpenRouter и «Бесплатно»",
    "country": "Недоступен в вашей стране по условиям поставщика",
    "policy": "Ограничен политикой данных",
}
# Действия: код → текст по-русски (в панели — словарь ``ex.do.<код>``).
ACTIONS = {
    "key": "Добавить ключ", "fix_key": "Проверить ключ", "pay": "Оплатить подписку", "topup": "Пополнить счёт",
    "login": "Войти в Claude", "cmd": "Команда для терминала сервера", "install": "Как установить",
    "selftest": "Проверить сейчас", "gateway": "Указать адрес шлюза", "wait": "Подождать сброса лимита",
    "pick_or": "Выбрать модель NVIDIA в OpenRouter", "ask_owner": "Попросите владельца пульта",
    "new_chat": "Новый чат",
}


def _when(t: float | None) -> str:
    return time.strftime("%d.%m %H:%M", time.localtime(t)) if t else ""


def item(kind: str, iid: str, title: str, status: str, why: str, *, source: str, checked_at: float | None,
         action: dict | None = None, **extra) -> dict:
    """Одна строка реестра. ``extra`` — подстановки причины (``name``, ``when``, ``n``) и поля строки."""
    sub = {"name": title, **{k: extra.pop(k) for k in ("name", "when", "n") if k in extra}}
    reason = REASONS[why].format(name=sub["name"], when=sub.get("when", ""), n=sub.get("n", ""))
    return {"id": iid, "kind": kind, "title": title, "status": status, "usable": status in USABLE, "why": why,
            "vars": sub, "reason": reason, "action": action, "source": source,
            "checked_at": int(checked_at) if checked_at else None, **extra}


def act(do: str, url: str = "", cmd: str = "", target: str = "", owner: bool = True) -> dict:
    """Как восстановить. Участнику — «попросите владельца»: ключи, вход и оплата — у владельца пульта."""
    if not owner and do not in ("wait", "new_chat"):
        return {"do": "ask_owner", "text": ACTIONS["ask_owner"], "url": "", "cmd": "", "target": ""}
    return {"do": do, "text": ACTIONS[do], "url": url, "cmd": cmd, "target": target}


# ---------- вход Codex: не чаще раза в LOGIN_TTL ----------
_login: dict[str, tuple[float, bool | None]] = {}
_login_lock = threading.Lock()                  # одновременные запросы — один «codex login status», остальные ждут


def codex_login(binary: str, now: float | None = None, run=None) -> tuple[bool | None, float]:
    """(вошли ли, когда проверено): True / False (Codex ответил «не вошли») / None (проверить не удалось)."""
    now = time.time() if now is None else now
    with _login_lock:
        hit = _login.get(binary)
        if run is None and hit and now - hit[0] < LOGIN_TTL:
            return hit[1], hit[0]
        ok = codex_journal.login_check(binary, run)[0]
        _login[binary] = (now, ok)
        return ok, now


def binary(name: str) -> str:
    """Программа агента: адаптер пульта (``harness``) или — для агента без адаптера — PATH и ``~/.local/bin``."""
    h = harness.HARNESSES.get(name)
    if h is not None and hasattr(h, "binary"):
        return h.binary()
    if name == "antigravity":
        for p in (os.environ.get("GAS_PULT_AGY", ""), shutil.which(AGY_BIN) or "",
                  str(Path.home() / ".local/bin" / AGY_BIN)):
            if p and os.access(p, os.X_OK):
                return p
    return ""


# ---------- поставщики моделей ----------
def _models(p: dict, state: dict, names: list[str]) -> list[dict]:
    """Модели поставщика для выбора: у Claude — из настроек пульта (``models``), у остальных — основная и быстрая
    (``--model opus`` → основная, ``haiku`` → быстрая: так их задаёт профиль, ``models.env_of``)."""
    if p["id"] == "claude":
        return [{"id": m, "name": m, "role": ""} for m in names]
    main, fast = models.models_of(p, state)
    if p["id"] == "openrouter":
        return [{"id": m, "name": m, "role": "main" if m == main else "fast" if m == fast else ""}
                for m in dict.fromkeys((main, fast, *models.OPENROUTER_APPROVED))]
    out = [{"id": "opus", "name": main, "role": "main"}] if main else []
    if fast and fast != main:
        out.append({"id": "haiku", "name": fast, "role": "fast"})
    return out


def _selftest_status(r: dict | None, now: float, keys_at: float = 0) -> tuple[str, str, float | None] | None:
    """Итог самопроверки → (статус, причина, когда); старая, раньше смены ключей (``keys_at``) или нет — None."""
    if not r or not r.get("t") or now - float(r["t"]) > FRESH or float(r["t"]) + 1 < keys_at:   # t — целые секунды
        return None
    if not r.get("error"):
        ch = r.get("checks")         # проверки не прошли без текста ошибки — не «проверен» (как в «Обзоре»); выбрать
        if isinstance(ch, dict) and ch and not all(ch.get(c) for c in selftest.CHECKS):   # можно — «Запасные»
            return "unknown", "check_failed", float(r["t"])          # переключают на него, решает владелец
        return "available", "selftest_ok", float(r["t"])
    kind = fallback.classify_error(str(r["error"]))
    st = {"auth": ("needs_auth", "bad_key"), "rate": ("limit_exhausted", "rate"),
          "server": ("temporarily_unavailable", "server"), "timeout": ("connection_error", "net")}
    return (*st.get(kind, ("connection_error", "check_failed")), float(r["t"]))


_acc: dict = {"t": 0.0, "v": None}
ACC_TTL = 60                                     # с: хвосты журналов Claude Code — не чаще раза в минуту


def subscription(now: float) -> dict | None:
    """Доступ Claude Code к подписке (``subscriptions.claude_access``: хвосты журналов за 48 ч) — с кэшем на минуту;
    модуля нет или проверка упала — None."""
    if _subs is None:
        return None
    if now - _acc["t"] < ACC_TTL and _acc["v"] is not None:
        return _acc["v"]
    try:
        v = _subs.claude_access()
    except Exception:                            # чужой модуль: сбой проверки — не сбой реестра
        return None
    _acc.update(t=now, v=v)
    return v


def claude_provider(p: dict, *, countries, owner: bool, setup_st: dict | None, pol: dict, state: dict,
                    names: list[str], now: float) -> dict:
    """«Claude» — подписка Anthropic (или ключ сервера) в Claude Code владельца."""
    base = {"models": _models(p, state, names), "executor": "claude", "policy": datapolicy.of(pol, "claude"),
            "about": p.get("about", ""), "connectable": True}
    title = "Claude (подписка)"
    if not models.allowed("claude", countries):
        return item("provider", "claude", title, "blocked_by_policy", "country", source="country", checked_at=now,
                    **base)
    if pol.get("claude", {}).get("blocked"):
        return item("provider", "claude", title, "blocked_by_policy", "policy", source="policy", checked_at=now,
                    **base)
    if not owner or setup_st is None:
        return item("provider", "claude", title, "unknown", "member_login", source="none", checked_at=None, **base)
    at = float(setup_st.get("at") or now)
    if not (setup_st.get("claude") or {}).get("installed"):
        return item("provider", "claude", title, "not_connected", "not_installed", source="binary", checked_at=at,
                    action=act("install", url=setup.INSTALL_URL), **base)
    logged = (setup_st.get("auth") or {}).get("logged_in")
    if logged is False:
        return item("provider", "claude", title, "needs_auth", "no_login", source="login", checked_at=at,
                    action=act("login"), **base)
    acc = subscription(now)
    if acc and acc.get("state") == "closed":
        return item("provider", "claude", title, "limit_exhausted", "sub_closed", source="journal",
                    checked_at=acc.get("at") or now, action=act("pay", url=acc.get("url") or CLAUDE_BILLING), **base)
    lim = ctxsnap.limits(now=now) or {}
    full = [v for v in (lim.get("limits") or {}).values() if (v.get("used") or 0) >= 100 and v.get("resets_at")]
    if full:
        until = max(v["resets_at"] for v in full)
        return item("provider", "claude", title, "limit_exhausted", "limit", source="limits",
                    checked_at=lim.get("at") or now, action=act("wait"), when=_when(until), **base)
    if logged is True:
        return item("provider", "claude", title, "available", "logged_in", source="login", checked_at=at, **base)
    return item("provider", "claude", title, "unknown", "login_unknown", source="login", checked_at=at, **base)


def key_provider(p: dict, *, countries, owner: bool, keys: dict, pol: dict, state: dict, tests: dict,
                 now: float, keys_at: float = 0) -> dict:
    """Поставщик по ключу API (OpenRouter, Z.ai, DeepSeek) или через шлюз клиента (GigaChat, YandexGPT)."""
    pid = p["id"]
    base = {"models": _models(p, state, []), "executor": "claude", "policy": datapolicy.of(pol, pid),
            "about": p.get("about", ""), "key": bool(keys.get(p["key"])), "connectable": True,
            "billing_url": p.get("billing_url", ""), "key_url": p.get("key_url", "")}
    if not models.allowed(pid, countries):
        return item("provider", pid, p["title"], "blocked_by_policy", "country", source="country", checked_at=now,
                    **base)
    if pol.get(pid, {}).get("blocked"):
        return item("provider", pid, p["title"], "blocked_by_policy", "policy", source="policy", checked_at=now,
                    **base)
    if not keys.get(p["key"]):
        return item("provider", pid, p["title"], "not_connected", "no_key", source="key", checked_at=now,
                    action=act("key", url=p.get("key_url", ""), target=pid, owner=owner), **base)
    if p.get("gateway") and not models.base_url_of(p, state):
        return item("provider", pid, p["title"], "not_connected", "no_gateway", source="key", checked_at=now,
                    action=act("gateway", url=p.get("guide", ""), target=pid, owner=owner), **base)
    if pid in (marks := balance.marked(state, now)):
        return item("provider", pid, p["title"], "limit_exhausted", "no_balance", source="balance",
                    checked_at=marks[pid], action=act("topup", url=p.get("billing_url", ""), target=pid,
                                                      owner=owner), **base)
    if got := _selftest_status(tests.get(pid), now, keys_at):
        st, why, t = got
        do = {"bad_key": "fix_key", "rate": "wait", "server": "selftest", "net": "selftest",
              "check_failed": "selftest"}.get(why)
        a = act(do, url=p.get("key_url", "") if do == "fix_key" else "", target=pid, owner=owner) if do else None
        return item("provider", pid, p["title"], st, why, source="selftest", checked_at=t, action=a,
                    when=_when(t), **base)
    return item("provider", pid, p["title"], "unknown", "unverified_key", source="key", checked_at=now,
                action=act("selftest", owner=owner), **base)


def local_provider(p: dict, *, countries, owner: bool, pol: dict, state: dict, now: float) -> dict:
    """«Бесплатно (FCC)» — служба на этом сервере: есть ли её токен и слушает ли порт."""
    pid = p["id"]
    base = {"models": _models(p, state, []), "executor": "claude", "policy": datapolicy.of(pol, pid),
            "about": p.get("about", ""), "connectable": True}
    if not models.allowed(pid, countries):
        return item("provider", pid, p["title"], "blocked_by_policy", "country", source="country", checked_at=now,
                    **base)
    if pol.get(pid, {}).get("blocked"):
        return item("provider", pid, p["title"], "blocked_by_policy", "policy", source="policy", checked_at=now,
                    **base)
    if not models.local_token(p):
        return item("provider", pid, p["title"], "not_connected", "service_missing", source="service",
                    checked_at=now, **base)
    if not models.local_up(p):
        return item("provider", pid, p["title"], "temporarily_unavailable", "service_down", source="service",
                    checked_at=now, **base)
    return item("provider", pid, p["title"], "available", "service_up", source="service", checked_at=now, **base)


def nvidia_provider(*, owner: bool, keys: dict, pol: dict, now: float) -> dict:
    """NVIDIA: прямого профиля Claude Code нет (API NVIDIA не совместим с Anthropic) — модели NVIDIA работают через
    OpenRouter (``nvidia/…``) и FCC. Показываем, чтобы было видно, где они, а не прятать."""
    a = act("pick_or", target="openrouter", owner=owner) if keys.get("openrouter") else \
        act("key", url=models.BY_ID["openrouter"].get("key_url", ""), target="openrouter", owner=owner)
    return item("provider", "nvidia", NVIDIA["title"], "not_connected", "via_openrouter", source="catalog",
                checked_at=now, action=a, models=[], executor="claude", policy=datapolicy.of(pol, "nvidia"),
                about="", connectable=False)


def provider_list(*, countries, owner: bool, setup_st: dict | None, keys: dict, pol: dict, state: dict,
                  tests: dict, names: list[str], now: float, keys_at: float = 0) -> list[dict]:
    out = []
    for p in models.PROFILES:
        if p["id"] == "claude":
            out.append(claude_provider(p, countries=countries, owner=owner, setup_st=setup_st, pol=pol, state=state,
                                       names=names, now=now))
        elif p.get("local_token"):
            out.append(local_provider(p, countries=countries, owner=owner, pol=pol, state=state, now=now))
        else:
            out.append(key_provider(p, countries=countries, owner=owner, keys=keys, pol=pol, state=state, tests=tests,
                                    now=now, keys_at=keys_at))
    out.append(nvidia_provider(owner=owner, keys=keys, pol=pol, now=now))
    return out


# ---------- исполнители ----------
def agent(name: str, *, countries, owner: bool, pol: dict, state: dict, now: float, run=None,
          guest: bool = False, allow_agents: set[str] | list[str] | None = None) -> dict | None:
    """Исполнитель кроме Claude Code. None — не показывать: Codex — только владельцу (подписка личная); Antigravity
    без адаптера и без программы на сервере, по фокус-ссылке (``guest``) и участнику, пока владелец не открыл его
    («да» — ``agy_members``), как в ``/api/meta``; не установленный агент — участнику (ставит только владелец).
    ``allow_agents`` — агенты, явно разрешённые владельцем для конкретной фокус-ссылки."""
    h = harness.HARNESSES.get(name)
    allowed, owner_only = name in (allow_agents or ()), gate.has(name, "OWNER_ONLY")
    who = {} if owner else {"rec": {"agents": list(allow_agents or ())}} if guest else {"person": 0, "state": state}
    if gate.why(name, **who):
        return None
    b = binary(name)
    title = TITLES[name]
    model = getattr(h, "MODEL", "") if h else ""
    base = {"installed": bool(b), "owner_only": owner_only, "vendor": VENDOR.get(name, ""), "policy":
            datapolicy.of(pol, name), "models": [{"id": model, "name": model.split("/")[-1], "role": "main"}]
            if model else [], "pick_model": False}
    if name == "codex" and owner:
        hidden = set(state.get("codex_hidden") or [])
        cat = [m for m in codex_journal.catalog() if m["id"] not in hidden]
        # модель и усилие — в одном листе для всех (picker.js): уровни свои у каждой модели, по умолчанию — её
        base["models"] = ([{"id": m["id"], "name": m["name"], "role": "", "efforts": m["efforts"],
                            "effort": m["effort"]} for m in cat]
                          or [{"id": m, "name": m, "role": ""} for m in codex_journal.models() if m not in hidden])
        base["pick_model"] = bool(cat)
    if name == "antigravity" and owner and _agy is not None and hasattr(_agy, "models_cached"):
        base["efforts"] = list(_agy.cached_levels())                             # уровни усилия — у самой программы
        _agy.warm_reset(("owner",))                                       # открыли выбор — снова пробуем без паузы
        with contextlib.suppress(OSError, ValueError, RuntimeError):      # список — из кэша адаптера
            base["models"] = [{"id": m["id"], "name": m["name"], "role": "", "effort": m["effort"],
                               "efforts": m["efforts"], "variants": m["variants"]}
                              for m in _agy.families(_agy.models_cached().get("models") or [])]
            base["pick_model"] = bool(base["models"])
    if h is None:                                  # Antigravity: адаптера в пульте ещё нет
        if not b:
            return None
        extra = {"signed_in": (Path.home() / AGY_TOKEN).exists()} if owner else {}   # вход владельца — только ему
        return item("executor", name, title, "not_connected", "adapter_wip", source="adapter", checked_at=now,
                    **extra, **base)
    if not b:
        if not owner:
            return None
        a = act("install", url=CODEX_URL) if name == "codex" else None
        return item("executor", name, title, "not_connected", "not_installed", source="binary", checked_at=now,
                    action=a, **base)
    if not models.allowed(getattr(h, "COUNTRY_AS", name), countries):
        return item("executor", name, title, "blocked_by_policy", "country", source="country", checked_at=now,
                    **base)
    if pol.get(name, {}).get("blocked"):
        return item("executor", name, title, "blocked_by_policy", "policy", source="policy", checked_at=now, **base)
    if name == "codex":
        ok, at = codex_login(b, now, run)
        if ok is True:
            return item("executor", name, title, "available", "logged_in", source="login", checked_at=at, **base)
        if ok is False:
            return item("executor", name, title, "needs_auth", "no_login", source="login", checked_at=at,
                        action=act("cmd", cmd=CODEX_LOGIN), **base)
        return item("executor", name, title, "unknown", "login_unknown", source="login", checked_at=at, **base)
    if name == "antigravity":                      # адаптер есть: вход, квота, регион — у самого адаптера
        return antigravity(title, base, owner=owner, binary_path=b, pol=pol, now=now, state=state, allowed=allowed)
    return item("executor", name, title, "unknown", "unverified", source="binary", checked_at=now, **base)


def antigravity(title: str, base: dict, *, owner: bool, binary_path: str, pol: dict, now: float,
                state: dict | None = None, allowed: bool = False) -> dict:
    """Antigravity с адаптером: состояние — ``agy_journal.executor_status`` (кэш адаптера, сам ``agy`` в запросе не
    запускаем); нет такой функции — по файлу входа (только «есть ли»). Вход у каждого свой — не владельцу «не
    проверено». Класс данных — из адаптера (личный аккаунт Google: только открытые данные; при «полном доступе»,
    который включил владелец, — пометка «Полный доступ (решение владельца)»), если политика не задана."""
    if not owner:
        if allowed and (Path.home() / AGY_TOKEN).exists():
            return item("executor", "antigravity", title, "available", "logged_in", source="login", checked_at=now,
                        **base)
        return item("executor", "antigravity", title, "unknown", "own_login", source="none", checked_at=None, **base)
    st = None
    if _agy is not None and hasattr(_agy, "executor_status"):
        try:
            model = _agy.prefs(state, None)["model"] if hasattr(_agy, "prefs") else ""   # квота — по группе его модели
            full = hasattr(_agy, "full_allowed") and _agy.full_allowed(state)           # «полный доступ» владельца
            st = _agy.executor_status(binary=binary_path, model=model, **({"full": True} if full else {}))
        except Exception:                          # чужой модуль: сбой проверки — не сбой реестра
            st = None
    if st:
        status, why = AGY_STATES.get(str(st.get("state")), ("unknown", "login_unknown"))
        hint = str(st.get("action") or "") if status != "available" else ""   # что сделать — текстом адаптера
        x = item("executor", "antigravity", title, status, why, source="adapter",
                 checked_at=st.get("checked_at") or None,
                 action={"do": "info", "text": hint, "url": "", "cmd": "", "target": ""} if hint else None, **base)
        if st.get("line"):
            x["reason"] = str(st["line"])[:300]
        if "antigravity" not in pol and st.get("data_class") in CLASSES:
            x["policy"] = {"class": st["data_class"], "why": str(st.get("data_note") or "")[:200], "source": "agy"}
        return x
    if (Path.home() / AGY_TOKEN).exists():
        return item("executor", "antigravity", title, "available", "logged_in", source="login", checked_at=now, **base)
    return item("executor", "antigravity", title, "needs_auth", "no_login", source="login", checked_at=now, **base)


def claude_executor(provs: list[dict], *, setup_st: dict | None, owner: bool, pol: dict, now: float) -> dict:
    """Claude Code: установлен ли (у владельца — по ``setup.status``) и есть ли хоть один доступный поставщик."""
    base = {"installed": True, "owner_only": False, "vendor": "", "policy": datapolicy.of(pol, "claude"),
            "models": [], "pick_model": True}
    if owner and setup_st is not None and not (setup_st.get("claude") or {}).get("installed"):
        return item("executor", "claude", TITLES["claude"], "not_connected", "not_installed", source="binary",
                    checked_at=setup_st.get("at") or now, action=act("install", url=setup.INSTALL_URL),
                    **{**base, "installed": False})
    ok = [p for p in provs if p["status"] == "available"]
    if ok:
        return item("executor", "claude", TITLES["claude"], "available", "providers", source="providers",
                    checked_at=now, n=len(ok), **base)
    maybe = [p for p in provs if p["usable"]]
    if maybe:
        return item("executor", "claude", TITLES["claude"], "unknown", "providers", source="providers",
                    checked_at=now, n=len(maybe), **base)
    return item("executor", "claude", TITLES["claude"], "temporarily_unavailable", "no_provider", source="providers",
                checked_at=now, **base)


def space_registry(found: list[dict], now: float | None = None) -> dict:
    """Реестр для участника пространства: только то, что владелец дал его пространству (``space_models.choices``:
    Claude после входа, поставщики с ключом, Gemini) — выбор модели НОВОГО чата, как ``/api/space/models`` у открытого.
    Чужих поставщиков и исполнителей владельца здесь нет; «Авто» по политике нет — выбор внутри пространства."""
    now = time.time() if now is None else now
    pol = {"class": "", "why": "", "source": ""}
    base = {"policy": pol, "owner_only": False, "vendor": "", "installed": True}
    provs = [item("provider", p["id"], p["title"], "available", "service_up", source="space", checked_at=now,
                  executor="claude", policy=pol,
                  models=[{"id": m["alias"], "name": m["name"], "role": ""} for m in p["models"] if m["alias"]])
             for p in found if p["id"] != "antigravity"]
    execs = []
    if provs:
        execs.append(item("executor", "claude", TITLES["claude"], "available", "providers", source="space",
                          checked_at=now, n=len(provs), models=[], pick_model=True, **base))
    if any(p["id"] == "antigravity" for p in found):
        execs.append(item("executor", "antigravity", TITLES["antigravity"], "available", "providers", source="space",
                          checked_at=now, n=1, models=[], pick_model=False, **base))
    return {"executors": execs, "providers": provs, "auto": None, "statuses": list(STATUSES),
            "checked_at": int(now), "ttl": TTL, "policy": {"file": False, "classes": list(CLASSES)}}


# ---------- «Авто»: по умолчанию сначала подписки (Codex/GPT → Antigravity → Claude), затем API-поставщики ----------
SUBSCRIPTIONS = fallback.SUBSCRIPTIONS


def learns(x: dict) -> bool:
    """Только для открытых данных: поставщик читает запросы и учится на них (Antigravity под личным входом Google).
    Рабочий чат владельца сам туда не уходит — такую модель выбирает человек."""
    return (x.get("policy") or {}).get("class") == "PUBLIC"


def auto(provs: list[dict], state: dict, execs: list[dict] | None = None) -> dict:
    """Политика выбора: если задана явная ``fallback_chain`` — строго по ней; иначе по умолчанию сначала подписки
    (``codex`` → ``antigravity`` → ``claude``), и только после их отказа — API-поставщики (OpenRouter, Z.ai, …).
    Чат владельца в его режиме (``subs_first``, lab.py): подписка, которой можно пользоваться, — раньше любой платной
    модели; та, что учится на запросах (``learns``), сама не выбирается."""
    by = {p["id"]: p for p in provs}
    for x in execs or ():
        if x.get("id") in ("codex", "antigravity"):
            by[x["id"]] = x
    raw = (state or {}).get("fallback_chain")
    if raw is not None:
        chain = [x for x in raw if x in by]
        if not chain:
            chain = [x for x in fallback.chain_of(state) if x in by] or ["claude"]
        source = "fallback_chain"
    else:
        subs = [x for x in SUBSCRIPTIONS if x in by]
        apis = [p["id"] for p in provs if p["id"] not in SUBSCRIPTIONS and p.get("connectable")]
        chain = subs + apis or ["claude"]
        source = "subscriptions_first"
    parts = [chain]
    if (state or {}).get("subs_first"):
        chain = [x for x in chain if not learns(by[x])]
        parts = [[x for x in chain if x in SUBSCRIPTIONS], [x for x in chain if x not in SUBSCRIPTIONS]]
    pick = next((x for part in parts for ok in (lambda x: x["status"] == "available", lambda x: x["usable"])
                 for x in part if ok(by[x])), None)
    skipped = [{"id": x, "title": by[x]["title"], "status": by[x]["status"], "why": by[x]["why"]}
               for x in chain[:chain.index(pick) if pick else len(chain)]]
    picked_exec = pick if pick in ("codex", "antigravity") else "claude"
    return {"id": "auto", "executor": picked_exec, "provider": pick or "", "title": by[pick]["title"] if pick else "",
            "status": by[pick]["status"] if pick else "temporarily_unavailable", "usable": bool(pick),
            "chain": chain, "skipped": skipped, "source": source}


def narrow(reg: dict, may, subs=SUBSCRIPTIONS) -> dict:
    """Реестр тестового профиля (``lab.py``): только то, что ему открыто (``may(id)``). Состояние подписок — настоящее,
    как у владельца; подключать, входить и платить отсюда нельзя — это в настройках владельца. «Авто» — только из
    подписок ``subs``: платную модель за человека не выбираем."""
    def row(x: dict) -> dict:
        a = x.get("action")
        return {**x, "action": a if not a or a.get("do") == "wait" else act("ask_owner", owner=False),
                "policy": {"class": x["policy"]["class"], "why": "", "source": ""}}
    provs = [row(p) for p in reg["providers"] if may(p["id"])]
    execs = [row(x) for x in reg["executors"] if (provs if x["id"] == "claude" else may(x["id"]))]
    own = [p for p in provs if p["id"] in subs]
    pick = auto(own, {}, execs) if own or any(x["id"] in subs and x["id"] != "claude" for x in execs) else None
    return {**reg, "providers": provs, "executors": execs, "auto": pick}


# ---------- всё вместе ----------
def registry(*, state: dict, countries, owner: bool, setup_st: dict | None = None, data: Path | None = None,
             names: list[str] | None = None, keys: dict | None = None, now: float | None = None,
             policy_file: str = "", run=None, guest: bool = False,
             allow_agents: set[str] | list[str] | None = None, closed=frozenset()) -> dict:
    """Реестр для ``GET /api/executors``. ``owner`` — владелец пульта (не фокус-ссылка): ему — вход, лимиты, Codex,
    не установленные агенты и действия с ключами; участнику — только то, чем он может пользоваться; ``guest`` —
    человек по фокус-ссылке (агенту со своим входом Google по ссылке не быть). ``closed`` — профили и агенты, которые
    владелец человеку не открыл («Люди» → «Поставщики»): их в реестре нет, «Авто» их не берёт."""
    now = time.time() if now is None else now
    keys = providers.load_keys() if keys is None else keys
    pol = datapolicy.load(Path(policy_file) if policy_file else None)
    tests = (selftest.load(data).get("results") or {}) if data is not None else {}
    try:                                         # ключ сменили после проверки — её итог уже не про этот ключ
        keys_at = providers.secrets_file().stat().st_mtime
    except OSError:
        keys_at = 0
    provs = provider_list(countries=countries, owner=owner, setup_st=setup_st, keys=keys, pol=pol, state=state,
                          tests=tests, names=list(names or []), now=now, keys_at=keys_at)
    provs = [p for p in provs if p["id"] not in closed]
    execs = [claude_executor(provs, setup_st=setup_st, owner=owner, pol=pol, now=now)]
    for name in EXECUTORS[1:]:
        if name in closed:
            continue
        if (x := agent(name, countries=countries, owner=owner, pol=pol, state=state, now=now, run=run,
                       guest=guest, allow_agents=allow_agents)) is not None:
            execs.append(x)
    if not owner:                                # не владельцу — только класс данных: причины политики — штабу
        for x in (*execs, *provs):
            x["policy"] = {"class": x["policy"]["class"], "why": "", "source": ""}
    return {"executors": execs, "providers": provs, "auto": auto(provs, state, execs), "statuses": list(STATUSES),
            "checked_at": int(now), "ttl": TTL, "policy": {"file": bool(pol), "classes": list(CLASSES)}}
