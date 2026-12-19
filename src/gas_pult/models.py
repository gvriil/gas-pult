"""Профили моделей: у какого поставщика работает сессия Claude Code.

Claude Code говорит с любым Anthropic-совместимым API: адрес — ``ANTHROPIC_BASE_URL``, ключ —
``ANTHROPIC_AUTH_TOKEN``, модели ролей — ``ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL`` (устаревший
``ANTHROPIC_SMALL_FAST_MODEL`` заменён на ``…HAIKU…``). Профиль — такой набор переменных.

Сессия профиля запускается ``claude --settings <config>/profiles/<id>.json``: ключ лежит в файле 0600 на сервере,
в командной строке и в tmux его нет. Профиль окна виден по аргументам процесса (``profile_of``), отдельно
не хранится. «Claude» — обычный запуск, как раньше (подписка или ключ сервера), без ``--settings``.

Значения по умолчанию — из документации поставщиков (октябрь 2026); названия моделей меняются, поэтому основную
и быструю модель можно поменять в панели (хранятся в ``state.json`` пульта, ключи — в ``secrets.json``).

Страны (ISO 3166-1, две буквы): у профиля ``regions`` — список разрешённых (allowlist) там, где у поставщика есть
официальный список, и ``blocked`` — запреты и санкционные страны. ``allowed(profile, countries)`` — разрешён, только
если разрешён для **каждой** страны набора (страны человека по трём признакам и страна сервера, ``country.py``);
пустой набор — не разрешено ничего (страна неизвестна). Подробно — ``docs/COMPLIANCE.md``.

Российские модели (GigaChat, YandexGPT) — профили со шлюзом (``gateway``): официального Anthropic-совместимого API
у Сбера и Яндекса нет (сверено 02.11.2026), поэтому адрес — не наш, а **шлюза клиента** (gpt2giga, LiteLLM), который
он разворачивает у себя в России со своим ключом поставщика. Адрес шлюза хранится в ``state.json``
(``model_profiles[id].base_url``), ключ шлюза — в ``secrets.json``. Без адреса профиль не запускается. Страны —
только RU. Подробно — ``docs/RU-MODELS.md``.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import socket
from itertools import pairwise
from pathlib import Path

from gas_pult import balance, base_mcp, datapolicy, google_guard, mcp, providers
from gas_pult.config import config_dir, write_private

# Санкционные страны: запрещены у всех поставщиков (Z.ai и DeepSeek запрещают санкционные регионы без перечня;
# Z.ai называет Иран, КНДР, Кубу и регионы Украины — их по коду страны не отличить, см. COMPLIANCE.md).
UNSUPPORTED = ("RU", "BY", "KP", "IR", "SY", "CU")
NOT_FOR_ANTHROPIC = (*UNSUPPORTED, "CN", "HK", "MO")      # Anthropic: Китая в списке поддерживаемых нет

# Anthropic — Supported Regions Policy, https://www.anthropic.com/supported-countries, сверено 01.11.2026
# (на странице 185 стран, «действует с 12.11.2026»). Одна страница для claude.ai, Claude Code и API. Страна не в
# списке — не поддерживается. Украина — кроме Крыма, Донецкой, Херсонской, Луганской и Запорожской областей
# (по коду страны их не отличить — см. COMPLIANCE.md).
_ANTHROPIC_LISTED = """
AL DZ AD AO AG AR AM AU AT AZ BS BH BD BB BE BZ BJ BT BO BA BW BR BN BG BF BI CV KH CM CA CF TD CL CO KM CG CD CR
CI HR CY CZ DK DJ DM DO EC EG SV GQ ER EE SZ ET FJ FI FR GA GM GE DE GH GR GD GT GN GW GY HT HN HU IS IN ID IQ IE
IL IT JM JP JO KZ KE KI KW KG LA LV LB LS LR LY LI LT LU MG MW MY MV ML MT MH MR MU MX FM MD MC MN ME MA MZ NA NR
NP NL NZ NI NE NG MK NO OM PK PW PS PA PG PY PE PH PL PT QA RO RW KN LC VC WS SM ST SA SN RS SC SL SG SK SI SO SB
ZA KR SS ES LK SD SR SE CH TW TJ TZ TH TL TG TO TT TN TR TM TV UG UA AE GB US UY UZ VU VA VN ZM ZW
"""
ANTHROPIC_LISTED = frozenset(_ANTHROPIC_LISTED.split())
# «Территории и зависимые территории страны из списка тоже поддерживаются (например, Пуэрто-Рико — США)».
TERRITORIES = {
    "US": "PR GU VI AS MP UM", "FR": "GF GP MQ RE YT PM BL MF NC PF WF TF", "NL": "AW CW SX BQ", "DK": "GL FO",
    "GB": "GI BM KY VG AI MS TC FK SH IO GS PN GG JE IM", "AU": "CX CC NF HM", "NZ": "CK NU TK", "NO": "SJ BV",
    "FI": "AX",
}
ANTHROPIC = ANTHROPIC_LISTED | {t for k, v in TERRITORIES.items() if k in ANTHROPIC_LISTED for t in v.split()}
DENY = "Этот сервис недоступен в вашей стране по условиям поставщика"
# OpenAI — https://developers.openai.com/api/docs/supported-countries, сверено 08.12.2026 (на странице даты нет; 208
# стран и территорий). Профиля Claude Code у OpenAI нет — список нужен агенту Codex (``harness.Codex.COUNTRY_AS``):
# без него ``allowed("openai")`` считал поставщика неизвестным, и Codex не запускался ни в одной стране (08.12, GAS-79).
_OPENAI_LISTED = """
AL DZ AF AX AD AO AG AR AM AW AU AT AZ BS BH BD BB BE BZ BM BJ BT BO BA BW BR BN BG BF BI CV KH CM CA KY CF TD CL CO
KM CG CD CR CI HR CY CZ DK DJ DM DO EC EG SV GQ ER EE SZ ET FO FJ FI FR GF PF TF GA GM GE DE GH GR GD GL GT GP GN GW
GY HT VA HN HU IS IN ID IQ IE IL IT JM JP JO KZ KE KI KW KG LA LV LB LS LR LY LI LT LU MG MW MY MV ML MT MH MQ MR MU
YT MX FM MD MC MN ME MA MZ MM NA NR NP NL NC NZ NI NE NG MK NO OM PK PW PS PA PG PY PE PH PL PT QA RE RO RW BL SH KN
LC MF PM VC WS SM ST SA SN RS SC SL SG SK SI SB SO ZA KR SS ES LK SR SE CH SD SJ TW TJ TZ TH TL TG TO TT TN TR TM TV
UG UA AE GB US UY UZ VU VN WF YE ZM ZW
"""
OPENAI = frozenset(_OPENAI_LISTED.split())
# Российские поставщики: GigaChat API — только российским юрлицам, ИП и физлицам (оферты developers.sber.ru), Yandex AI
# Studio — по договору Yandex Cloud; списков других стран у них нет — значит, только Россия (сверено 02.11.2026).
RU_ONLY = frozenset({"RU"})
GUIDE = "https://github.com/gvriil/gas-pult/blob/main/docs/RU-MODELS.md"
URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(?::\d{1,5})?(?:/[\w.~%/-]*)?$")

# Only benchmarked, explicitly selected model slugs; no aliases, variants or automatic routing.
OPENROUTER_FAST = "deepseek/deepseek-v4.1-flash"
OPENROUTER_APPROVED = (OPENROUTER_FAST, "minimax/minimax-m3.1-flash", "moonshotai/kimi-k2.7-code")


def check_model(profile: str, model: str) -> None:
    if profile == "openrouter" and model and model not in OPENROUTER_APPROVED:
        raise ValueError("Эта модель не разрешена для OpenRouter")


def safe_model(profile: str, model: str) -> str:
    """Ignore old saved OpenRouter choices, and foreign model names saved for a Claude chat."""
    if profile == "openrouter" and model not in OPENROUTER_APPROVED:
        return ""
    if profile in ("", "claude") and ("/" in model or model.startswith(("glm-", "deepseek"))):
        return ""                                    # подписка чужих имён не знает
    return model


PROFILES = [
    {"id": "claude", "title": "Claude", "short": "Claude",
     "about": "Anthropic — как сейчас: подписка или ключ сервера. Работают коннекторы claude.ai",
     "regions": ANTHROPIC, "blocked": NOT_FOR_ANTHROPIC},
    {"id": "openrouter", "title": "OpenRouter", "short": "OpenRouter", "key": "openrouter",
     "base_url": "https://openrouter.ai/api",
     "main": OPENROUTER_FAST, "fast": OPENROUTER_FAST,
     "key_url": "https://openrouter.ai/settings/keys", "billing_url": "https://openrouter.ai/settings/credits",
     "oauth": True,                              # вход в одно касание (openrouter.py)
     "about": "Только утверждённые модели, оплата по факту. По умолчанию — DeepSeek Flash",
     "hint": "Только модели из утверждённого списка OpenRouter.",
     # Каждый запрос — только тем, кто на данных не учится и их не хранит: поля ``provider`` в теле запроса
     # (openrouter.ai/docs/features/provider-routing; проверено 17.12 на всех утверждённых моделях). Раз это требует
     # каждый запрос, данные Google этому окну можно (правило владельца 17.11, ``base_mcp.learns_on_data``).
     "env": {"CLAUDE_CODE_EXTRA_BODY": '{"provider":{"data_collection":"deny","zdr":true}}', "GAS_GOOGLE_OK": "1"},
     # Существующая консервативная политика доступности по странам не меняется.
     "regions": ANTHROPIC, "blocked": NOT_FOR_ANTHROPIC},
    {"id": "zai", "title": "GLM (Z.ai)", "short": "GLM", "key": "zai",
     "base_url": "https://api.z.ai/api/anthropic", "main": "glm-5.3[1m]", "fast": "glm-5.3-flash[1m]",
     "long_context": True,                       # «[1m]» — по документации Z.ai
     "key_url": "https://z.ai/manage-apikey/apikey-list", "billing_url": "https://z.ai/manage-apikey/billing",
     "about": "GLM от Z.ai: длинный контекст, недорого. Картинки не понимает",
     # окно GLM-5.3 — 1M, ответ до 128K (docs.z.ai/guides/llm/glm-5.3); Z.ai советует сжимать на 1000000 — без запаса
     # на ответ, поэтому сжимаем раньше, как DeepSeek советует для своего окна 1M (CAPS ниже, docs/PROVIDERS.md)
     "env": {"API_TIMEOUT_MS": "3000000", "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "786432",
             "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
     "blocked": UNSUPPORTED},
    {"id": "deepseek", "title": "DeepSeek", "short": "DeepSeek", "key": "deepseek",
     "base_url": "https://api.deepseek.com/anthropic", "main": "deepseek-v4-pro[1m]", "fast": "deepseek-flash",
     "long_context": True,                       # «[1m]» — по документации DeepSeek
     "key_url": "https://platform.deepseek.com/api_keys", "billing_url": "https://platform.deepseek.com/top_up",
     "about": "DeepSeek V4: быстро и очень дёшево. Основная — V4 Pro, быстрая — Flash",
     "hint": "в документации DeepSeek основная по умолчанию — deepseek-flash[1m] (быстрее и дешевле)",
     "env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "786432"},
     "blocked": UNSUPPORTED},
    # Бесплатно: FCC (Free Claude Code, служба на этом сервере, 127.0.0.1:8082) — модели OpenRouter «:free». Ключ — не
    # ключ поставщика, а токен прокси FCC из файла (его пишет установщик FCC); ключ OpenRouter — у самой FCC.
    {"id": "fcc", "title": "Бесплатно (FCC)", "short": "Бесплатно", "local_token": "~/.config/fcc/proxy.token",
     "base_url": "http://127.0.0.1:8082", "main": "open_router/nvidia/nemotron-3.5-super-vl:free",
     "fast": "open_router/nvidia/nemotron-3.5-super-vl:free",
     "about": "Бесплатные модели OpenRouter через FCC на сервере. Данные уходят поставщику модели — не для клиентских "
              "данных и секретов",
     "hint": "модели — только с «:free» в имени (open_router/<id>:free); качество ниже платных",
     # окно бесплатных моделей Claude Code не знает и считает 1M — сжимаем рано, с запасом (128K)
     "env": {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "131072"},
     "regions": ANTHROPIC, "blocked": NOT_FOR_ANTHROPIC},
    # Через шлюз клиента: адрес и ключ шлюза, модели — имена, которые знает шлюз. Claude Code — без лишнего трафика
    # (телеметрия, обновления, отчёты об ошибках): из такой сессии запросы идут только в шлюз.
    {"id": "gigachat", "title": "GigaChat (через шлюз)", "short": "GigaChat", "key": "gigachat", "gateway": True,
     "main": "GigaChat-2-Max", "fast": "GigaChat-2-Lite", "key_url": GUIDE, "guide": GUIDE,
     "about": "Сбер, для России. Только через ваш шлюз, совместимый с Anthropic (gpt2giga или LiteLLM), в России",
     "hint": "имя модели — как его знает ваш шлюз. Инструменты (правка файлов, команды) зависят от модели — "
             "проверьте на своей задаче",
     "env": {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
     "regions": RU_ONLY},
    {"id": "yandexgpt", "title": "YandexGPT (через шлюз)", "short": "YandexGPT", "key": "yandexgpt", "gateway": True,
     "main": "yandexgpt", "fast": "yandexgpt-lite", "key_url": GUIDE, "guide": GUIDE,
     "about": "Yandex AI Studio, для России. Только через ваш шлюз, совместимый с Anthropic (LiteLLM), в России",
     "hint": "имя модели — как его знает ваш шлюз (model_name в его настройках). Инструменты зависят от модели — "
             "проверьте на своей задаче",
     "env": {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
     "regions": RU_ONLY},
]

# Что работает и что нет у поставщика в Claude Code (задача 38, docs/PROVIDERS.md). С чужим ключом
# (ANTHROPIC_AUTH_TOKEN) Claude Code выключает коннекторы claude.ai («claude.ai connectors are disabled because
# ANTHROPIC_API_KEY or another auth source is set») и то, что идёт через аккаунт claude.ai (уведомления на телефон,
# удалённый запуск, DesignSync). WebSearch — серверный инструмент Anthropic: у Z.ai молча пустой, DeepSeek его
# поддерживает сам (api-docs.deepseek.com/guides/anthropic_api). ``limits`` — не работает, ``unsure`` — зависит от
# модели или не проверено, ``works`` — работает. Тексты — в словарях панели (gap.*, work.*), названия — здесь
# (``NAMES``): латиницу в русский словарь не кладём.
NAMES = {"connectors": "claude.ai (Google Drive, Notion, Gmail, Claude Docs…)", "remote": "PushNotification, "
         "RemoteTrigger, DesignSync", "claude_md": "CLAUDE.md", "webfetch": "WebFetch", "websearch": "WebSearch"}
OUTSIDE = ["connectors", "remote"]                 # у всех, кроме Claude
CAPS = {
    "claude": {"limits": [], "unsure": [],
               "works": ["claude_md", "files", "mcp", "webfetch", "websearch", "connectors", "images"]},
    "openrouter": {"limits": OUTSIDE, "unsure": ["websearch"],
                   "works": ["claude_md", "files", "mcp", "webfetch", "images"]},
    "fcc": {"limits": [*OUTSIDE, "websearch"], "unsure": ["images"],           # бесплатные модели — по-разному
            "works": ["claude_md", "files", "mcp", "webfetch"]},
    "zai": {"limits": [*OUTSIDE, "websearch", "images"], "unsure": [],     # GLM-5.3 — только текст
            "works": ["claude_md", "files", "mcp", "webfetch"]},
    "deepseek": {"limits": [*OUTSIDE, "images"], "unsure": [],   # V4 Pro: картинка → «[Unsupported Image]»
                 "works": ["claude_md", "files", "mcp", "webfetch", "websearch"]},
    "gigachat": {"limits": [*OUTSIDE, "websearch"], "unsure": ["images", "tools"],
                 "works": ["claude_md", "files", "mcp", "webfetch"]},
    "yandexgpt": {"limits": [*OUTSIDE, "websearch"], "unsure": ["images", "tools"],
                  "works": ["claude_md", "files", "mcp", "webfetch"]},
}
# Замена тому, что не работает: MCP-серверы из «Интеграций» (mcp.PRESETS) — они не зависят от поставщика (ADR-0002).
ALT = {"connectors": ["notion", "drive"], "websearch": ["websearch"]}
for _p in PROFILES:
    _p.update(CAPS[_p["id"]])
BY_ID = {p["id"]: p for p in PROFILES}
# Страны агентов без профиля Claude Code (``harness.<агент>.COUNTRY_AS``): Codex — по списку OpenAI, санкционные —
# нельзя никогда
AGENT_RULES = {"openai": {"id": "openai", "regions": OPENAI, "blocked": UNSUPPORTED}}


# Цены поставщиков для расхода сессий (usage.py, задача 51), USD за 1 млн токенов: (ввод, вывод, чтение кэша).
# Claude Code чужих моделей не знает (``unrecognized_model``) и считает их по тарифам Anthropic — его цене не верим.
# Z.ai и DeepSeek счёта по запросу не дают — цена = токены × тариф, в панели и боте с пометкой «оценка». OpenRouter —
# фактическое списание по каждому ответу (openrouter.Billing), тариф здесь не нужен.
# Запись кэша — по цене ввода: Z.ai хранение кэша не берёт («Limited-time Free»), у DeepSeek запись кэша — это
# промах кэша (cache miss). Модель ищется по самому длинному совпадающему началу id: «glm-5.3-flashx» раньше «glm-5.3».
# Z.ai — https://docs.z.ai/guides/overview/pricing, сверено 07.11.2026.
# DeepSeek — https://api-docs.deepseek.com/quick_start/pricing, сверено 07.11.2026: цены часа пик (01:00–04:00 и
# 06:00–10:00 UTC, пн–пт), в остальное время — вдвое ниже (``OFF_PEAK``); китайские праздники (весь день не пик) не
# учитываем — в праздник оценка выше счёта. Старые имена deepseek-v4-flash, deepseek-chat… — по цене Flash.
PROVIDER_PRICES_CHECKED = "2026-11-07"
PROVIDER_PRICES_URL = {"zai": "https://docs.z.ai/guides/overview/pricing",
                       "deepseek": "https://api-docs.deepseek.com/quick_start/pricing"}
PROVIDER_PRICES: dict[str, dict[str, tuple[float, float, float]]] = {
    "zai": {
        "glm-5.3-flashx": (0.37, 1.25, 0.075), "glm-5.3-flash": (0.15, 0.50, 0.03), "glm-5.3": (1.4, 4.4, 0.26),
        "glm-5.2": (1.4, 4.4, 0.26), "glm-5.1": (1.4, 4.4, 0.26), "glm-5": (1.0, 3.2, 0.2),
        "glm-4.7-flashx": (0.07, 0.4, 0.01), "glm-4.7-flash": (0.0, 0.0, 0.0), "glm-4.7": (0.6, 2.2, 0.11),
        "glm-4.6": (0.6, 2.2, 0.11), "glm-4.5-flash": (0.0, 0.0, 0.0), "glm-4.5-airx": (1.1, 4.5, 0.22),
        "glm-4.5-air": (0.2, 1.1, 0.03), "glm-4.5-x": (2.2, 8.9, 0.45), "glm-4.5": (0.6, 2.2, 0.11),
    },
    "deepseek": {"deepseek-v4-pro": (1.32, 3.96, 0.044), "deepseek": (0.30, 1.20, 0.006)},   # «deepseek…» — Flash
}
DEEPSEEK_PEAK = ((1, 4), (6, 10))                 # часы UTC [с, до), понедельник–пятница
OFF_PEAK = 0.5


def provider_price(provider: str, model: str) -> tuple[float, float, float] | None:
    """Тариф модели поставщика (ввод, вывод, чтение кэша за 1 млн) или None — модели нет в таблице."""
    table = PROVIDER_PRICES.get(provider) or {}
    m = (model or "").strip().lower().removesuffix("[1m]")
    hit = max((k for k in table if m.startswith(k)), key=len, default=None)
    return table[hit] if hit else None


def peak(provider: str, ts: str) -> bool:
    """Час пик поставщика по времени ответа (ISO, UTC). Время неизвестно — считаем пиком (оценка не ниже счёта)."""
    if provider != "deepseek":
        return True
    from datetime import UTC, datetime
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return True
    return t.weekday() < 5 and any(a <= t.hour < b for a, b in DEEPSEEK_PEAK)


def estimate(provider: str, model: str, t: dict, ts: str = "") -> float | None:
    """Оценка цены ответа в USD: токены {in, out, cw, cr} × тариф поставщика; тарифа нет — None."""
    p = provider_price(provider, model)
    if p is None:
        return None
    inp, out, read = p
    x = 1.0 if peak(provider, ts) else OFF_PEAK
    return x * ((t.get("in", 0) + t.get("cw", 0)) * inp + t.get("out", 0) * out + t.get("cr", 0) * read) / 1e6


def gaps_of(p: dict) -> dict:
    """Для панели: что не работает (``limits``), под вопросом (``unsure``), работает (``works``) — [{id, names}] — и
    какими интеграциями заменить (``alt`` — id шаблонов «Подключений»)."""
    def items(ids):
        return [{"id": i, "names": NAMES.get(i, "")} for i in ids]
    missing = [*p.get("limits", ()), *p.get("unsure", ())]
    alt = list(dict.fromkeys(a for g in missing for a in ALT.get(g, ())))
    title = {x["id"]: x["title"] for x in mcp.PRESETS}
    return {"limits": items(p.get("limits", ())), "unsure": items(p.get("unsure", ())),
            "works": items(p.get("works", ())), "alt": alt, "alt_names": ", ".join(title[a] for a in alt)}


SETTINGS = re.compile(r"/profiles/([a-z0-9-]+)\.json$")
MODEL = re.compile(r"^[\w./:@~\[\]-]{1,120}$")


def countries_of(x) -> set[str]:
    """«NL», {"NL", "DE"}, «US/CA», "" → множество кодов стран."""
    if not x:
        return set()
    if isinstance(x, str):
        return {c for c in re.split(r"[/,\s]+", x.strip().upper()) if c}
    return {str(c).strip().upper() for c in x if c}


def allowed(profile: str, countries="") -> bool:
    """Разрешён ли поставщик для **каждой** страны набора (строка — одна страна). Неизвестный профиль или пустой
    набор (страна неизвестна) — нельзя. Есть ``regions`` — страна должна быть в нём; ``blocked`` — нельзя никогда.
    Кроме профилей — правила агентов без профиля (``AGENT_RULES``: «openai» у Codex)."""
    p = BY_ID.get(profile or "claude") or AGENT_RULES.get(profile)
    cs = countries_of(countries)
    if not p or not cs:
        return False
    return all(c not in p.get("blocked", ()) and (not p.get("regions") or c in p["regions"]) for c in cs)


def base_url_of(p: dict, state: dict | None) -> str:
    """Адрес API профиля: свой у поставщика или адрес шлюза клиента из панели (``gateway``); не задан — «»."""
    if p.get("gateway"):
        return str(((state or {}).get("model_profiles") or {}).get(p["id"], {}).get("base_url") or "")
    return p.get("base_url", "")


def local_token(p: dict) -> str:
    """Токен локальной службы (FCC) из файла; нет файла — «»."""
    try:
        return Path(os.path.expanduser(p["local_token"])).read_text(encoding="utf-8").strip()
    except (OSError, KeyError):
        return ""


def local_up(p: dict) -> bool:
    """Локальная служба профиля слушает свой порт (FCC не запущена — профиль не предлагаем)."""
    m = re.match(r"^https?://([\d.]+|localhost):(\d+)", p.get("base_url", ""))
    if not m:
        return False
    try:
        with socket.create_connection((m.group(1), int(m.group(2))), timeout=0.3):
            return True
    except OSError:
        return False


def no_gateway(p: dict) -> str:
    if p.get("local_token"):
        return f"{p['title']}: служба на сервере не запущена (127.0.0.1:8082) или нет её токена"
    return (f"не задан адрес шлюза {p['short']} — «Подключения» → «Модели» → {p['title']}. "
            f"Шлюз разворачиваете вы, в России: {p.get('guide', GUIDE)}")


def has_gateway(profile: str, state: dict | None) -> bool:
    """Есть ли куда слать запросы: у профиля со шлюзом — задан ли адрес; у остальных — всегда."""
    p = BY_ID.get(profile or "claude")
    if p and p.get("local_token"):                  # локальная служба: запущена и есть её токен
        return bool(local_token(p)) and local_up(p)
    return bool(p) and (not p.get("gateway") or bool(base_url_of(p, state)))


def has_key(profile: str, keys: dict | None = None) -> bool:
    """Есть ли чем запустить профиль: «Claude» — всегда (подписка или ключ сервера), остальным нужен ключ."""
    p = BY_ID.get(profile or "claude")
    if not p:
        return False
    if not p.get("key"):
        return True
    return bool((providers.load_keys() if keys is None else keys).get(p["key"]))


def profiles_dir() -> Path:
    return config_dir() / "profiles"


def models_of(p: dict, state: dict) -> tuple[str, str]:
    """Основная и быстрая модель профиля: ваш выбор из панели или значение по умолчанию."""
    own = (state.get("model_profiles") or {}).get(p["id"]) or {}
    main, fast = own.get("main") or p.get("main", ""), own.get("fast") or p.get("fast", "")
    if p["id"] == "openrouter":
        return safe_model(p["id"], main) or p["main"], safe_model(p["id"], fast) or p["fast"]
    if not p.get("long_context"):                # «[1m]» — режим 1M контекста Claude Code; кто его не знает — без него
        main, fast = main.removesuffix("[1m]"), fast.removesuffix("[1m]")
    return main, fast


def main_model(profile: str, state: dict) -> str:
    """Основная модель поставщика по настройкам пульта; у подписки Claude её выбирает сам Claude Code — ""."""
    p = BY_ID.get(profile)
    return models_of(p, state)[0] if p and p["id"] != "claude" else ""


CLAUDE_NAME = re.compile(r"^(?:claude-[^/]+|(?:opus|sonnet|haiku|fable)\b[^/]*)$", re.I)
OTHER_NAME = re.compile(r"/|^(?:glm|deepseek|kimi|minimax|qwen|gpt|gemini|gigachat|yandexgpt)", re.I)
OWN_NAME = {"openrouter": re.compile(r"/|^Anthropic: ", re.I), "zai": re.compile(r"^glm", re.I),
            "deepseek": re.compile(r"^deepseek[^/]*$", re.I)}


def fits(profile: str, model: str) -> bool:
    """Может ли модель с таким именем (id или подпись «Opus 5.5») работать у поставщика ``profile``. Имя могло
    остаться в разговоре от прежнего поставщика. Пустое имя — да: спорить не с чем."""
    if not model:
        return True
    if profile in ("", "claude"):
        return not OTHER_NAME.search(model)
    own = OWN_NAME.get(profile)
    return bool(own.search(model)) if own else not CLAUDE_NAME.match(model)


def provider_of(model: str) -> str:
    """У какого поставщика работает модель с таким именем из разговора; не понять — ""."""
    if CLAUDE_NAME.match(model or ""):
        return "claude"
    return next((p for p, own in OWN_NAME.items() if own.search(model)), "") if model else ""


def known(profile: str, model: str, state: dict) -> str:
    """Имя модели из разговора — каким его знает пульт (в журнале нет пометки «[1m]»). Claude Code свою модель
    вспоминает сам; незнакомое имя не передаём — ""."""
    p = BY_ID.get(profile)
    if not p or profile == "claude" or not model:
        return ""
    names = [*models_of(p, state), *(OPENROUTER_APPROVED if profile == "openrouter" else ())]
    return next((n for n in names if n and n.split("[")[0].lower() == model.split("[")[0].lower()), "")


def env_of(p: dict, key: str, state: dict) -> dict:
    main, fast = models_of(p, state)
    env = {"ANTHROPIC_BASE_URL": base_url_of(p, state), "ANTHROPIC_AUTH_TOKEN": key, "ANTHROPIC_API_KEY": ""}
    if main:
        env.update(ANTHROPIC_MODEL=main, ANTHROPIC_DEFAULT_OPUS_MODEL=main, ANTHROPIC_DEFAULT_SONNET_MODEL=main)
    if fast:
        env.update(ANTHROPIC_DEFAULT_HAIKU_MODEL=fast, CLAUDE_CODE_SUBAGENT_MODEL=fast)
    if main in WINDOWS:
        env[WINDOW_ENV] = str(WINDOWS[main])
    return {**env, **p.get("env", {}), base_mcp.PROFILE_KEY: p["id"]}   # метка профиля: Google закрыт по умолчанию


def with_home(cmd: str, home: Path | None) -> str:
    """Своя папка Claude Code человека (вход, MCP, журналы) — переменной перед командой; владелец (None) — как было."""
    return f"CLAUDE_CONFIG_DIR={shlex.quote(str(home))} {cmd}" if home else cmd


def google_blocked(profile: str, state: dict | None = None) -> str | None:
    """Почему окну профиля нельзя данные Google (правило одно — ``base_mcp.learns_on_data``); None — можно."""
    p = BY_ID.get(profile or "claude")
    if not p or p["id"] == "claude":
        return None
    return base_mcp.learns_on_data(env_of(p, "", state or {}))


def sees(profile: str) -> bool:
    """Видит ли модель картинки (``CAPS``); не проверено — считаем, что нет. Другой агент — решает он сам."""
    p = BY_ID.get(profile or "claude")
    return not p or "images" in p["works"]


# Свод правил для моделей слабее Opus — harness/profiles/_core-short.md (штаб); окна FCC получают его добавкой
PROFILE_OVERLAY = Path.home() / "projects/portfolio-hq/harness/profiles/_core-short.md"
OVERLAY_PROFILES = ("fcc",)


def overlay_flag(profile: str, src: Path | None = None) -> str:
    """``--append-system-prompt <текст>`` для профилей из ``OVERLAY_PROFILES``; нет файла — пусто (окно запустится)."""
    f = src or PROFILE_OVERLAY
    if profile not in OVERLAY_PROFILES or not f.is_file():
        return ""
    return f" --append-system-prompt {shlex.quote(f.read_text(encoding='utf-8'))}"


APPEND = " --append-system-prompt "
_QUOTED = re.compile(r"( --append-system-prompt )('(?:[^']|'\"'\"')*'|[^\s']+)")


def join(env: str, cmd: str, tail: str) -> str:
    """``env + cmd + tail`` — одна команда окна. У Claude Code ``--append-system-prompt`` берётся последний: два ключа —
    первый (оверлей поставщика, ``overlay_flag``) пропал бы. Ключ из хвоста (личные сведения, ``personal_memory.flag``)
    поэтому вливается в ключ команды одним текстом через пустую строку; ключа в команде нет — хвост как есть."""
    if APPEND in cmd and (m := _QUOTED.search(tail)):
        have = list(_QUOTED.finditer(cmd))[-1]
        merged = shlex.split(have.group(2))[0] + "\n\n" + shlex.split(m.group(2))[0]
        cmd = cmd[:have.start()] + APPEND + shlex.quote(merged) + cmd[have.end():]
        tail = tail[:m.start()] + tail[m.end():]
    return env + cmd + tail


# Окно модели меньше 1 млн токенов. Незнакомой модели Claude Code приписывает 1 млн и сжимает разговор слишком поздно:
# окно переполнено — чат отказывает на каждом ходу (его журнал изменений). Настоящий размер — переменной, которую он сам
# и советует. Проверено 16.12 на openrouter.ai/api/v1/models: у остальных разрешённых моделей — 1 048 576.
WINDOWS = {"moonshotai/kimi-k2.7-code": 262_144}
WINDOW_ENV = "CLAUDE_CODE_MAX_CONTEXT_TOKENS"


def command(base: str, profile: str, state: dict, home: Path | None = None, path: str = "", model: str = "") -> str:
    """Команда запуска Claude Code в профиле. Для «claude» — как раньше; иначе файл настроек с ключом (0600).
    ``home`` — папка Claude Code человека (``people.claude_dir``), ``path`` — папка окна (её серверы MCP), ``model`` —
    своя модель чата (ключ ``--model`` добавляет вызывающий): у модели с небольшим окном — его размер.
    Модели, которой нельзя данные Google, — без серверов Google и с запретом ~/drive (``google_guard``)."""
    if profile in ("", "claude"):
        return with_home(base, home)
    p = BY_ID.get(profile)
    if not p:
        raise ValueError("нет такого профиля")
    if not base_url_of(p, state) or (p.get("local_token") and not has_gateway(profile, state)):
        raise ValueError(no_gateway(p))
    key = local_token(p) if p.get("local_token") else providers.load_keys().get(p["key"])
    if not key:
        raise ValueError(f"нет ключа {p['title']} — добавьте его в «Подключения» → «Модели»")
    f = profiles_dir() / f"{profile}.json"
    settings, extra = {"env": env_of(p, key, state)}, ""
    if profile == "openrouter":
        settings["availableModels"] = list(OPENROUTER_APPROVED)
        settings["fallbackModel"] = []
    if base_mcp.learns_on_data(settings["env"]):
        settings["hooks"] = google_guard.hooks()
        extra = google_guard.flags(profile, home, path)
    write_private(f, json.dumps(settings, ensure_ascii=False))
    own = f"{WINDOW_ENV}={WINDOWS[model]} " if model in WINDOWS and WINDOW_ENV not in settings["env"] else ""
    return own + with_home(f"{base} --settings {shlex.quote(str(f))}{extra}{overlay_flag(profile)}", home)


def profile_of(argv: list[str]) -> str:
    """Профиль запущенного claude — по пути файла настроек в его аргументах; без него — «claude»."""
    for a, b in pairwise(argv):
        if a == "--settings" and (m := SETTINGS.search(b)) and m.group(1) in BY_ID:
            return m.group(1)
    return "claude"


def public(state: dict, countries=None) -> list[dict]:
    """Профили для панели: без ключей — только «ключ есть», хвост и модели. ``countries`` — страны человека: поле
    ``allowed`` (недоступный — с пометкой ``denied``, текст отказа)."""
    keys = providers.key_info()
    out = []
    for p in PROFILES:
        main, fast = models_of(p, state) if p.get("key") or p.get("local_token") else ("", "")
        out.append({k: p[k] for k in ("id", "title", "short", "about") if k in p}
                   | {"needs_key": bool(p.get("key")), "key": keys.get(p.get("key", "")),
                      "key_url": p.get("key_url", ""), "hint": p.get("hint", ""), "oauth": bool(p.get("oauth")),
                      "main": main, "fast": fast, "default_main": p.get("main", ""),
                      "default_fast": p.get("fast", ""),
                      # шлюз клиента (GigaChat, YandexGPT): адрес не секрет, ключ — как у всех, только хвост
                      "gateway": bool(p.get("gateway")), "base_url": base_url_of(p, state) if p.get("gateway") else "",
                      "guide": p.get("guide", ""), "regions": sorted(p.get("regions", ())) if p.get("gateway") else [],
                      "not_ready": "" if has_gateway(p["id"], state) else no_gateway(p),
                      # у поставщика кончились деньги (balance.py): час не предлагаем; куда идти пополнить
                      "no_balance": p["id"] in balance.marked(state), "billing_url": p.get("billing_url", "")})
        if p["id"] == "openrouter":
            out[-1]["approved_models"] = list(OPENROUTER_APPROVED)
        out[-1] |= gaps_of(p)                    # что работает у поставщика (задача 38) — поля добавлены
        if countries is not None:
            ok = allowed(p["id"], countries)
            out[-1] |= {"allowed": ok, "denied": "" if ok else DENY}
    return out


def set_models(state: dict, profile: str, main: str, fast: str, base_url: str | None = None) -> dict:
    """Новые основная/быстрая модели профиля → обновлённое ``model_profiles`` для state.json. ``base_url`` — адрес
    шлюза (только у профилей со шлюзом): ``None`` — не менять, «» — убрать."""
    if profile not in BY_ID or profile == "claude":
        raise ValueError("нет такого профиля")
    for m in (main, fast):
        if m and not MODEL.match(m):
            raise ValueError(f"странное имя модели: {m[:40]}")
    for name in (main, fast):
        check_model(profile, name.strip())
    allp = dict(state.get("model_profiles") or {})
    old = allp.get(profile) or {}
    rec = {"main": main.strip(), "fast": fast.strip()}
    if BY_ID[profile].get("gateway"):
        url = old.get("base_url", "") if base_url is None else check_url(base_url)
        if url:
            rec["base_url"] = url
    elif base_url:
        raise ValueError("адрес задаётся только у поставщиков через шлюз")
    allp[profile] = rec
    return allp


def check_url(url: str) -> str:
    """Адрес шлюза: http(s), без логина и пароля в адресе (ключ — отдельно), без пробелов и параметров; «» — убрать."""
    url = (url or "").strip().rstrip("/")
    if url and (len(url) > 200 or not URL.match(url)):
        raise ValueError("адрес шлюза — вида https://шлюз.пример:8090, без логина, пароля и параметров")
    return url


def unavailable_reason(profile: str, state: dict | None = None, *, countries=None, model: str = "",
                       keys: dict | None = None) -> str:
    """Почему выбранный поставщик или модель сейчас недоступны; ``""`` — доступен."""
    pid = (profile or "claude").strip()
    p = BY_ID.get(pid)
    if not p:
        return f"неизвестный поставщик «{pid}»"
    if countries is not None and not allowed(pid, countries):
        return f"{p['title']}: {DENY}"
    if why := datapolicy.blocked(pid):
        return f"{p['title']}: {why}"
    if pid != "claude":
        if not has_gateway(pid, state):
            return no_gateway(p)
        if not has_key(pid, keys):
            return f"нет ключа {p['title']} — добавьте его в «Подключения» → «Модели»"
        if pid in balance.marked(state or {}):
            return f"у поставщика {p['title']} закончился баланс — пополните счёт или выберите другой вариант"
    if model:
        try:
            check_model(pid, model)
        except ValueError as e:
            return str(e)
    return ""


def available_alternatives(state: dict | None = None, *, countries=None, exclude: str = "",
                           keys: dict | None = None, include_claude: bool = False) -> list[dict]:
    """Доступные сейчас разрешённые поставщики и их модели (без тихого подсовывания Claude или заблокированных)."""
    st = state or {}
    kmap = providers.load_keys() if keys is None else keys
    out: list[dict] = []
    for p in PROFILES:
        pid = p["id"]
        if pid == exclude or (pid == "claude" and not include_claude):
            continue
        if unavailable_reason(pid, st, countries=countries, keys=kmap):
            continue
        if pid == "openrouter":
            ms = list(OPENROUTER_APPROVED)
        else:
            main, fast = models_of(p, st)
            ms = [m for m in dict.fromkeys((main, fast)) if m]
        out.append({"id": pid, "title": p["title"], "models": ms})
    return out


def format_alternatives(alts: list[dict]) -> str:
    if not alts:
        return "Доступных разрешённых поставщиков сейчас нет — проверьте ключи и баланс в «Подключения» → «Модели»."
    parts = [f"{a['title']} ({', '.join(a['models'])})" if a["models"] else a["title"] for a in alts]
    return "Доступные варианты: " + "; ".join(parts) + "."
