"""Серверная проверка доступа к оплаченным моделям (fail-closed, без обхода по пустому uid или флагу).

Правила (владелец 14.12):
1. Отсутствие подтверждённой личности (``uid is None`` или невалидный ID) ВСЕГДА блокирует платный запуск.
   Исключение — только живая серверная запись действующей фокус-ссылки (``focus_rec``), прошедшая полную
   проверку прав именно этой ссылки (``verify_focus``). Булевых флагов «пропустить» нет.
2. Владелец определяется строго по подтверждённому ``uid in owners`` (не внешним булевым параметром).
3. Для не-владельца по умолчанию оплаченные подключения владельца **недоступны** (``paid_models = False``).
   Включать/выключать галочку «Разрешить использовать оплаченные модели» может **только владелец**
   (``POST /api/people/paid-models``, строго ``OWNER_ONLY``).
4. Личный Claude Max (``claude``) и личные подписки исполнителей (``codex``, ``antigravity``) **никогда**
   не передаются другому аккаунту, даже при включённой галочке.
5. Отдельная папка ``0700`` под общим пользователем ОС **не считается изоляцией**: запуск оплаченного агента
   для не-владельца требует пространства с отдельным пользователем Linux (``tenants.user_of(slug)``, отличным от
   текущего Linux-пользователя пульта) и проверяет дневной лимит расхода.
4а. Фаза теста (decisions/0014, ``test_phase``): участник пространства может запускать Claude (``""``,
   ``claude``) только на долгом входе подписки **этого** пространства (``config/claude/oauth-token``) и только
   при отдельном пользователе Linux; нет файла — прежний отказ. Флаг выключен — правило 4 как было.
6. После снятия галочки новые запуски и оживления (``new_in_space``, ``revive``, ``open_in``, ``restart``)
   блокируются немедленно.
"""

from __future__ import annotations

import os
import pwd

from gas_pult import focus, harness, people, tenants

SHARED_PAID_PROFILES = frozenset({"openrouter", "zai"})
PERSONAL_PROFILES = frozenset({"", "claude", "codex", "antigravity"})
FREE_LOCAL_PROFILES = frozenset({"fcc"})
DEFAULT_DAILY_USD = 1.0


def _parse_uid(uid) -> int | None:
    if isinstance(uid, bool) or uid is None:
        return None
    try:
        val = int(uid)
    except (TypeError, ValueError):
        return None
    return val if val != 0 else None


def _owner_set(owners) -> set[int]:
    out: set[int] = set()
    for x in owners or ():
        v = _parse_uid(x)
        if v is not None:
            out.add(v)
    return out


def current_os_user() -> str:
    """Текущий Linux-пользователь процесса пульта."""
    try:
        return pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        return str(os.geteuid())


def space_token(slug: str) -> bool:
    """Есть ли в пространстве свой долгий вход подписки (``config/claude/oauth-token``, #756). Файл не читаем."""
    try:
        return (tenants.paths(slug)["claude"] / tenants.OAUTH_FILE).exists()
    except (OSError, ValueError):
        return False


def verify_os_isolation(slug: str | None, *, os_user: str | None = None) -> str:
    """Проверяет, что пространство работает от отдельного пользователя Linux (не от пользователя пульта).

    Папка ``0700`` под тем же пользователем ОС не считается изоляцией. Возвращает имя Linux-пользователя
    пространства (``pult_t_<slug>``); иначе бросает ValueError.
    """
    if not slug:
        raise ValueError(
            "Запуск оплаченной модели для этого пользователя заблокирован: требуется отдельное пространство "
            "со своим пользователем Linux (tenants). Отдельная папка под общим пользователем ОС не изолирует процессы."
        )
    linux_user = tenants.user_of(slug)
    host_user = os_user if os_user is not None else current_os_user()
    if not linux_user or linux_user == host_user:
        raise ValueError(
            f"Запуск заблокирован: процесс пользователя не может работать от того же пользователя Linux ({host_user})."
        )
    return linux_user


def verify_focus(
    focus_rec: dict | None,
    profile: str,
    *,
    window_profile: str = "",
    tenant_slug: str | None = None,
) -> None:
    """Серверная проверка прав, явно выданных конкретной действующей фокус-ссылке.

    Не принимает никаких булевых флагов обхода: проверяет живую запись ``focus_rec`` (``Focus.live``),
    запрещает демо/протокол/режим только чтения, сверяет пространство ссылки. Какой агент открыт — решает ``gate.why``.
    """
    if not isinstance(focus_rec, dict) or not focus.Focus.live(focus_rec):
        raise ValueError("Фокус-ссылка недействительна или отозвана — запуск запрещён.")
    mode = focus_rec.get("mode")
    if mode in (focus.DEMO, focus.MEETING):
        raise ValueError("По демо-ссылке или протоколу встречи запуск платных моделей запрещён.")
    if mode == focus.SPACE and focus_rec.get("rights") == "read":
        raise ValueError("Эта ссылка выдана только на чтение — запуск моделей запрещён.")
    if tenant_slug and focus_rec.get("space") != tenant_slug:
        raise ValueError("Эта фокус-ссылка не даёт прав на запуск в указанном пространстве.")
    # Какой агент (Codex, Antigravity…) и какая модель открыты гостю, решает одно правило ``gate.why``: гостям по
    # ссылкам доступны все поставщики. Здесь — только что ссылка жива и что чат по ссылке не уводят на личный Claude Max
    # владельца. Тестовый профиль владельца (``only`` в записи, lab.py) открывает его подписки сознательно.
    if (profile or "claude").strip() == "claude" and window_profile and window_profile != "claude" \
            and focus_rec.get("only") is None:
        raise ValueError("По фокус-ссылке нельзя самостоятельно переключить чат на личный Claude Max владельца.")


def verify_launch(
    people_store,
    uid,
    owners,
    profile: str,
    *,
    focus_rec: dict | None = None,
    window_profile: str = "",
    tenant_slug: str | None = None,
    spent_usd: float = 0.0,
    require_os_isolation: bool = True,
    os_user: str | None = None,
    own_home: bool = False,
    test_phase: bool = False,
) -> None:
    """Fail-closed проверка запуска модели/сессии на сервере.

    - При ``focus_rec is not None`` проверяются ТОЛЬКО права, явно выданные этой живой фокус-ссылке.
    - Иначе требуется подтверждённая личность ``uid``. ``uid is None`` → немедленный отказ.
    - Подтверждённый владелец (``uid in owners``) проходит без ограничений.
    - Не-владелец:
      * должен существовать в ``people_store``, иметь активный срок доступа и роль не ``viewer``;
      * личный Claude Max (``claude``) и личные подписки (``codex``, ``antigravity``) запрещены всегда;
      * для оплаченных API-моделей требуется включённая владельцем галочка ``paid_models``, поставщик
        из ``SHARED_PAID_PROFILES`` (``openrouter``, ``zai``), соблюдение дневного лимита и отдельная
        ОС-изоляция (``tenant_slug`` → другой Linux-пользователь ``pult_t_<slug>``).
    """
    p = (profile or "claude").strip()

    if focus_rec is not None:
        verify_focus(focus_rec, p, window_profile=window_profile, tenant_slug=tenant_slug)
        return

    parsed = _parse_uid(uid)
    if parsed is None:
        raise ValueError("Личность пользователя не подтверждена — платный запуск заблокирован.")

    if parsed in _owner_set(owners):
        return

    if people_store is None:
        raise ValueError("Нет реестра пользователей — платный запуск заблокирован.")

    rec = next((x for x in people_store.list() if x.get("id") == parsed), None)
    if not rec:
        raise ValueError("Пользователь не найден в реестре пульта — запуск заблокирован.")
    if people.expired(rec):
        raise ValueError("Срок доступа этого пользователя истёк — запуск заблокирован.")
    if rec.get("role") == "viewer":
        raise ValueError("Наблюдатель не может запускать модели.")

    # Сотрудник (не изолированное пространство) запускает Claude Code со своей отдельной учёткой (ADR-0001:
    # CLAUDE_CONFIG_DIR=<data>/people/<uid>/claude) или Antigravity со своим входом Google (PER_USER) —
    # не использует ни личный Claude Max, ни API-ключи владельца.
    if own_home and p in ("", "claude", "antigravity") and not rec.get("tenant") and not tenant_slug:
        return

    if p in harness.JOURNAL_ONLY:          # Codex, Antigravity, Pi…: кому открыт агент — решает ``gate.why``
        return

    if p in PERSONAL_PROFILES:
        slug = tenant_slug or rec.get("tenant")
        if p in ("", "claude") and test_phase and slug and space_token(slug):
            if require_os_isolation:
                verify_os_isolation(slug, os_user=os_user)
            return
        if p in ("", "claude"):
            raise ValueError(
                "Личная подписка Claude Max используется только владельцем и не передаётся другому аккаунту. "
                "Используйте разрешённую API-модель (OpenRouter или Z.ai)."
            )
        raise ValueError(f"Личное подключение «{p}» не передаётся другому аккаунту.")

    if p in FREE_LOCAL_PROFILES:
        if require_os_isolation:
            verify_os_isolation(tenant_slug or rec.get("tenant"), os_user=os_user)
        return

    if not people_store.paid_models(parsed):
        raise ValueError(
            "Оплаченные модели владельца отключены для этого пользователя. Владелец может разрешить их "
            "галочкой «Разрешить использовать оплаченные модели» в карточке пользователя."
        )

    if p not in SHARED_PAID_PROFILES:
        raise ValueError(
            f"Поставщик «{p}» не разрешён для общего доступа пользователей. Разрешены: OpenRouter, Z.ai."
        )

    if require_os_isolation:
        slug = tenant_slug or rec.get("tenant")
        verify_os_isolation(slug, os_user=os_user)
        if rec.get("tenant") and tenant_slug and rec["tenant"] != tenant_slug:
            raise ValueError("Запуск в чужом пространстве запрещён.")

    limit = people_store.paid_limit(parsed)
    if limit <= 0 or spent_usd >= limit:
        raise ValueError(
            f"Исчерпан дневной лимит расхода для этого пользователя (${spent_usd:.2f} / ${limit:.2f}). "
            "Новые запуски заблокированы."
        )
