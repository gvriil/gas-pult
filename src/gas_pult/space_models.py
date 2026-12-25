"""Модель чата в пространстве — для амбассадора (владелец 18.12: «уровень пользователя, расширенный по отношению к
тестировщику… доступно изменение модели в пространстве, к которому у него есть доступ»).

Из чего выбирать — только то, что владелец уже дал пространству:

- Claude — если владелец сам вошёл в Claude в пространстве (``claude_login``, ``pult-tenant login``) и Claude разрешён
  для его юрисдикции; модели — как у владельца (``Config.models``: opus, sonnet, haiku);
- поставщик с ключом API — если его файл настроек ``config/profiles/<id>.json`` (пишет ``pult-tenant key``) читает
  сам пользователь пространства. Пульт эту папку не читает (0700), поэтому проверяет её командой от имени
  пространства (``space_sessions.sh``). Модели: у OpenRouter — одобренные (``models.OPENROUTER_APPROVED``), у других —
  основная и быстрая из профиля.

Ключи, подписка владельца и его поставщики сюда не попадают: выбор — внутри пространства.
"""

from __future__ import annotations

import shlex

from gas_pult import agy_journal, models, space_sessions, tenants

AUTO = {"alias": "", "name": "Авто", "sub": "модель по умолчанию"}
# Усилие: у Claude Code — ``--effort`` (``auto`` — без флага), у Antigravity — ``--effort``; у поставщиков по ключу API
# (OpenRouter, Z.ai…) флаг ничего не меняет — не предлагаем. Группа — порядок в окне выбора: подписки, затем ключи API.
EFFORTS = {"claude": ["auto", "low", "medium", "high", "xhigh", "max"],
           "antigravity": [], "codex": []}    # у Gemini и Codex уровни свои: у программы и у каждой модели
SUBSCRIPTIONS = ("claude", "antigravity", "codex")
SUB = {"fable": "самая мощная, дороже", "opus": "самая сильная", "sonnet": "баланс скорости и качества",
       "haiku": "самая быстрая"}


def keys(slug: str) -> set[str]:
    """Профили с ключом API, файл настроек которых читает пользователь пространства."""
    t = tenants.load(slug) or {}
    ids = tenants.api_profiles(t.get("jurisdiction", ""))
    if not ids:
        return set()
    d = tenants.paths(slug)["config_profiles"]
    script = "; ".join(f"test -r {shlex.quote(str(d / f'{i}.json'))} && echo {i}" for i in ids) + "; true"
    return {x.strip() for x in space_sessions.sh(slug, script).splitlines()} & set(ids)


def _api_models(pid: str) -> list[dict]:
    if pid == "openrouter":
        return [AUTO, *({"alias": m, "name": m, "sub": ""} for m in models.OPENROUTER_APPROVED)]
    p = models.BY_ID[pid]
    out = [AUTO]
    for alias, name, sub in (("opus", p.get("main", ""), "основная"), ("haiku", p.get("fast", ""), "быстрая")):
        if name and all(x["name"] != name.removesuffix("[1m]") for x in out):
            out.append({"alias": alias, "name": name.removesuffix("[1m]"), "sub": sub})
    return out


def gemini_ready(slug: str) -> bool:
    """Gemini (Antigravity) в пространстве: общая копия ``agy`` есть и вход Google сделан (``space_agy``)."""
    from gas_pult import space_agy
    return space_agy.ready(slug)


def codex_ready(slug: str) -> bool:
    """Codex в пространстве: общая копия ``codex`` есть и вход сделан (``space_codex``)."""
    from gas_pult import space_codex
    return space_codex.ready(slug)


def choices(slug: str, claude_models, keys_of=keys, closed=frozenset(), gemini=None, codex=None) -> list[dict]:
    """Поставщики пространства и их модели: [{id, title, models: [{alias, name, sub}]}]. Пусто — выбрать нечего.
    ``closed`` — что человеку не открыто его «Поставщиками» («Люди», владелец 18.12): этого в списке нет."""
    t = tenants.load(slug)
    if not t:
        raise LookupError("пространства уже нет")
    j = t.get("jurisdiction", "")
    out = []
    if tenants.claude_ready(t) and (not j or models.allowed("claude", j)) and "claude" not in closed:
        out.append({"id": "claude", "title": "Claude", "group": "subscription", "efforts": EFFORTS["claude"],
                    # без «Авто»: продолженный разговор Claude Code остаётся на своей модели, и ``--model default`` его
                    # не переводит (проверено 18.12 в живом пространстве: /status — прежний Sonnet, «Default» — Opus)
                    "models": [{"alias": m, "name": m.capitalize(), "sub": SUB.get(m, "")} for m in claude_models]})
    have = keys_of(slug)
    for pid in tenants.api_profiles(j):
        if pid in have and pid not in closed:
            out.append({"id": pid, "title": models.BY_ID[pid]["title"], "group": "api", "efforts": [],
                        "models": _api_models(pid)})
    # Gemini — Google Antigravity от пользователя пространства (шаг 2, владелец 18.12); модель выбирает сама программа
    if "antigravity" not in closed and (gemini or gemini_ready)(slug):
        from gas_pult import space_agy
        agy_journal.warm_reset(("space", slug))                      # открыли лист — снова пробуем без паузы
        listed = [{"alias": m["id"], "name": m["name"], "sub": "", "effort": m["effort"], "efforts": m["efforts"],
                   "variants": m["variants"]} for m in agy_journal.families(space_agy.models(slug))]
        out.append({"id": "antigravity", "title": "Gemini", "group": "subscription",
                    "efforts": list(agy_journal.cached_levels()),
                    "models": listed or [{"alias": "", "name": "Авто", "sub": "модель по умолчанию Antigravity"}]})
    # Codex (OpenAI): свой вход ChatGPT в ``config/codex`` пространства (``space_codex``, 25.12)
    if "codex" not in closed and (codex or codex_ready)(slug):
        from gas_pult import space_codex
        cat = space_codex.catalog(slug)
        levels = list(dict.fromkeys(e for m in cat for e in m["efforts"]))
        out.append({"id": "codex", "title": "Codex", "group": "subscription", "efforts": levels,
                    "models": [{"alias": m["id"], "name": m["name"], "sub": "", "effort": m["effort"],
                                "efforts": m["efforts"]} for m in cat]
                    or [{"alias": "", "name": "Авто", "sub": "модель по умолчанию Codex"}]})
    out.sort(key=lambda p: p["group"] != "subscription")      # сначала подписки, затем ключи API (OpenRouter…)
    return out


def connectable(slug: str, keys_of=keys, closed=frozenset()) -> list[dict]:
    """Что человек в пространстве может подключить сам: поставщики с ключом API, которых у пространства ещё нет (и
    которых «Поставщики» не закрыли). Поля — только то, что нужно карточке подключения; ключей владельца здесь нет."""
    t = tenants.load(slug)
    if not t:
        return []
    have = keys_of(slug)
    out = []
    for pid in tenants.api_profiles(t.get("jurisdiction", "")):
        if pid in have or pid in closed:
            continue
        p = models.BY_ID[pid]
        out.append({k: p[k] for k in ("id", "title", "short", "about", "key_url", "hint", "guide") if k in p}
                   | {"needs_key": True, "key": None, "oauth": bool(p.get("oauth")), "gateway": bool(p.get("gateway"))})
    return sorted(out, key=lambda x: x["id"] != "openrouter")           # OpenRouter первым


def check_effort(found: list[dict], profile: str, effort: str) -> None:
    """Усилие — только то, что есть у этого поставщика (пусто — как было)."""
    if effort and effort not in next((p["efforts"] for p in found if p["id"] == profile), []):
        raise ValueError("такого усилия у этого поставщика нет — выберите из списка")


def check(found: list[dict], profile: str, model: str) -> None:
    """Выбор — только из ``choices``: поставщик пространства и его модель (или «Авто»)."""
    p = next((x for x in found if x["id"] == profile), None)
    if not p:
        raise ValueError("этого поставщика в пространстве нет — выберите из списка")
    if profile in ("antigravity", "codex") and not model:   # без выбора — первая модель списка (``command`` программы)
        return
    if all(model != m["alias"] and model not in (m.get("variants") or {}).values() for m in p["models"]):
        raise ValueError("этой модели у поставщика нет — выберите из списка")
