"""Маршруты области «Antigravity» (Linear GAS-79, шаг 5): карточка «Antigravity» и настройки вошедшего человека —
модель, усилие, перенос MCP без Google; владелец ещё открывает агента участникам (по умолчанию закрыт).
``agy`` — исполнитель задач в окне, а не поставщик API (``agy_journal``).

Ветки в таблицах «путь → функция» (``routes/__init__.py``): ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Права (``access.py``): GET — любой вошедший (видит только свой вход), POST — участник и выше. Гость
фокус-ссылки и тестировщик демо-пространства — отказ: у них нет своего входа Google, а аккаунт владельца им не отдаём.
Проверка ``agy`` (сеть, 1–2 с) идёт в фоне, запрос читает кэш (``agy_journal.executor_status``).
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


def agy_info(self, q: dict):
    """GET /api/agy — «Antigravity»: установлен ли, вход, квота, версия, модели и настройки вошедшего (из кэша: проверка
    ``agy`` идёт в фоне, не в этом запросе); только открытые данные (PUBLIC)"""
    panel = self.panel
    person, home = agy_home_of(self)
    prefs = agy_journal.prefs(panel.pult.state(), person)
    st = agy_journal.executor_status(home, model=prefs["model"])
    ms = agy_journal.models_cached(home) if st["state"] in ("ready", "quota") else {"models": [], "checking": False}
    return {**st, "prefs": prefs, "models": ms["models"], "models_checking": ms["checking"],
            "efforts": list(agy_journal.EFFORTS), "mcp_allowed": list(agy_journal.ALLOWED_MCP),
            **({"members": agy_journal.members_allowed(panel.pult.state())} if person is None else {})}


def agy_prefs_set(self, b: dict):
    """POST /api/agy/prefs — модель, усилие и перенос MCP (без Google) для новых окон Antigravity этого человека"""
    panel = self.panel
    person, home = agy_home_of(self)
    model = str(b["model"]).strip() if "model" in b else None
    if model:
        known = [m["id"] for m in agy_journal.models_cached(home)["models"]]
        if not agy_journal.valid_model(model) or (known and model not in known):
            raise ValueError("такой модели у Antigravity нет")
    effort = str(b["effort"]).strip().lower() if "effort" in b else None
    if effort and effort not in agy_journal.EFFORTS:
        raise ValueError("усилие: " + ", ".join(agy_journal.EFFORTS))
    mcp = (b["mcp"] is True) if "mcp" in b else None
    if "members" in b:                                         # открыть Antigravity участникам — только владелец
        if person is not None:
            raise focus.Denied("это решает владелец пульта")
        panel.pult.set_state(agy_members=b["members"] is True)
    panel.pult.set_state(agy_prefs=agy_journal.set_prefs(panel.pult.state(), person, model, effort, mcp))
    return {"prefs": agy_journal.prefs(panel.pult.state(), person),
            **({"members": agy_journal.members_allowed(panel.pult.state())} if person is None else {})}


GET = {"/api/agy": agy_info}
POST = {"/api/agy/prefs": agy_prefs_set}
