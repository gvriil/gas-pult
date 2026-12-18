"""Маршруты области «Antigravity» (Linear GAS-79, шаг 5): карточка «Antigravity» и настройки вошедшего человека —
модель, усилие, перенос MCP без Google; владелец ещё открывает агента участникам (по умолчанию закрыт).
``agy`` — исполнитель задач в окне, а не поставщик API (``agy_journal``).

Ветки в таблицах «путь → функция» (``routes/__init__.py``): ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Права (``access.py``): GET — любой вошедший (видит только свой вход), POST — участник и выше. Гость
фокус-ссылки и тестировщик демо-пространства — отказ: у них нет своего входа Google, а аккаунт владельца им не отдаём.
Проверка ``agy`` (сеть, 1–2 с) идёт в фоне, запрос читает кэш (``agy_journal.executor_status``).

«Полный доступ» (решение владельца 08.12, ``agy_full``) — переключатель только владельца: не участникам, не по фокус-
и демо-ссылке, не по токену API; по умолчанию выключен; включается после подтверждения (``ack``) с честным текстом
(``agy_journal.FULL_CONFIRM``); каждая смена — в журнал подтверждений (``H.audit``, событие ``agy_full``).
"""

from gas_pult import agy_journal, focus


def agy_home_of(self):
    """(кто, папка Claude для входа Antigravity): владелец — (None, None): штатный ``~/.gemini``; участник — его папка
    рядом с входом ``agy`` (без создания: GET ничего не пишет на диск). Гость фокус-ссылки и тестировщик — отказ."""
    panel = self.panel
    kind, _, _ = self.who()
    if kind == "focus" or self.space():
        raise focus.Denied("Antigravity работает под своим входом Google — по ссылке он недоступен")
    person = self.person()
    if person is not None and not agy_journal.members_allowed(panel.pult.state()):
        raise focus.Denied("Antigravity участникам не открыт: его включает владелец пульта")
    return person, (panel.cfg.data / "people" / str(person) / "claude" if person is not None else None)


def agy_owner(self) -> bool:
    """Это сам владелец пульта в панели: не участник и не админ, не фокус-ссылка (у неё роль владельца, но решать за
    него она не вправе), не токен API, не тестировщик пространства."""
    kind, role, _ = self.who()
    return role == "owner" and kind not in ("focus", "apitoken") and not self.space()


def full_plan() -> dict:
    """Предпросмотр для владельца до включения: какие его серверы MCP получит агент при «полном доступе» и какие нет
    (и почему). Только имена и причины — настройки серверов, ключи и адреса наружу не идут."""
    keep, skip = agy_journal.mcp_plan(None, full=True)
    return {"keep": sorted(keep), "skip": {n: str(w)[:120] for n, w in sorted(skip.items())}}


def agy_info(self, q: dict):
    """GET /api/agy — «Antigravity»: установлен ли, вход, квота, версия, модели и настройки вошедшего (из кэша: проверка
    ``agy`` идёт в фоне, не в этом запросе); только открытые данные (PUBLIC)"""
    panel = self.panel
    person, home = agy_home_of(self)
    state = panel.pult.state()
    prefs = agy_journal.prefs(state, person)
    full = person is None and agy_owner(self) and agy_journal.full_allowed(state)       # участнику — всегда закрыто
    st = agy_journal.executor_status(home, model=prefs["model"], **({"full": True} if full else {}))
    ms = agy_journal.models_cached(home) if st["state"] in ("ready", "quota") else {"models": [], "checking": False}
    return {**st, "prefs": prefs, "models": ms["models"], "models_checking": ms["checking"],
            "efforts": list(agy_journal.EFFORTS), "mcp_allowed": list(agy_journal.ALLOWED_MCP),
            **({"members": agy_journal.members_allowed(state), "full": full, "full_label": agy_journal.FULL_LABEL,
                "full_confirm": agy_journal.FULL_CONFIRM, "full_plan": full_plan(),
                "auto": {**agy_journal.auto_mode(), "cmd": agy_journal.auto_fix(), "on": panel.cfg.auto_approve}}
               if person is None and agy_owner(self) else {})}


def agy_prefs_set(self, b: dict):
    """POST /api/agy/prefs — модель, усилие и перенос MCP (без Google) для новых окон Antigravity этого человека;
    владелец — ещё открыть агента участникам (``members``) и включить «полный доступ» (``full`` + ``ack``)"""
    panel = self.panel
    person, home = agy_home_of(self)
    if "full" in b and not agy_owner(self):                    # полный доступ решает только владелец, до любой проверки
        raise focus.Denied("полный доступ Antigravity включает только владелец пульта")
    model = str(b["model"]).strip() if "model" in b else None
    if model:
        known = [m["id"] for m in agy_journal.models_cached(home)["models"]]
        if not agy_journal.valid_model(model) or (known and model not in known):
            raise ValueError("такой модели у Antigravity нет")
    effort = str(b["effort"]).strip().lower() if "effort" in b else None
    if effort and effort not in agy_journal.EFFORTS:
        raise ValueError("усилие: " + ", ".join(agy_journal.EFFORTS))
    mcp = (b["mcp"] is True) if "mcp" in b else None
    full, cleaned = None, True
    if "full" in b:
        full = b["full"] is True
        if full and b.get("ack") is not True:                  # «да» — только с показанным текстом и явным согласием
            raise ValueError("Подтвердите включение: " + agy_journal.FULL_CONFIRM)
    if "members" in b:                                         # открыть Antigravity участникам — только владелец
        if person is not None:
            raise focus.Denied("это решает владелец пульта")
        panel.pult.set_state(agy_members=b["members"] is True)
    panel.pult.set_state(agy_prefs=agy_journal.set_prefs(panel.pult.state(), person, model, effort, mcp))
    if full is not None:
        if full != agy_journal.full_allowed(panel.pult.state()):
            panel.pult.set_state(agy_full=full)             # сначала флажок: запуск окна под замком увидит «выключено»
            self.audit("agy_full", "", on=full, ack=bool(full))      # кто, откуда и когда — как у других решений
        if not full:                        # выключили или повторили «выключить» — убираем Google из настроек agy
            try:
                agy_journal.sync_mcp(None, None, "", enabled=agy_journal.prefs(panel.pult.state(), None)["mcp"])
            except (OSError, ValueError):                   # флажок снят, а файл настроек agy не обновился
                cleaned = False
    state = panel.pult.state()
    return {"prefs": agy_journal.prefs(state, person),
            **({"members": agy_journal.members_allowed(state), "full": agy_journal.full_allowed(state),
                "cleaned": cleaned} if person is None else {})}


GET = {"/api/agy": agy_info}
POST = {"/api/agy/prefs": agy_prefs_set}
