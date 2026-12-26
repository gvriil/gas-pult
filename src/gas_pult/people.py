"""Люди пульта и их роли.

- **Владелец** (``owners`` в config.toml) — всё: сессии, «Выполнить», ключи, интеграции, люди.
- **Участник** — работа с сессиями: писать, отвечать на вопросы, команды, модель, новые сессии, файлы.
- **Наблюдатель** — только смотреть.

Участники и наблюдатели — в ``<data>/people.json`` (0600): Telegram ID → имя, @username, роль. Добавляет владелец
(кнопкой в боте на запрос человека или в «Настройках» панели). Роль проверяется на каждый запрос — убрали человека,
и его вход перестаёт работать сразу.

У каждого человека из people.json — своя папка Claude Code ``<data>/people/<id>/claude`` (``CLAUDE_CONFIG_DIR``):
свой вход в Claude, свои MCP и коннекторы claude.ai, свои журналы. Владелец — ``~/.claude``, как раньше
(docs/adr/0001-claude-config-per-person.md).

Согласие с условиями использования (``terms.py``): у человека из people.json — поле ``terms: {version, at}`` в его
записи (``at`` — unix-время). Владельцев в people.json нет, поэтому их согласие (и любого, у кого нет записи) —
в ``<data>/terms.json`` (0600): ``{"<Telegram ID>": {version, at}}``. Так формат people.json прежний: ``list()``,
``role()`` и старые версии пульта его читают как раньше. Убрали человека — его согласие удаляется вместе с ним.

Страна (``country.py``): у человека из people.json — поле ``country: {chosen, phone_cc, phone_hash, phone_at, ip_cc,
ip_at, mismatch}``; у владельцев (и у тех, кого нет в people.json) — рядом, в ``<data>/countries.json`` (0600), тем же
видом. Номер телефона и IP не хранятся — только хеш номера с солью и коды стран.

Короткий тур по панели (``index.html``, docs/MINI_APP.md#тур): у человека из people.json — поле ``tour: {business,
dev, at}`` (``"done"`` — проходил, ``"dismissed"`` — «Не сейчас», ``null`` — ещё нет); у владельцев — в
``<data>/tours.json`` (0600) тем же видом. Это его настройка: менять может и наблюдатель.

Почта (``emailcode.py``): у человека из people.json — поле ``email: {address, at, second_factor, notify}``; у владельцев
— рядом, в ``<data>/emails.json`` (0600), тем же видом. Адрес подтверждён кодом; по нему можно войти, пока у человека
есть роль.

Вид панели (``personas.py``): у человека из people.json — поле ``ui: {persona, added, hidden, onboarded}``; у владельцев
— ``<data>/ui.json`` (0600) тем же видом. Это его настройка: менять может и наблюдатель (в пределах потолка).

Настройки человека (``prefs``): простой режим панели и язык интерфейса — ``{simple: bool, lang: "ru"|"en"}``; у
человека из people.json — поле ``prefs`` в его записи, у владельцев — ``<data>/prefs.json`` (0600). Нет записи —
полный режим и русский, как раньше.

Гость без Telegram (задача 34, ``invites.py``): человек вошёл по приглашению — ссылкой или коротким кодом — и назвал
только имя. Ключ его записи — внутренний **отрицательный** ID не больше ``GUEST_FLOOR`` (у людей Telegram ID
положительный, у групп и каналов — от −10¹³ и выше, ``webauth.LEGACY`` = −1), в записи ``kind: "guest"``, ``name`` и
``tenant`` — гость всегда тестировщик своего пространства. Всё, что пишет человеку в Telegram (кнопка «📱 Панель»,
«сообщить по готовности», рассылки), гостей пропускает (``has_telegram``). «Привязать Telegram» (``adopt``) переносит
запись целиком — роль, пространство, согласия, страну, настройки — под его Telegram ID, и гость исчезает.
У любого человека из people.json панель запоминает последний вход: ``last: {at, device}`` — без IP.
"""

from __future__ import annotations

import secrets
import sys
import time
from pathlib import Path

from gas_pult import country as geo
from gas_pult import injection_guard, secrets_guard, store, tenants
from gas_pult.config import data_dir
from gas_pult.terms import VERSION as TERMS_VERSION

ROLES = ("member", "viewer", "admin")
# Админ (владелец 17.11: «права приглашать людей, поддерживать пульт и пользователей»): приглашает, меняет роли
# участникам и наблюдателям, продлевает и отключает доступ, видит пространства и помогает в них, перезапускает
# сессии. Не может: ключи и секреты, деньги и лимиты, команды на сервере, создание и удаление пространств, выдачу роли
# «админ», настройки сервера. Назначает только владелец (webapp.ADMIN_OK, Panel.set_role).
STAFF_ROLES = ("member", "viewer")               # кого админ может назначать, менять и отключать
FIELDS = ("chosen", "phone_cc", "phone_hash", "phone_at", "ip_cc", "ip_at")
RANK = {"viewer": 1, "member": 2, "admin": 3, "owner": 4}
TITLES = {"owner": "владелец", "admin": "админ", "member": "участник", "viewer": "наблюдатель"}
# Уровень человека в пространстве (владелец 18.12): «тестировщик» — как было; «амбассадор» — ещё и меняет модель чата
# в своём пространстве (``access.SPACE_AMB``). Уровень есть только у людей с пространством; назначает владелец
# в «Людях» (/users).
LEVELS = ("tester", "ambassador")
LEVEL_TITLES = {"tester": "тестировщик", "ambassador": "амбассадор"}
# Поставщики человека (владелец 18.12: «для каждого пользователя список доступных провайдеров — OpenRouter / Claude /
# Gemini»; доступ к моделям ограничивает панель). Нет поля ``providers`` — открыты все (как было); владельцу — всегда
# все. Пункт → что в пульте к нему относится: профиль модели или агент (Gemini — Google Antigravity).
PROVIDERS = ("openrouter", "claude", "gemini")
PROVIDER_TITLES = {"openrouter": "OpenRouter", "claude": "Claude", "gemini": "Gemini"}
PROVIDER_OF = {"openrouter": "openrouter", "claude": "claude", "antigravity": "gemini"}
CLOSED_PROVIDER = "Этот поставщик вам не открыт — выберите другую модель или спросите владельца пульта."
LANGS = ("ru", "en")
def check_zone(tz) -> str:
    """Часовой пояс IANA или "" (сбросить). Не из справочника — ``ValueError``."""
    tz = str(tz or "").strip()
    if tz:
        import zoneinfo
        try:
            zoneinfo.ZoneInfo(tz)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError("нет такого часового пояса — выберите из списка") from None
    return tz


STT_CHOICES = ("auto", "gigaam", "tone", "whisper", "elevenlabs")   # чем распознавать диктовку; auto — как раньше
PREFS = {"simple": False, "lang": "ru"}            # по умолчанию — полный режим и русский: у текущих ничего не меняется
RATES = (1.0, 1.25, 1.5, 2.0)                      # скорость озвучки в панели
MENU_KEYS, MENU_ITEMS, MENU_LEN = 40, 80, 80        # порядок пунктов меню: меню, пунктов в меню, длина названия


def menu_order_clean(raw) -> dict:
    """``{меню: [названия]}`` без мусора: строки до MENU_LEN, без повторов; пустой список — нет записи."""
    out: dict = {}
    for k, v in (raw.items() if isinstance(raw, dict) else []):
        if not isinstance(k, str) or not k or len(k) > MENU_LEN or not isinstance(v, list):
            continue
        seen: list = []
        for x in v:
            if isinstance(x, str) and 0 < len(x) <= MENU_LEN and x not in seen:
                seen.append(x)
        if seen:
            out[k] = seen[:MENU_ITEMS]
        if len(out) >= MENU_KEYS:
            break
    return out
TOURS = ("business", "dev", "brief", "simple")   # бизнес, разработчик, брифинг (GAS-18), простой режим (25.11)
TOUR_STATES = ("done", "dismissed")
GUEST_FLOOR = -(10 ** 15)                   # гости — от −2·10¹⁵ до −10¹⁵: ни с Telegram ID, ни с группами не совпадут


def is_guest(uid) -> bool:
    """Внутренний ID гостя без Telegram (а не Telegram ID)."""
    try:
        return int(uid) <= GUEST_FLOOR
    except (TypeError, ValueError):
        return False


def has_telegram(uid) -> bool:
    """Можно ли писать человеку в Telegram: настоящий ID пользователя (положительный)."""
    try:
        return int(uid) > 0
    except (TypeError, ValueError):
        return False


class People:
    def __init__(self, store: Path, owners: list[int]):
        self.store, self.owners = store, list(owners)
        # замок — один на people.json и файлы рядом (terms, countries…): бот и панель — разные процессы (store.py)
        self.terms_store = store.with_name("terms.json")      # согласие владельцев и тех, кого нет в people.json
        self.country_store = store.with_name("countries.json")   # их же страна (признаки — country.py)
        self.prefs_store = store.with_name("prefs.json")          # их же настройки панели (простой режим, язык)
        self.email_store = store.with_name("emails.json")         # их же почта (emailcode.py)
        self.tour_store = store.with_name("tours.json")          # их же отметки тура
        self.ui_store = store.with_name("ui.json")               # их же вид панели (роль интерфейса)
        # «Человек» фокус-ссылки на пространство (focus.py, GAS-38): номер → {role, tenant} или None. Задаёт панель.
        self.virtual = None

    def _locked(self):
        """Чтение-изменение-запись people.json и файлов рядом: замок потоков и процессов (бот и панель)."""
        return store.locked(self.store)

    def _load(self) -> dict:
        return store.load(self.store)

    def _get(self, uid) -> dict | None:
        """Запись человека из people.json (в режиме sqlite — одна строка базы, ``store.get``)."""
        p = store.get(self.store, str(uid))
        return p if isinstance(p, dict) else None

    def _save(self, d: dict):
        store.save(self.store, d, ensure_ascii=False)

    def _load_terms(self) -> dict:
        return self._load_side(self.terms_store)

    @staticmethod
    def _load_side(f: Path) -> dict:
        return store.load(f)

    def role(self, uid) -> str | None:
        """«owner», «member», «viewer» или None (нет доступа)."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return None
        if uid in self.owners:
            return "owner"
        if uid < 0 and self.virtual and (v := self.virtual(uid)):
            return v["role"]
        p = self._get(uid)
        return p["role"] if p and p.get("role") in ROLES and not expired(p) else None

    def add(self, uid: int, role: str, name: str = "", username: str = "", tenant: str | None = None,
            until: int | None = None, plan: str = ""):
        """``tenant`` — тестировщик демо-пространства (задача 31): его сессии — только там. None — оставить как было
        (смена роли его не снимает), "" — снять. ``until`` — доступ до (приглашение v2; None — как было, 0 — без
        срока), ``plan`` — пометка подписки."""
        if role not in ROLES:
            raise ValueError("роль: участник, наблюдатель или админ")
        if int(uid) in self.owners:
            raise ValueError("это владелец — у него и так всё")
        with self._locked():
            d = self._load()
            old = d.get(str(int(uid))) or {}
            rec = {"role": role, "name": name[:60], "username": username[:40],
                   "added": old.get("added") or int(time.time())}
            for k in ("terms", "country", "email", "tour", "prefs", "ui", "kind", "last", "access_until", "plan",
                      "debug", "providers", "notify", "paused", "renew_days", "terms_use", "synthetic"):
                if old.get(k):                           # смена роли — не сброс
                    rec[k] = old[k]
            for k in ("paid_models", "paid_daily_usd"):
                if k in old:
                    rec[k] = old[k]
            if until is not None:
                rec.pop("access_until", None)
                if until:
                    rec["access_until"] = int(until)
            if plan:
                rec["plan"] = plan
            space = old.get("tenant", "") if tenant is None else tenant
            if space:                                    # имя — по тем же правилам, что у pult-tenant
                rec["tenant"] = tenants.check_slug(space)
                if old.get("level") in LEVELS and space == old.get("tenant"):   # уровень — в том же пространстве
                    rec["level"] = old["level"]
            d[str(int(uid))] = rec
            self._save(d)

    def add_guest(self, name: str, role: str, tenant: str, until: int | None = None, plan: str = "",
                  terms_by_use: bool = False, synthetic: bool = False) -> int:
        """Новый гость без Telegram — тестировщик пространства ``tenant``. Возвращает его внутренний ID. ``synthetic`` —
        не человек, а проверочный участник (``smoke_session``): так его отличают в списках."""
        name = " ".join(str(name or "").split())[:60]
        if not name:
            raise ValueError("напишите, как вас зовут")
        if role not in ROLES:
            raise ValueError("роль: участник или наблюдатель")
        tenant = tenants.check_slug(tenant)
        with self._locked():
            d = self._load()
            while str(uid := GUEST_FLOOR - secrets.randbelow(10 ** 15)) in d:
                pass
            d[str(uid)] = {"role": role, "name": name, "username": "", "added": int(time.time()), "tenant": tenant,
                           "kind": "guest", **({"access_until": int(until)} if until else {}),
                           **({"plan": plan} if plan else {}),
                           **({"terms_use": True} if terms_by_use else {}),
                           **({"synthetic": True} if synthetic else {})}
            self._save(d)
        return uid

    def synthetic_of(self, tenant: str) -> int | None:
        """Проверочный участник пространства (``add_guest(synthetic=True)``), если уже заведён."""
        for uid, rec in self._load().items():
            if rec.get("synthetic") and rec.get("tenant") == tenant:
                return int(uid)
        return None

    def terms_by_use(self, uid) -> bool:
        """Гость по приглашению: условия — строкой на экране, согласие — первое действие (как у ссылки «клиента»)."""
        try:
            return bool((self._get(int(uid)) or {}).get("terms_use"))
        except (TypeError, ValueError):
            return False

    def seen(self, uid, device: str = ""):
        """Вход в панель: когда и с какого устройства (коротко, без IP) — владелец видит это в «Людях»."""
        try:
            key = str(int(uid))
        except (TypeError, ValueError):
            return
        with self._locked():
            d = self._load()
            if key in d:
                d[key]["last"] = {"at": int(time.time()), "device": str(device or "")[:60]}
                self._save(d)

    def adopt(self, guest: int, tg_uid: int, name: str = "", username: str = "") -> dict:
        """«Привязать Telegram»: запись гостя целиком (роль, пространство, согласия, страна, настройки) — под его
        Telegram ID; гость исчезает. Этот Telegram уже в пульте — отказ (две записи не сливаем)."""
        guest, tg_uid = int(guest), int(tg_uid)
        if not is_guest(guest) or not has_telegram(tg_uid):
            raise ValueError("привязать можно только вход без Telegram")
        if tg_uid in self.owners:
            raise ValueError("это Telegram владельца пульта")
        with self._locked():
            d = self._load()
            if str(tg_uid) in d:
                raise ValueError("этот Telegram уже есть в пульте — войдите через него")
            rec = d.pop(str(guest), None)
            if not rec or rec.get("role") not in ROLES:
                raise ValueError("вход уже отключён")
            rec.pop("kind", None)
            rec["name"] = rec.get("name") or name[:60]
            rec["username"] = username[:40]
            d[str(tg_uid)] = rec
            self._save(d)
        return rec

    DEBUG_DAYS = (1, 7, 30)                       # на сколько дней можно выдать «отладчика»

    def debug(self, uid) -> dict | None:
        """«Отладчик» (владелец 01.12): админ, которому владелец открыл терминал в песочнице-пространстве ``slug`` на
        срок. Живая выдача — {slug, until, at}; нет, истекла или человек уже не админ — None. Только админу и только
        на пространство (отдельный пользователь Linux), не на сервер владельца."""
        try:
            p = self._get(int(uid)) or {}
        except (TypeError, ValueError):
            return None
        d = p.get("debug")
        if p.get("role") != "admin" or expired(p) or not isinstance(d, dict) or not d.get("slug"):
            return None
        return d if int(d.get("until") or 0) > time.time() else None

    def set_debug(self, uid: int, slug: str | None, days: int = 30) -> dict | None:
        """Выдать (``slug`` — пространство) или снять (``slug`` None) «отладчика». Только записи с ролью «админ»."""
        uid = int(uid)
        with self._locked():
            d = self._load()
            rec = d.get(str(uid))
            if not rec or rec.get("role") != "admin":
                raise ValueError("отладчик — только для роли «админ»: сначала назначьте её")
            if not slug:
                rec.pop("debug", None)
                self._save(d)
                return None
            if int(days) not in self.DEBUG_DAYS:
                raise ValueError("срок отладчика: " + ", ".join(str(x) for x in self.DEBUG_DAYS) + " дней")
            rec["debug"] = {"slug": tenants.check_slug(slug), "at": int(time.time()),
                            "until": int(time.time() + int(days) * 86400)}
            self._save(d)
            return rec["debug"]

    PAID_DAILY_DEFAULT = 1.0
    PAID_DAILY_MAX = 100.0

    def paid_models(self, uid) -> bool:
        """Разрешены ли человеку оплаченные API-подключения владельца (OpenRouter, Z.ai).

        По умолчанию False; у владельцев — True; включать может только владелец.
        """
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return False
        if uid in self.owners:
            return True
        p = self._get(uid)
        return bool(p and p.get("role") in ROLES and not expired(p) and p.get("paid_models") is True)

    def paid_limit(self, uid) -> float:
        """Дневной лимит расхода (USD) для пользователя с разрешёнными оплаченными моделями."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return 0.0
        if uid in self.owners:
            return self.PAID_DAILY_MAX
        p = self._get(uid)
        if not p:
            return 0.0
        val = p.get("paid_daily_usd")
        try:
            return max(0.0, float(val)) if val is not None else self.PAID_DAILY_DEFAULT
        except (TypeError, ValueError):
            return self.PAID_DAILY_DEFAULT

    def set_paid_models(self, uid: int, allow: bool, *, daily_usd: float | None = None) -> dict:
        """Включить или снять галочку «Разрешить использовать оплаченные модели» (только владелец)."""
        uid = int(uid)
        if uid in self.owners:
            raise ValueError("это владелец — у него и так доступны его подключения")
        if daily_usd is not None:
            if isinstance(daily_usd, bool):
                raise ValueError("дневной лимит должен быть числом в USD")
            daily_usd = round(float(daily_usd), 2)
            if not 0 <= daily_usd <= self.PAID_DAILY_MAX:
                raise ValueError(f"дневной лимит: от $0 до ${self.PAID_DAILY_MAX:g}")
        with self._locked():
            d = self._load()
            rec = d.get(str(uid))
            if not rec or rec.get("role") not in ROLES:
                raise ValueError("пользователь не найден в «Людях»")
            rec["paid_models"] = bool(allow)
            if daily_usd is not None:
                rec["paid_daily_usd"] = daily_usd
            elif "paid_daily_usd" not in rec:
                rec["paid_daily_usd"] = self.PAID_DAILY_DEFAULT
            self._save(d)
            return {"id": uid, "paid_models": rec["paid_models"], "paid_daily_usd": rec["paid_daily_usd"]}

    def tenant(self, uid) -> str | None:
        """Пространство тестировщика (``tenant`` в people.json) или None. Владельцу — никогда."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return None
        if uid in self.owners:
            return None
        if uid < 0 and self.virtual and (v := self.virtual(uid)):
            return v["tenant"]
        p = self._get(uid) or {}
        return p.get("tenant") or None if p.get("role") in ROLES and not expired(p) else None

    def level(self, uid) -> str | None:
        """Уровень в пространстве: «tester» или «ambassador»; человек без пространства — None. Ссылка на пространство
        (фокус, ``virtual``) — всегда тестировщик: уровень назначают человеку, а не ссылке."""
        if not (slug := self.tenant(uid)):
            return None
        uid = int(uid)
        if uid < 0 and self.virtual and self.virtual(uid):
            return "tester"
        p = self._get(uid) or {}
        return p["level"] if p.get("level") in LEVELS and p.get("tenant") == slug else "tester"

    def set_level(self, uid: int, level: str) -> str:
        """Назначить уровень в пространстве. Только человеку с пространством; «tester» — уровень по умолчанию."""
        if level not in LEVELS:
            raise ValueError("уровень: тестировщик или амбассадор")
        with self._locked():
            d = self._load()
            rec = d.get(str(int(uid)))
            if not rec or rec.get("role") not in ROLES:
                raise ValueError("такого человека нет в списке")
            if not rec.get("tenant"):
                raise ValueError("уровень — только у человека с пространством")
            if level == "tester":
                rec.pop("level", None)
            else:
                rec["level"] = level
            self._save(d)
        return level

    def set_paused(self, slug: str, on: bool) -> int:
        """Пауза пространства: всем его людям закрыть или вернуть доступ. Карточки, сроки и права остаются."""
        n = 0
        with self._locked():
            d = self._load()
            for rec in d.values():
                if rec.get("tenant") == slug and bool(rec.get("paused")) != on:
                    rec["paused"] = int(time.time()) if on else 0
                    if not on:
                        rec.pop("paused")
                    n += 1
            if n:
                self._save(d)
        return n

    def set_renew(self, uid: int, days: int):
        """Продлевать доступ самому на ``days`` дней, пока владелец не выключит (0 — не продлевать)."""
        with self._locked():
            d = self._load()
            rec = d.get(str(int(uid)))
            if not rec or rec.get("role") not in ROLES:
                raise ValueError("такого человека нет в списке")
            if days and not rec.get("access_until"):
                raise ValueError("доступ бессрочный: продлевать нечего")
            rec.pop("renew_days", None)
            if days:
                rec["renew_days"] = int(days)
            self._save(d)

    RENEW_BEFORE = 86400                                # с: продлеваем за сутки до конца

    def renew_due(self, now: float | None = None) -> list[dict]:
        """Из фонового цикла: продлить тех, у кого включено и срок кончается. На паузе — не продлеваем."""
        now, out = time.time() if now is None else now, []
        due = [k for k, r in self._load().items() if r.get("renew_days") and r.get("access_until")
               and not r.get("paused") and r["access_until"] - now < self.RENEW_BEFORE]
        if not due:
            return out
        with self._locked():
            d = self._load()
            for k in due:
                if (r := d.get(k)) and r.get("renew_days") and r.get("access_until"):
                    r["access_until"] = int(max(r["access_until"], now) + r["renew_days"] * 86400)
                    out.append({"id": int(k), "until": r["access_until"], "days": r["renew_days"]})
            self._save(d)
        return out

    def providers(self, uid) -> set[str] | None:
        """Открытые человеку поставщики (``PROVIDERS``); None — все (владелец, ссылка, нет поля в записи)."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return None
        if uid in self.owners or (uid < 0 and self.virtual and self.virtual(uid)):
            return None
        got = (self._get(uid) or {}).get("providers")
        return None if not isinstance(got, list) else {x for x in got if x in PROVIDERS}

    def provider_ok(self, uid, what: str) -> bool:
        """Можно ли человеку ``what`` — профиль модели или агента; к пунктам ``PROVIDERS`` не относится — как было."""
        key = PROVIDER_OF.get(what or "claude")
        have = self.providers(uid)
        return key is None or have is None or key in have

    def set_providers(self, uid: int, items) -> list[str]:
        """Задать открытые поставщики. Все три — поле убираем (открыто всё, как у людей без настройки)."""
        if not isinstance(items, list | tuple) or any(x not in PROVIDERS for x in items):
            raise ValueError("поставщики: " + ", ".join(PROVIDER_TITLES[x] for x in PROVIDERS))
        got = [x for x in PROVIDERS if x in set(items)]
        with self._locked():
            d = self._load()
            rec = d.get(str(int(uid)))
            if not rec or rec.get("role") not in ROLES:
                raise ValueError("такого человека нет в списке")
            if len(got) == len(PROVIDERS):
                rec.pop("providers", None)
            else:
                rec["providers"] = got
            self._save(d)
        return got

    def notify_levels(self, uid) -> dict:
        """Свои уровни уведомлений человека по чатам: {ключ чата: all|input|muted} (``notifylevel.key_of``). Бот
        владельца и общий ``state.json`` — отдельно; тут только то, что человек выбрал для себя."""
        try:
            got = (self._get(int(uid)) or {}).get("notify")
        except (TypeError, ValueError):
            return {}
        return {k: v for k, v in got.items() if v in ("all", "input", "muted")} if isinstance(got, dict) else {}

    def set_notify_level(self, uid: int, key: str, level: str) -> str:
        """Уровень уведомлений чата ``key`` для человека ``uid``; ``inherit`` — вернуть обычный (все)."""
        if level not in ("all", "input", "muted", "inherit"):
            raise ValueError("уровень: all, input, muted или inherit")
        key = str(key or "")[:64]
        if not key:
            raise ValueError("не знаю, о каком чате речь")
        with self._locked():
            d = self._load()
            rec = d.get(str(int(uid)))
            if not rec or rec.get("role") not in ROLES:
                raise ValueError("такого человека нет в списке")
            levels = dict(rec.get("notify") or {})
            if level == "inherit":
                levels.pop(key, None)
            else:
                levels[key] = level
            if levels:
                rec["notify"] = levels
            else:
                rec.pop("notify", None)
            self._save(d)
        return "all" if level == "inherit" else level

    def remove(self, uid: int):
        """Отключить человека: роль и согласие удаляются, любой его вход перестаёт работать сразу."""
        with self._locked():
            d = self._load()
            if d.pop(str(int(uid)), None) is not None:
                self._save(d)
            for f in (self.terms_store, self.country_store, self.email_store, self.tour_store, self.prefs_store,
                      self.ui_store):
                t = self._load_side(f)
                if t.pop(str(int(uid)), None) is not None:
                    store.save(f, t)

    def accept(self, uid: int, version: str = TERMS_VERSION):
        """Человек принял условия версии ``version`` — запомнить с датой."""
        uid, rec = int(uid), {"version": version, "at": int(time.time())}
        with self._locked():
            d = self._load()
            if uid not in self.owners and str(uid) in d:
                d[str(uid)]["terms"] = rec
                return self._save(d)
            t = self._load_terms()
            t[str(uid)] = rec
            store.save(self.terms_store, t)

    def terms(self, uid) -> dict | None:
        """Последнее согласие человека: {version, at} или None."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return None
        p = None if uid in self.owners else self._get(uid)
        rec = (p or {}).get("terms") or store.get(self.terms_store, str(uid))
        return rec if isinstance(rec, dict) else None

    def accepted(self, uid, version: str = TERMS_VERSION) -> bool:
        """Принял ли человек условия именно этой версии (версия сменилась — спрашиваем заново)."""
        return (self.terms(uid) or {}).get("version") == version

    def country(self, uid) -> dict:
        """Страна человека — запись признаков (``country.py``); нет — пустая."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return {}
        p = None if uid in self.owners else self._get(uid)
        rec = (p or {}).get("country") if p else store.get(self.country_store, str(uid))
        return dict(rec) if isinstance(rec, dict) else {}

    def set_country(self, uid: int, **fields) -> tuple[dict, bool]:
        """Обновить признаки страны. Возвращает (запись, сказать ли владельцам): признаки разошлись впервые или
        набор стран при расхождении поменялся."""
        uid = int(uid)
        with self._locked():
            d = self._load()
            mine = uid not in self.owners and str(uid) in d
            side = {} if mine else self._load_side(self.country_store)
            old = dict((d[str(uid)].get("country") if mine else side.get(str(uid))) or {})
            rec = {**old, **{k: v for k, v in fields.items() if k in FIELDS}}
            rec["mismatch"] = geo.is_mismatch(rec)
            tell = rec["mismatch"] and (not old.get("mismatch") or geo.effective(old) != geo.effective(rec))
            if mine:
                d[str(uid)]["country"] = rec
                self._save(d)
            else:
                side[str(uid)] = rec
                store.save(self.country_store, side)
        return rec, tell

    def prefs(self, uid) -> dict:
        """Настройки панели человека: {simple, lang, saved}; ``saved`` — есть ли запись (иначе панель может
        дописать выбор языка с первого экрана)."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return {**PREFS, "rate": 1.0, "saved": False}
        p = None if uid in self.owners else self._get(uid)
        rec = (p or {}).get("prefs") if p else store.get(self.prefs_store, str(uid))
        rec = rec if isinstance(rec, dict) else {}
        out = {"simple": rec.get("simple") is True, "lang": rec.get("lang") if rec.get("lang") in LANGS else "ru",
               "rate": rec.get("rate") if rec.get("rate") in RATES else 1.0, "saved": bool(rec),
               "menu_order": menu_order_clean(rec.get("menu_order"))}
        if rec.get("tz"):                                   # свой часовой пояс человека — важнее страны
            out["tz"] = rec["tz"]
        if rec.get("stt") in STT_CHOICES and rec["stt"] != "auto":   # выбор движка диктовки (иначе — «Автоматически»)
            out["stt"] = rec["stt"]
        return out

    def set_prefs(self, uid: int, simple=None, lang=None, rate=None, tz=None, menu_order=None, stt=None) -> dict:
        """Поменять настройки: ``None`` — оставить как было. Язык — только ru или en; скорость озвучки — из RATES;
        часовой пояс — IANA («Europe/Moscow»), "" — сбросить (вернуться к значению по стране)."""
        if lang is not None and lang not in LANGS:
            raise ValueError("язык — ru или en")
        if rate is not None and rate not in RATES:
            raise ValueError("скорость — 1, 1.25, 1.5 или 2")
        tz = None if tz is None else check_zone(tz)
        if stt is not None and stt not in STT_CHOICES:
            raise ValueError("движок диктовки: auto, gigaam, tone, whisper или elevenlabs")
        uid = int(uid)
        with self._locked():
            d = self._load()
            mine = uid not in self.owners and str(uid) in d
            side = {} if mine else self._load_side(self.prefs_store)
            old = dict((d[str(uid)].get("prefs") if mine else side.get(str(uid))) or {})
            rec = {**PREFS, **{k: v for k, v in old.items() if k in PREFS or k in ("rate", "tz", "menu_order", "stt")}}
            if simple is not None:
                rec["simple"] = bool(simple)
            if lang is not None:
                rec["lang"] = lang
            if rate is not None:
                rec["rate"] = float(rate)
            if stt is not None:
                rec["stt"] = stt
            if tz is not None:
                if tz:
                    rec["tz"] = tz
                else:
                    rec.pop("tz", None)
            if menu_order is not None:                 # {меню: [названия]} заменяет меню; null — «как было»
                cur = menu_order_clean(rec.get("menu_order"))
                for k, v in (menu_order.items() if isinstance(menu_order, dict) else []):
                    cur.pop(k, None)
                    cur.update(menu_order_clean({k: v}) if v is not None else {})
                rec["menu_order"] = menu_order_clean(cur)
            if mine:
                d[str(uid)]["prefs"] = rec
                self._save(d)
            else:
                side[str(uid)] = rec
                store.save(self.prefs_store, side)
        mo = menu_order_clean(rec.get("menu_order"))
        return {**rec, "rate": rec.get("rate", 1.0), "saved": True, "menu_order": mo}

    def tour(self, uid) -> dict:
        """Отметки тура человека: ``{business, dev, brief, at}``; чего нет — None."""
        empty = {"business": None, "dev": None, "brief": None, "simple": None, "at": None}
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return empty
        p = None if uid in self.owners else self._get(uid)
        rec = (p or {}).get("tour") if p else store.get(self.tour_store, str(uid))
        rec = rec if isinstance(rec, dict) else {}
        out = {k: rec.get(k) if rec.get(k) in TOUR_STATES else None for k in TOURS}
        return {**out, "at": rec.get("at") if isinstance(rec.get("at"), int) else None}

    def set_tour(self, uid: int, kind: str, state: str) -> dict:
        """Запомнить отметку тура ``kind`` (business | dev | brief): done или dismissed."""
        if kind not in TOURS or state not in TOUR_STATES:
            raise ValueError("тур: business, dev, brief или simple; отметка: done или dismissed")
        uid = int(uid)
        with self._locked():
            rec = {**self.tour(uid), kind: state, "at": int(time.time())}
            d = self._load()
            if uid not in self.owners and str(uid) in d:
                d[str(uid)]["tour"] = rec
                self._save(d)
            else:
                side = self._load_side(self.tour_store)
                side[str(uid)] = rec
                store.save(self.tour_store, side)
        return rec
    def ui(self, uid) -> dict:
        """Вид панели человека (``personas.py``): {persona, added, hidden, onboarded}; нет — пустая запись."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return {}
        p = None if uid in self.owners else self._get(uid)
        rec = (p or {}).get("ui") if p else store.get(self.ui_store, str(uid))
        return dict(rec) if isinstance(rec, dict) else {}

    def set_ui(self, uid: int, rec: dict):
        """Сохранить вид панели целиком (запись готовит ``personas.change``)."""
        uid = int(uid)
        rec = {**{k: rec[k] for k in ("persona", "added", "hidden", "onboarded") if k in rec}, "at": int(time.time())}
        with self._locked():
            d = self._load()
            if uid not in self.owners and str(uid) in d:
                d[str(uid)]["ui"] = rec
                self._save(d)
            else:
                side = self._load_side(self.ui_store)
                side[str(uid)] = rec
                store.save(self.ui_store, side)

    def email(self, uid) -> dict:
        """Почта человека: {address, at, second_factor, notify} или пустая запись."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return {}
        p = None if uid in self.owners else self._get(uid)
        rec = (p or {}).get("email") if p else store.get(self.email_store, str(uid))
        return dict(rec) if isinstance(rec, dict) else {}

    def set_email(self, uid: int, **fields):
        """Обновить почту человека; ``address=None`` — отвязать (вместе с настройками). Только тем, у кого есть роль."""
        uid = int(uid)
        if not self.role(uid):
            raise ValueError("у этого человека нет доступа к пульту")
        with self._locked():
            d = self._load()
            mine = uid not in self.owners and str(uid) in d
            side = {} if mine else self._load_side(self.email_store)
            old = dict((d[str(uid)].get("email") if mine else side.get(str(uid))) or {})
            if "address" in fields and fields["address"] is None:
                rec = None
            else:
                if fields.get("address") and fields["address"] != old.get("address"):
                    old = {}                                        # новый адрес — настройки с нуля
                rec = {**old, **{k: v for k, v in fields.items() if k in ("address", "at", "second_factor", "notify")}}
            if mine:
                if rec is None:
                    d[str(uid)].pop("email", None)
                else:
                    d[str(uid)]["email"] = rec
                self._save(d)
            else:
                if rec is None:
                    side.pop(str(uid), None)
                else:
                    side[str(uid)] = rec
                store.save(self.email_store, side)

    def by_email(self, addr: str) -> int | None:
        """Кому из людей с ролью принадлежит адрес (в нижнем регистре) — или None."""
        if not addr:
            return None
        side = self._load_side(self.email_store)
        for o in self.owners:
            if (side.get(str(o)) or {}).get("address") == addr:
                return o
        for k, v in self._load().items():
            if v.get("role") in ROLES and (v.get("email") or {}).get("address") == addr:
                return int(k)
        return None

    def list(self) -> list[dict]:
        t, c, m = self._load_terms(), self._load_side(self.country_store), self._load_side(self.email_store)
        out = [{"id": o, "role": "owner", "name": "", "username": "", **({"terms": t[str(o)]} if str(o) in t else {}),
                **({"country": c[str(o)]} if str(o) in c else {}),
                **({"email": m[str(o)]} if str(o) in m else {})} for o in self.owners]
        out += [{"id": int(k), **v} for k, v in self._load().items()]
        return out


def expired(p: dict, now: float | None = None) -> bool:
    """Доступ закрыт: срок вышел (``access_until`` — приглашение v2; нет поля — бессрочно) или пространство на паузе
    (``paused``, 26.12). Одна проверка на роль, пространство и модели: забытой двери у паузы нет."""
    if p.get("paused"):
        return True
    u = p.get("access_until")
    return bool(u) and (time.time() if now is None else now) >= u


def allowed(role: str | None, need: str) -> bool:
    return bool(role) and RANK[role] >= RANK[need]


def claude_dir(data: Path, uid, owners) -> Path | None:
    """Папка Claude Code человека (создаётся с правами 0700). Владелец или непонятный ID — None: ``~/.claude``."""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return None
    if uid in owners or uid <= 0:
        return None
    d = data / "people" / str(uid) / "claude"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    for x in (d, d.parent, d.parent.parent):
        x.chmod(0o700)
    try:                                                # скрытие секретов — в каждой папке человека (secrets_guard)
        secrets_guard.install(d, out=None, files=str(data / secrets_guard.FILES_DIR))
        injection_guard.install(d, out=None)             # ловушки в данных и ПДн (GAS-16, слой 5)
    except (OSError, ValueError) as e:
        print(f"secrets_guard: {d}: {type(e).__name__}", file=sys.stderr, flush=True)
    return d


def home_of(w: dict, data: Path | None = None) -> Path | None:
    """Папка Claude Code окна — по отметке ``@gas_pult_by`` (кто открыл); без отметки — владельца (None).

    Окна владельца тоже помечаются его ID (для запасных — по его странам), но своей папки у него нет: отметка без
    папки — учётка владельца (None). Участнику папку создаёт ``claude_dir`` до запуска окна."""
    if w.get("space"):                                  # окно демо-пространства — его папка Claude (tenants.py)
        return tenants.paths(w["space"])["claude"]
    by = str(w.get("by") or "")
    d = (data or data_dir()) / "people" / by / "claude"
    return d if by.isdigit() and d.is_dir() else None
