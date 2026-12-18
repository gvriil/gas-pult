"""Кому какой агент — одно правило для панели, бота и фокус-ссылок (P0 17.12).

Раньше условие было переписано в семи местах, а «Сменить модель» по ссылке его не проверяла: гость без разрешения мог
запросом к серверу запустить Codex или Antigravity под входом владельца.

- Владелец — любой агент.
- Участник: Codex — нет (подписка владельца), Antigravity — если владелец открыл её участникам, со своим входом Google.
- Фокус-ссылка: Codex и Antigravity — если владелец открыл их этой ссылке (``agents`` в записи ссылки).
- Ссылка тестового профиля владельца (``lab.py``, поле ``only``): ровно то, что открыто профилю, — агенты и поставщики.

Страны и политика данных — отдельно (``Panel.check``, ``datapolicy``): они действуют и на владельца.
"""

from __future__ import annotations

from gas_pult import agy_journal, focus, harness, lab

OWNER = "этот агент — только у владельца пульта"
LOGIN = "этот агент работает под своим входом Google — по ссылке он недоступен"
SEAT = "участникам не открыт: владелец включает его в «Поставщики» → Antigravity"
CLOSED = "Эта модель вам не открыта — выберите другую."
NOTHING = "Сейчас вам не открыта ни одна модель — обратитесь к тому, кто дал ссылку."


def has(agent: str, flag: str) -> bool:
    return bool(getattr(harness.HARNESSES.get(agent or ""), flag, False))


def vendor(profile: str) -> str:
    """Чьи правила стран: у агента — поставщика его модели (Codex — OpenAI), у поставщика — его собственные."""
    return harness.HARNESSES[profile].COUNTRY_AS if profile in harness.JOURNAL_ONLY else profile


def why(agent: str, *, person: int | None = None, rec: dict | None = None, state: dict | None = None) -> str:
    """Почему агент закрыт этому человеку; пусто — можно. ``rec`` — запись фокус-ссылки, ``person`` — участник; без
    обоих — владелец."""
    if rec is not None and rec.get("only") is not None:
        return _profile(agent, set(rec["only"]))
    if rec is not None:
        if agent in focus.Focus.allowed_agents(rec):
            return ""
        return OWNER if has(agent, "OWNER_ONLY") else LOGIN if has(agent, "NO_GUEST") else ""
    if person is None:
        return ""
    if has(agent, "OWNER_ONLY"):
        return OWNER
    if has(agent, "PER_USER") and not agy_journal.members_allowed(state):
        return f"{harness.HARNESSES[agent].title} {SEAT}"
    return ""


def _profile(what: str, have: set[str]) -> str:
    """Тестовый профиль: подписка — по имени, «Авто» (пусто) — есть из чего выбирать, остальные модели — «Другие
    модели». Pi, OpenCode и Hermes — нет: у них одна настройка подключений на всех, и это подключения владельца."""
    if not have & {*lab.SUBS, "more"}:
        return NOTHING
    if not what or what in lab.SUBS:
        return "" if not what or what in have else CLOSED
    return "" if "more" in have and what not in harness.JOURNAL_ONLY else CLOSED


def runs(w: dict) -> str:
    """Кто ведёт чат окна: агент или поставщик модели Claude Code."""
    name = harness.of(w).name
    return name if name in harness.JOURNAL_ONLY else w.get("profile") or w.get("mark") or "claude"


def shut(w: dict, links, cfg) -> bool:
    """Окно тестового профиля, модель которого ему уже закрыли. Сам пульт такой чат не поднимает и ответа в нём не
    просит: откроют или человек сменит модель — продолжится (приёмка 17.12)."""
    rec = lab.of(cfg).of_window(links, w) if (w or {}).get("focus") else None
    return bool(rec and why(runs(w), rec=rec))


def hidden(agent: str, rec: dict) -> bool:
    """Окно этого агента по ссылке не показываем: оно под аккаунтом Google владельца, а ссылке его не открывали. Чаты
    тестового профиля видны всегда — закрыли модель, переписка остаётся."""
    return has(agent, "NO_GUEST") and rec.get("only") is None and agent not in focus.Focus.allowed_agents(rec)
