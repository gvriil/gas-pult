"""Кому какой агент — одно правило для панели, бота и фокус-ссылок (P0 17.12).

Раньше условие было переписано в семи местах, а «Сменить модель» по ссылке его не проверяла: гость без разрешения мог
запросом к серверу запустить Codex или Antigravity под входом владельца.

- Владелец — любой агент.
- Участник: Codex — нет (подписка владельца), Antigravity — если владелец открыл её участникам, со своим входом Google.
- Фокус-ссылка: Codex и Antigravity — если владелец открыл их этой ссылке (``agents`` в записи ссылки).

Страны и политика данных — отдельно (``Panel.check``, ``datapolicy``): они действуют и на владельца.
"""

from __future__ import annotations

from gas_pult import agy_journal, focus, harness

OWNER = "этот агент — только у владельца пульта"
LOGIN = "этот агент работает под своим входом Google — по ссылке он недоступен"
SEAT = "участникам не открыт: владелец включает его в «Поставщики» → Antigravity"


def has(agent: str, flag: str) -> bool:
    return bool(getattr(harness.HARNESSES.get(agent or ""), flag, False))


def vendor(profile: str) -> str:
    """Чьи правила стран: у агента — поставщика его модели (Codex — OpenAI), у поставщика — его собственные."""
    return harness.HARNESSES[profile].COUNTRY_AS if profile in harness.JOURNAL_ONLY else profile


def why(agent: str, *, person: int | None = None, rec: dict | None = None, state: dict | None = None) -> str:
    """Почему агент закрыт этому человеку; пусто — можно. ``rec`` — запись фокус-ссылки, ``person`` — участник; без
    обоих — владелец."""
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


def hidden(agent: str, rec: dict) -> bool:
    """Окно этого агента по ссылке не показываем: оно под аккаунтом Google владельца, а ссылке его не открывали."""
    return has(agent, "NO_GUEST") and agent not in focus.Focus.allowed_agents(rec)
