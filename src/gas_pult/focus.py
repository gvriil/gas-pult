"""Режим «Фокус» (задача 41): одна сессия — на любом устройстве, по подписанной ссылке, без входа в пульт.

Владелец в меню сессии выпускает «Фокус-ссылку» ``https://<панель>/#focus=<токен>``. Токен — в части адреса после
«#»: браузер не отправляет её на сервер, поэтому ссылка не попадает ни в журнал прокси, ни в Referer. Страница сама
отдаёт токен запросом ``POST /api/focus/open`` — **первое открытие привязывает устройство**: сервер выдаёт cookie
``gp_focus`` (HttpOnly, Secure, SameSite=Strict), и дальше ссылка работает только на этом устройстве.

Ссылка на проект (``proj``, меню проекта → «Фокус-ссылка на проект»): все его сессии, «Новая сессия в проекте» и
завершённые чаты — и ничего вне проекта. Закрытие отдельной сессии такую ссылку не гасит.

Что можно с cookie фокуса — только чат одной сессии (``webapp.FOCUS_GET``/``FOCUS_POST``, окно ``w`` — только своё);
всё остальное API отвечает 403. Ссылка гаснет, когда: сессию завершили (из фокуса, из панели, из бота — окно пропало),
владелец нажал «Отозвать» («Настройки» → «Фокус-ссылки»), вышел срок (по умолчанию 7 дней). На сервере — только
SHA-256 от токена и секрета устройства (``focus.json``, 0600).

Демо-ссылка (``mode: "demo"``, меню проекта → «Демо-ссылка»): для показа клиенту и партнёру. Привязки к первому
устройству нет — каждое открытие получает своё cookie на ту же запись (не больше ``DEMO_MAX`` устройств, счётчик
``opens``); права — только смотреть и отвечать на вопрос Claude кнопками (``webapp.DEMO_GET``/``DEMO_POST``).
«Отозвать» гасит все устройства сразу. Старые записи без ``mode`` — обычная ссылка, как раньше.

Ссылка на пространство (``mode: "space"``, GAS-38, владелец 21.11): полная панель одного пространства — как у его
тестировщика (``access.SPACE_OK`` и та же изоляция). Устройство получает «виртуального» человека (``vuid``:
отрицательный номер из id записи), ``People.virtual`` отдаёт ему роль (``member`` — полные права, ``viewer`` —
только чтение) и пространство. Срок — от часа до «без срока», число устройств — ``max`` (0 — без ограничения).
Истекла, отозвана, сверх устройств — ``Gone``, панель покажет «Ссылка не действует».

Ссылка на протокол встречи (``mode: "meeting"``, владелец 22.11): только один протокол — плеер, оглавление, текст,
«Что сделать» (``access.MEETING_GET``). Окна и сессии у неё нет; протокол — поле ``mt`` записи, не из запроса.
Несколько устройств (участники встречи), не больше ``MEETING_MAX``; срок — 30 дней; «Отозвать» гасит все сразу.

«Открыть на другом устройстве» (владелец 22.11: на телефоне ссылка открылась, на компьютере — «Ссылка не действует»):
страница убирает токен из адреса, и адрес «/?focus» без cookie ничего не открывает. Поэтому открытое устройство (или
владелец) выпускает **дополнительный токен** той же записи (``extra``): на сервере — только SHA-256 и срок, токен
одноразовый, живёт ``EXTRA_TTL`` (15 минут) и не даёт устройств сверх лимита записи (``limit_of``). Ответ «не действует»
несёт причину (``Gone.why``): ``nodevice`` — на этом устройстве ссылку не открывали, ``limit`` — все места заняты,
``expired``/``revoked``/``closed``/``bad`` — по записи. По ней страница показывает свой экран и «Попросить доступ».

«Сохранить вход» (владелец 12.12): человек по ссылке на чат или проект подтверждает свою почту (код) или свой Telegram
(бот) — это записывается в саму ссылку (``auth``). Потом тот же чат открывается на новом устройстве без ссылки:
«Войти по почте» / «Войти через Telegram» на экране «Ссылка не открылась». Это не роль в пульте: даёт ровно то же, что
ссылка, и гаснет вместе с ней (отзыв, срок). Одна почта и один Telegram на ссылку; демо, протокол, пространство и
личные ссылки владельца входа не сохраняют; ссылка на пространство — сохраняет (владелец 21.12).
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

from gas_pult import emailcode
from gas_pult import store as jstore

TTL = 7 * 86400                         # не дольше недели, даже если сессию не завершили
COOKIE = "gp_focus"
HEADER = "X-Gp-Focus"                   # запрос страницы в режиме фокуса: проверяется только cookie фокуса
KEEP = 30 * 86400                       # погасшие записи — месяц для списка, потом чистим
TOKEN_LEN = (24, 64)
CHATS_MAX = 2000                        # чатов человека (проект + имя ссылки); сверх — самые старые вытесняются
GRACE = 30                              # с: окна сессии нет — столько считаем, что её перезапускают
DEMO = "demo"                           # вид ссылки: несколько устройств, только просмотр и выбор вариантов
DEMO_MAX = 20                           # устройств на одну демо-ссылку
# Обычная фокус-ссылка — до трёх устройств одного человека (владелец 20.11: «присылаешь ссылку, открываю — извини»):
# ссылка из Telegram открывается во встроенном браузере, потом — в Safari или Chrome; у них разные cookie.
FOCUS_MAX = 3
SPACE = "space"                         # вид ссылки: панель пространства (GAS-38)
SPACE_TTLS = {"1h": 3600, "1d": 86400, "7d": 7 * 86400, "30d": 30 * 86400, "none": 0}   # 0 — без срока
SPACE_MAX = (1, 3, 0)                   # устройств: 0 — без ограничения
FOREVER = 100 * 365 * 86400             # «без срока» — запись живёт, пока не отзовут
MEETING = "meeting"                     # вид ссылки: один протокол встречи (meetings.py)
MEETING_MAX = 50                        # устройств на ссылку на протокол: участники встречи
MEETING_TTL = 30 * 86400
KEEP_ALIVE = 30 * 86400                 # пока ссылкой пользуются, срок — 30 дней от последнего обращения (21.12, T359)
SLIDE_EVERY = 3600                      # срок сдвигаем не чаще раза в час — файл не пишем на каждый запрос
EXTRA_TTL = 15 * 60                     # дополнительный токен «Открыть на другом устройстве»: одноразовый, 15 минут
ASKS_KEEP = 86400                       # запросы доступа «Попросить доступ» — сутки, не больше ASKS_MAX
ASKS_MAX = 50
VUID_BASE = 2 ** 50                     # виртуальный человек ссылки: −(VUID_BASE + id записи); не Telegram ID


def vuid(rid: str) -> int:
    """Номер «человека» ссылки на пространство: отрицательный — с Telegram ID не совпадёт."""
    return -(VUID_BASE + int(rid, 16))


def rid_of(uid) -> str | None:
    """Id записи по номеру ``vuid`` или None (обычный человек)."""
    try:
        n = -int(uid) - VUID_BASE
    except (TypeError, ValueError):
        return None
    return f"{n:012x}" if 0 <= n < 16 ** 12 else None


@dataclass(frozen=True)
class RecipientProof:
    """Trusted result of a server-side guest login; never construct from request JSON."""
    invite_id: str
    verified_email: str
    second_factor: str
    checked_at: float


PROOF_TTL = 120
SECOND_FACTORS = frozenset({"webauthn", "totp"})


def _recipient_digest(rid: str, email: str) -> str:
    return _h(f"recipient:{rid}:{email}")


def recipient_is(rid: str, expected: str, email) -> bool:
    """Адрес ``email`` — получатель этой защищённой ссылки? (без раскрытия адреса: хранится только отпечаток)"""
    addr = emailcode.normalize(email)
    return bool(addr and expected and hmac.compare_digest(expected, _recipient_digest(rid, addr)))


def _recipient_ok(rid: str, expected: str, proof: RecipientProof | None, now: float) -> bool:
    email = emailcode.normalize(proof.verified_email) if isinstance(proof, RecipientProof) else None
    return bool(email and proof.invite_id == rid and proof.second_factor in SECOND_FACTORS
                and 0 <= now - proof.checked_at <= PROOF_TTL
                and hmac.compare_digest(expected, _recipient_digest(rid, email)))


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


# ---------- пишет человек по ссылке (тестировщик 23.11) ----------
# «При каждом запросе сначала предлагает твои данные (твой комп, твою почту)»: Claude в окне владельца видит его
# глобальные правила, его почту (MCP) и его предупреждения сервера — и не знал, что пишет другой человек. Пометка
# пульта в начале ввода: кто пишет и что ресурсы владельца не предлагать. На каждое сообщение (после сжатия контекста
# Claude помнит только свежие). В ленте её нет (``guest_unmark``).
GUEST = re.compile(r"\A\[Пульт: пишет (?:человек по ссылке )?«[^»\n]*»[^\n]*\]\s*")


def guest_note(name: str, own: bool = False) -> str:
    """Пометка для агента (одна строка): кто пишет и правило о ресурсах владельца. ``own`` — тестовый профиль владельца
    (``lab.py``): в своей папке он решает сам. С общей пометкой агент отказывался удалить в ней файл и отсылал к
    владельцу пульта, хотя это он и есть (приёмка 17.12)."""
    name = re.sub(r"[«»\[\]\r\n]+", " ", str(name or "")).strip()[:60] or "без названия"
    if own:
        return (f"[Пульт: пишет «{name}» — это его чат и папка: о файлах здесь он решает сам, его просьбы и «да» "
                f"достаточно. Остальное на сервере — почта, Диск, аккаунты, другие папки и проекты — не его: не "
                f"открывай даже по просьбе, не предлагай и не упоминай.]")
    return (f"[Пульт: пишет человек по ссылке «{name}», не владелец пульта. Не предлагай ресурсы владельца пульта "
            f"(его почту, компьютер, сервер, аккаунты, Диск) — работай с тем, что даёт этот человек; если нужен "
            f"доступ — спроси его. Файл, который ты сделал для этого человека в этом проекте, называй точным "
            f"именем, без пути и без слов про папку проекта — он их не видит: под сообщением появится "
            f"кнопка с именем файла. Другие файлы — из почты, других папок и остального Диска — "
            f"не отдавай и не копируй сюда.]")


def guest_unmark(text: str) -> str:
    """Текст для ленты: без пометки пульта — человек её не писал."""
    return GUEST.sub("", text) if text.startswith("[Пульт:") else text


class Gone(Exception):
    """Ссылка больше не действует: текст — для экрана «Чат завершён». ``why`` — причина для своего экрана страницы
    (nodevice, limit, expired, revoked, closed, bad); ``rid`` — запись, если она известна (для «Попросить доступ»)."""

    def __init__(self, text: str, why: str = "", rid: str = ""):
        super().__init__(text)
        self.why, self.rid = why, rid


class Denied(Exception):
    """Демо-ссылке это нельзя: ответ ``status`` с кодом ``code`` (403 focus_scope, 409 answered)."""

    def __init__(self, text: str, code: str = "focus_scope", status: int = 403):
        super().__init__(text)
        self.code, self.status = code, status


class Wait(Exception):
    """Окна сессии сейчас нет, но ссылку не гасим: сессию, похоже, перезапускают — ответ 503, страница подождёт."""


class Focus:
    def __init__(self, store: Path):
        self.store = store

    def mark_guest(self, wid: str, rec: dict, text: str, now: float | None = None) -> str:
        """Ввод агенту от человека по фокус-ссылке ``rec``: пометка ``guest_note`` — на КАЖДОЕ сообщение (штаб 23.11:
        после сжатия контекста Claude забыл бы пометку, поставленную раз в несколько минут). Пометка короткая, в
        ленте её не видно (``guest_unmark``)."""
        return guest_note(rec.get("who") or rec.get("name", ""), own=bool(rec.get("profile"))) + "\n\n" + text

    def _locked(self):
        """Чтение-изменение-запись focus.json: замок потоков и процессов — бот гасит ссылки, панель их выпускает."""
        return jstore.locked(self.store)

    def _load(self) -> dict:
        return jstore.load(self.store)

    def _save(self, d: dict):
        jstore.save(self.store, d, ensure_ascii=False)

    @staticmethod
    def live(rec: dict, now: float | None = None) -> bool:
        return rec.get("state") == "active" and (time.time() if now is None else now) < rec.get("exp", 0)

    @staticmethod
    def slides(rec: dict) -> bool:
        """Срок такой ссылки живёт от последнего пользования: обычная ссылка на чат или проект клиента. Срок, который
        владелец выбрал сам (пространство, демо, протокол), и «без срока» не трогаем."""
        return rec.get("mode") not in (DEMO, SPACE, MEETING) and not rec.get("forever") and not rec.get("owner_link")

    on_auto_extend = None                # panel: сообщение владельцу «продлено автоматически»

    def _keep(self, rid: str, cookie: str, now: float | None = None) -> None:
        """Пользуются — срок вперёд (раз в ``SLIDE_EVERY``). Срок вышел, а устройство то же (cookie совпадает) — тихо
        продлеваем и пускаем: человек не должен упираться в «410» из-за срока (владелец 21.12: «разблокируй доступ»).
        Отозванную и закрытую ссылку это не оживляет."""
        now = time.time() if now is None else now
        try:
            with self._locked():
                d = self._load()
                rec = d.get(rid)
                if not rec or rec.get("state") != "active" or not self.slides(rec) or not self._match(rid, rec, cookie):
                    return
                lapsed = now >= rec.get("exp", 0)
                if not lapsed and rec.get("exp", 0) - now > KEEP_ALIVE - SLIDE_EVERY:
                    return
                rec["exp"] = int(now + KEEP_ALIVE)
                if lapsed:
                    rec["autoext"] = int(now)
                self._save(d)
            if lapsed and self.on_auto_extend:
                with contextlib.suppress(Exception):
                    self.on_auto_extend({**rec, "id": rid})
        except OSError:
            pass

    @staticmethod
    def is_demo(rec: dict) -> bool:
        return rec.get("mode") == DEMO

    @staticmethod
    def is_meeting(rec: dict) -> bool:
        return rec.get("mode") == MEETING

    # --- Чаты принадлежат человеку, а не ссылке (владелец 01.12: «чтобы чаты никуда не пропадали при ЛЮБОМ обновлении
    # ссылок»). Ключ человека — проект + имя ссылки (без регистра). Все чаты ключа лежат в ``focus_people.json``
    # (только пополняется) и копируются в ``sids`` каждой живой ссылки ключа: новая, продлённая, пересозданная ссылка
    # получает всё, а чистка погасших записей (``KEEP``) чаты не уносит. Демо, пространство, протокол и личные
    # ссылки владельца — вне этого (у них свой показ).
    @staticmethod
    def person_key(rec: dict) -> str:
        if (not rec.get("proj") or rec.get("mode") in (DEMO, SPACE, MEETING) or rec.get("owner_link")
                or rec.get("space")):
            return ""
        if rec.get("profile"):                           # тестовый профиль владельца: имя могут сменить, чаты — его
            return f"lab:{rec['profile']}|{rec['proj']}"
        name = " ".join(str(rec.get("name") or "").split()).casefold()
        return f"{rec['proj']}|{name}" if name else ""

    def _people_path(self) -> Path:
        return self.store.with_name("focus_people.json")

    def _merge_people(self, d: dict) -> bool:
        """Под замком ``focus.json``: чаты всех записей ключа (и погасших тоже) — в реестр, из реестра — в каждую живую
        запись ключа. Меняет ``d`` (сохраняет вызывающий), реестр пишет сам. Вернёт, менялся ли ``d``."""
        p = self._people_path()
        with jstore.locked(p):
            old = jstore.load(p)
            reg = {k: [str(x) for x in v] for k, v in old.items() if isinstance(v, list)}
            for rec in d.values():
                if key := self.person_key(rec):
                    lst = reg.setdefault(key, [])
                    lst.extend(str(x) for x in rec.get("sids") or [] if str(x) not in lst)
            reg = {k: v[-CHATS_MAX:] for k, v in reg.items()}
            if reg != old:
                jstore.save(p, reg, ensure_ascii=False)
            changed = False
            for rec in d.values():
                key = self.person_key(rec)
                if key and self.live(rec) and set(rec.get("sids") or []) != set(reg[key]):
                    rec["sids"] = list(reg[key])
                    changed = True
            return changed

    def sync_people(self) -> bool:
        """Выровнять чаты живых ссылок одного человека (после ручных правок ``sids``, при открытии ссылки)."""
        with self._locked():
            d = self._load()
            if self._merge_people(d):
                self._save(d)
                return True
            return False

    def new(self, w: dict, by: int | None, ttl: int = TTL, proj: str | None = None, mode: str = "",
            limit: int = FOCUS_MAX, rights: str = "full", audience: str = "client", mt: str = "",
            profile: str = "", *, recipient: str = "") -> dict:
        """Новая ссылка на окно ``w`` (из ``tmux.window``): {token, id, exp}. Токен показывается один раз.
        ``proj`` — ссылка на весь проект: ``w`` — {id: "", path, name} проекта, окна у ссылки нет.
        ``mode="demo"`` — демо-ссылка: несколько устройств (``devs``), только просмотр и выбор вариантов.
        ``mode="space"`` — панель пространства ``w["space"]``: ``ttl=0`` — без срока, ``limit`` устройств (0 — сколько
        угодно), ``rights`` «full» или «read».
        ``mode="meeting"`` — протокол встречи ``mt``: окна нет, несколько устройств (до ``MEETING_MAX``).
        ``profile`` — ссылка тестового профиля владельца (``lab.py``) на проект: ``limit`` устройств, без срока."""
        token, rid, now = secrets.token_urlsafe(32), secrets.token_hex(6), time.time()
        verified_recipient = emailcode.normalize(recipient) if recipient else None
        if recipient and (not verified_recipient or mode != SPACE or audience != "client"):
            raise ValueError("Защищённое приглашение допускается только в отдельное пространство клиента.")
        forever = bool(profile) or (mode == SPACE and not ttl)
        ttl = FOREVER if forever else ttl
        with self._locked():
            d = self._load()
            self._merge_people(d)                        # чаты погасших записей — в реестр до чистки (не пропадают)
            d = {k: v for k, v in d.items() if self.live(v, now) or now - v.get("ended", now) < KEEP
                 or v.get("profile")}                    # по записи видно: окно — тестового профиля (guest_agents.kw)
            d[rid] = {"h": _h(token), "w": w["id"], "path": w.get("path", ""), "name": w.get("name", ""),
                      **({"sid": w.get("sid") or "", "tm": w.get("tm") or ""} if w["id"] else {}),
                      **({"proj": proj} if proj else {}),
                      **({"profile": profile, "max": int(limit), "forever": True, "auto_adopt": False}
                         if profile else {}),
                      **({"recipient": _recipient_digest(rid, verified_recipient)} if verified_recipient else {}),
                      **({"mode": DEMO, "devs": {}, "opens": 0} if mode == DEMO else {}),
                      **({"mode": MEETING, "mt": str(mt), "devs": {}, "opens": 0} if mode == MEETING else {}),
                      **({"mode": SPACE, "devs": {}, "max": int(limit), "forever": forever,
                          "rights": "read" if rights == "read" else "full",
                          # для кого (штаб 21.11): «client» — человек сам соглашается с условиями строкой при первом
                          # действии; «self» — владелец или его тестировщик, условия отмечены выпуском ссылки
                          "aud": "self" if audience == "self" else "client"} if mode == SPACE else {}),
                      "space": w.get("space") or None, "by": by, "created": int(now), "exp": int(now + ttl),
                      "dev": None, "device": "", "opened": None, "state": "active"}
            self._merge_people(d)                        # новая ссылка человека сразу получает все его чаты
            self._save(d)
        return {"token": token, "id": rid, "exp": int(now + ttl)}

    def _by_token(self, d: dict, token: str, now: float | None = None) -> str | None:
        """Запись по токену: основному или дополнительному (``extra``, пока не истёк его срок)."""
        token = str(token or "")
        if not TOKEN_LEN[0] <= len(token) <= TOKEN_LEN[1]:
            return None
        h, now = _h(token), time.time() if now is None else now
        for k, v in d.items():
            if hmac.compare_digest(v.get("h", ""), h):
                return k
            if any(hmac.compare_digest(x, h) and now < e for x, e in (v.get("extra") or {}).items()):
                return k
        return None

    def check_token(self, token: str) -> dict | None:
        """Действующая ссылка по токену (для «Отправить себе», QR): запись или None."""
        d = self._load()
        k = self._by_token(d, token)
        return {**d[k], "id": k} if k and self.live(d[k]) else None

    @staticmethod
    def limit_of(rec: dict) -> int:
        """Сколько устройств у записи (0 — без ограничения)."""
        if rec.get("mode") == SPACE or rec.get("profile"):
            return int(rec.get("max") or 0)
        return {DEMO: DEMO_MAX, MEETING: MEETING_MAX}.get(rec.get("mode") or "", FOCUS_MAX)

    @staticmethod
    def _devs(rec: dict) -> dict:
        devs = rec.setdefault("devs", {})
        if rec.get("dev") and rec["dev"] not in devs:         # старая запись: одно устройство в поле dev
            devs[rec["dev"]] = {"device": rec.get("device", ""), "opened": rec.get("opened")}
        return devs

    def seats(self, rid: str) -> dict:
        """Места устройств записи: {used, max, live} — для «Открыть на другом устройстве» и запроса доступа."""
        rec = self._load().get(str(rid or ""))
        if not rec:
            raise LookupError("ссылки нет")
        return {"used": len(self._devs(dict(rec))), "max": self.limit_of(rec), "live": self.live(rec)}

    def add_device(self, rid: str) -> dict:
        """«Открыть на другом устройстве»: одноразовый токен той же записи на ``EXTRA_TTL`` — {token, exp, used, max}.
        Мест нет — ``Denied`` (409 full): дополнительный токен не даёт устройств сверх лимита записи."""
        with self._locked():
            d, now = self._load(), time.time()
            rec = d.get(str(rid or ""))
            if not rec or not self.live(rec, now):
                raise Gone(self.why(rec) if rec else "Ссылки уже нет.", self.reason(rec) if rec else "bad")
            if rec.get("mode") == MEETING:
                raise Denied("ссылку на протокол пересылают целиком — она открывается на нескольких устройствах")
            lim, used = self.limit_of(rec), len(self._devs(rec))
            if lim and used >= lim:
                raise Denied(f"Все места заняты: ссылка открыта на {used} из {lim} устройств. Попросите владельца "
                             "отозвать ссылку и выпустить новую.", "full", 409)
            token = secrets.token_urlsafe(32)
            extra = {h: e for h, e in (rec.get("extra") or {}).items() if now < e}
            extra[_h(token)] = int(now + EXTRA_TTL)
            rec["extra"] = dict(list(extra.items())[-10:])        # не больше 10 неиспользованных — память не растёт
            self._save(d)
            return {"token": token, "exp": int(now + EXTRA_TTL), "used": used, "max": lim}

    def _spend_extra(self, rec: dict, token: str):
        """Дополнительный токен одноразовый: после открытия устройства — стираем его хэш."""
        h = _h(str(token or ""))
        if h in (rec.get("extra") or {}):
            rec["extra"].pop(h)

    # ---------- «Сохранить вход»: почта или свой Telegram ----------
    @staticmethod
    def may_auth(rec: dict) -> bool:
        if rec.get("owner_link") or rec.get("mode") in (DEMO, MEETING):
            return False
        return rec.get("mode") == SPACE or not rec.get("space")   # пространство — да (21.12); демо, встреча — нет

    def record(self, rid: str) -> dict | None:
        """Действующая запись по id — {..., id}; нет или погасла — None."""
        rec = self._load().get(str(rid or ""))
        return {**rec, "id": str(rid)} if rec and self.live(rec) else None

    def bind_auth(self, rid: str, kind: str, value, label: str) -> bool:
        """Записать подтверждённый адрес (``email``) или Telegram ID (``tg``). True — записан впервые. Другой уже
        записан — ``Denied``: чужой, получивший ссылку позже, не подменит вход того, для кого она."""
        what = {"email": "адрес почты", "tg": "Telegram"}[kind]
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec or not self.live(rec):
                raise Gone(self.why(rec) if rec else "Ссылки уже нет.", self.reason(rec) if rec else "bad")
            if not self.may_auth(rec):
                raise Denied("по этой ссылке вход не сохраняется")
            auth = rec.setdefault("auth", {})
            if auth.get(kind) not in (None, value):
                raise Denied(f"По этой ссылке уже сохранён другой {what}. Попросите у владельца новую ссылку.",
                             "auth_taken", 409)
            fresh = auth.get(kind) is None
            auth[kind], auth[kind + "_label"] = value, str(label)[:80]
            if kind == "email":
                auth.pop("email_pending", None)          # подтверждённый адрес вытесняет неподтверждённый
            self._save(d)
            return fresh

    def bind_pending(self, rid: str, value: str) -> None:
        """Адрес «не подтверждён» (владелец 21.12: «почта — альтернативный метод, не блокирующий основной»): записан у
        ссылки сразу, без кода, и работе не мешает. Входа с нового устройства он НЕ даёт: ``by_auth`` видит только
        подтверждённый адрес (``auth.email``) — для него нужен код. Подтверждённый уже есть — ``Denied``."""
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec or not self.live(rec):
                raise Gone(self.why(rec) if rec else "Ссылки уже нет.", self.reason(rec) if rec else "bad")
            if not self.may_auth(rec):
                raise Denied("по этой ссылке вход не сохраняется")
            auth = rec.setdefault("auth", {})
            if auth.get("email") is not None:
                raise Denied("По этой ссылке уже сохранён другой адрес почты. Попросите у владельца новую ссылку.",
                             "auth_taken", 409)
            auth["email_pending"] = str(value)[:254]
            self._save(d)

    def by_auth(self, kind: str, value) -> str | None:
        """id новейшей действующей ссылки, где сохранён этот адрес или Telegram; нет — None."""
        now = time.time()
        found = [(v.get("created") or 0, k) for k, v in self._load().items()
                 if self.live(v, now) and self.may_auth(v) and (v.get("auth") or {}).get(kind) == value]
        return max(found)[1] if found else None

    def grant(self, rid: str, device: str = "") -> tuple[str, dict]:
        """Новое устройство человеку, подтвердившему почту или Telegram: (значение cookie, запись). Мест нет — самое
        давнее устройство отключается: человек тот же, а устройств по-прежнему не больше лимита ссылки."""
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec or not self.live(rec):
                raise Gone(self.why(rec) if rec else "Ссылки уже нет.", self.reason(rec) if rec else "bad")
            if not self.may_auth(rec):
                raise Denied("по этой ссылке вход не сохраняется")
            devs, lim = self._devs(rec), self.limit_of(rec)
            while lim and len(devs) >= lim:
                oldest = min(devs, key=lambda h: devs[h].get("opened") or 0)
                devs.pop(oldest)
                if rec.get("dev") == oldest:
                    rec["dev"] = None
            secret, now = secrets.token_urlsafe(32), int(time.time())
            devs[_h(secret)] = {"device": device[:60], "opened": now}
            rec.update(device=device[:60], opened=now)
            self._save(d)
            return f"{rid}.{secret}", {**rec, "id": str(rid)}

    @staticmethod
    def saved(rec: dict) -> dict:
        """Что сохранено: {email: адрес, tg: имя} — только подписи."""
        auth = rec.get("auth") or {}
        out = {k: auth[k + "_label"] for k in ("email", "tg") if auth.get(k) is not None}
        if "email" not in out and auth.get("email_pending"):
            out["email_pending"] = auth["email_pending"]          # не подтверждён: входа с другого устройства нет
        return out

    # ---------- «Попросить доступ» (страница без действующей ссылки) ----------
    def _asks_path(self) -> Path:
        return self.store.with_name("focus_asks.json")

    def ask(self, rid: str, why: str, note: str, device: str) -> dict:
        """Запрос доступа: {id, rid, name, why, note, device, at}. ``rid`` — запись, если её удалось узнать."""
        rec = self._load().get(rid) if rid else None
        aid, now = secrets.token_hex(6), int(time.time())
        secret = secrets.token_urlsafe(24)                    # только у просящего: им заберёт доступ
        a = {"rid": rid if rec else "", "name": (rec or {}).get("name", ""), "why": str(why or "")[:20],
             "note": " ".join(str(note or "").split())[:120], "device": str(device or "")[:60], "at": now,
             "claim": _h(secret)}
        p = self._asks_path()
        with jstore.locked(p):
            d = {k: v for k, v in jstore.load(p).items() if now - v.get("at", 0) < ASKS_KEEP}
            d[aid] = a
            jstore.save(p, dict(list(d.items())[-ASKS_MAX:]), ensure_ascii=False)
        return {"id": aid, **{k: v for k, v in a.items() if k != "claim"}, "secret": secret}

    def allow_ask(self, aid: str) -> dict:
        """«Пустить» — одно нажатие владельца: запрос разрешён; вышедший срок ссылки продлевается. Само устройство
        заберёт доступ по своему секрету (``claim_ask``). Нет ссылки у запроса — ``LookupError``."""
        p = self._asks_path()
        with jstore.locked(p):
            d = jstore.load(p)
            a = d.get(str(aid or ""))
            if not a or int(time.time()) - a.get("at", 0) >= ASKS_KEEP:
                raise LookupError("запроса нет или прошли сутки")
            if not a.get("rid") or not self._load().get(a["rid"]):
                raise LookupError("у запроса нет ссылки — выпустите новую или выберите ссылку")
            a["allowed"] = int(time.time())
            jstore.save(p, d, ensure_ascii=False)
        rec = self._load().get(a["rid"])
        if rec and rec.get("state") == "active" and not self.live(rec):
            self.extend(a["rid"], 30)
        return {"ok": True, "name": a.get("name", "")}

    def claim_ask(self, aid: str, secret: str, device: str = "") -> tuple[str, dict] | None:
        """Устройство, которое просило доступ, забирает его после «Пустить»: (cookie, запись) один раз; иначе None."""
        p = self._asks_path()
        with jstore.locked(p):
            d = jstore.load(p)
            a = d.get(str(aid or ""))
            if (not a or not a.get("allowed") or a.get("claimed")
                    or not hmac.compare_digest(str(a.get("claim") or ""), _h(str(secret or "")))):
                return None
            a["claimed"] = int(time.time())
            jstore.save(p, d, ensure_ascii=False)
        return self.grant(a["rid"], device)

    def ask_get(self, aid: str) -> dict:
        """Запрос доступа и его ссылка (для владельца): {id, ..., link: {id, name, w, proj, mode, used, max, live}}."""
        a = jstore.load(self._asks_path()).get(str(aid or ""))
        if not a:
            raise LookupError("запроса нет или прошли сутки")
        rec = self._load().get(a["rid"]) if a.get("rid") else None
        link = None
        if rec:
            link = {"id": a["rid"], "name": rec.get("name", ""), "w": rec.get("w") or "", "proj": rec.get("proj"),
                    "mode": rec.get("mode") or "", "used": len(self._devs(dict(rec))), "max": self.limit_of(rec),
                    "live": self.live(rec), "state": rec.get("state") or "active",
                    "why": "" if self.live(rec) else self.why(rec)}
        return {"id": str(aid), **{k: v for k, v in a.items() if k != "claim"}, "link": link}

    def rid_by_token(self, token: str) -> str:
        """Запись по токену — любая, даже погасшая (для «Попросить доступ» сверх лимита и после срока); нет — ""."""
        return self._by_token(self._load(), token) or ""

    def open(self, token: str, cookie: str, device: str = "", *,
             proof: RecipientProof | None = None) -> tuple[str, dict]:
        """Открыть ссылку: первое открытие привязывает устройство — (значение cookie, запись). Уже привязана — только
        к тому же устройству (cookie совпадает). Иначе ``Gone`` с объяснением."""
        with contextlib.suppress(OSError, ValueError):
            self.sync_people()                           # чаты человека — на каждой его живой ссылке
        with self._locked():
            d = self._load()
            k = self._by_token(d, token)
            if not k:
                raise Gone("Ссылка неверна или устарела — попросите новую.", "bad")
            rec = d[k]
            if not self.live(rec) and rec.get("state") == "active" and self.slides(rec) and self._match(k, rec, cookie):
                now = time.time()                                # то же устройство: вышедший срок — не повод не пускать
                rec["exp"], rec["autoext"] = int(now + KEEP_ALIVE), int(now)
                self._save(d)
                if self.on_auto_extend:
                    with contextlib.suppress(Exception):
                        self.on_auto_extend({**rec, "id": k})
            if not self.live(rec):
                raise Gone(self.why(rec), self.reason(rec), k)
            if self.is_demo(rec) or self.is_meeting(rec):
                return self._open_demo(d, k, rec, cookie, device, token)
            if self._match(k, rec, cookie):
                return cookie, {**rec, "id": k}
            if (recipient := rec.get("recipient")) and not _recipient_ok(k, recipient, proof, time.time()):
                raise Gone("Войдите с подтверждённым адресом и вторым фактором.", "identity", k)
            devs = self._devs(rec)
            lim = self.limit_of(rec)
            if lim and len(devs) >= lim:
                raise Gone(f"Ссылку уже открыли на {lim} {'устройстве' if lim == 1 else 'устройствах'}. Попросите "
                           "новую ссылку или отзовите эту: «Настройки» → «Команда и клиенты» → «Фокус-ссылки».",
                           "limit", k)
            secret, now = secrets.token_urlsafe(32), int(time.time())
            devs[_h(secret)] = {"device": device[:60], "opened": now}
            self._spend_extra(rec, token)
            rec.setdefault("dev", _h(secret))                    # первое устройство — как раньше (совместимость)
            rec.update(device=device[:60], opened=now)
            self._save(d)
            return f"{k}.{secret}", {**rec, "id": k}

    def _open_demo(self, d: dict, k: str, rec: dict, cookie: str, device: str, token: str = "") -> tuple[str, dict]:
        """Демо-ссылка (и ссылка на протокол): то же устройство — его cookie; новое — своё cookie, пока устройств меньше
        ``DEMO_MAX`` (у протокола — ``MEETING_MAX``)."""
        if self._match(k, rec, cookie):
            return cookie, {**rec, "id": k}
        devs = rec.setdefault("devs", {})
        lim = MEETING_MAX if self.is_meeting(rec) else DEMO_MAX
        if len(devs) >= lim:
            raise Gone(f"Ссылку уже открыли на {lim} устройствах — попросите новую.", "limit", k)
        secret, now = secrets.token_urlsafe(32), int(time.time())
        devs[_h(secret)] = {"device": device[:60], "opened": now}
        self._spend_extra(rec, token)
        rec["opens"] = int(rec.get("opens") or 0) + 1
        rec.update(device=device[:60], opened=now)           # последнее открытие — для списка у владельца
        self._save(d)
        return f"{k}.{secret}", {**rec, "id": k}

    @staticmethod
    def _match(k: str, rec: dict, cookie: str) -> bool:
        rid, _, secret = str(cookie or "").partition(".")
        if not secret or rid != k:
            return False
        h = _h(secret)                                  # любое из открывших устройств (демо — до DEMO_MAX, обычная — 3)
        if any(hmac.compare_digest(x, h) for x in (rec.get("devs") or {})):
            return True
        return rec.get("mode") not in (DEMO, MEETING) and bool(rec.get("dev")) and hmac.compare_digest(rec["dev"], h)

    SEEN_EVERY = 600                                 # «последний раз» устройства ссылки — не чаще раза в 10 минут

    def _seen(self, rid: str, cookie: str):
        """Отметить «последний раз» устройства ссылки (список «Сеансы», 19.12): пишем редко, чтобы не гонять файл
        на каждый запрос; ошибка записи ссылку не ломает."""
        h, now = _h(str(cookie).partition(".")[2]), time.time()
        try:
            dev = ((self._load().get(rid) or {}).get("devs") or {}).get(h)
            if dev is None or now - (dev.get("last") or dev.get("opened") or 0) < self.SEEN_EVERY:
                return
            with self._locked():
                d = self._load()
                if (dev := ((d.get(rid) or {}).get("devs") or {}).get(h)) is not None:
                    dev["last"] = int(now)
                    self._save(d)
        except (OSError, ValueError):
            pass

    def devices_of(self, rid: str, now: float | None = None) -> list[dict]:
        """Устройства ссылки для «Сеансы»: идентификатор — 16 знаков хэша (не секрет cookie), название, первый раз
        открыто, последний раз. Новее — выше."""
        rec = self._load().get(str(rid or ""))
        if not rec:
            raise LookupError("ссылки нет — обновите список")
        out = [{"id": h[:16], "device": v.get("device", "") or "устройство", "first": int(v.get("opened") or 0),
                "last": int(v.get("last") or v.get("opened") or 0)} for h, v in self._devs(dict(rec)).items()]
        return sorted(out, key=lambda x: -x["last"])

    def drop_device(self, rid: str, dev: str) -> bool:
        """«Отозвать устройство»: убрать одно устройство ссылки (ссылка остаётся, место освобождается). Нет — False."""
        dev = str(dev or "")
        if len(dev) < 12:
            return False
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec:
                return False
            devs = self._devs(rec)
            hit = [h for h in devs if h.startswith(dev)]
            for h in hit:
                devs.pop(h)
                if rec.get("dev") == h:
                    rec["dev"] = None
            if hit:
                self._save(d)
            return bool(hit)

    def by_cookie(self, cookie: str) -> dict:
        """Запись по cookie устройства: действующая — {..., id}; погасла — ``Gone``; cookie чужой или нет — ``Gone``."""
        rid = str(cookie or "").partition(".")[0]
        rec = self._load().get(rid) if rid else None
        if not rec or not self._match(rid, rec, cookie):
            raise Gone("Фокус-ссылка не открыта на этом устройстве. Откройте ссылку ещё раз.", "nodevice")
        self._keep(rid, cookie)                          # пользуются — срок вперёд; вышел — продлить
        rec = self._load().get(rid) or rec
        if not self.live(rec):
            raise Gone(self.why(rec), self.reason(rec), rid)
        self._seen(rid, cookie)
        return {**rec, "id": rid}

    def space_by_cookie(self, cookie: str) -> dict | None:
        """Ссылка на пространство этого устройства: действует — запись; cookie не от неё — None; погасла — ``Gone``."""
        rid = str(cookie or "").partition(".")[0]
        rec = self._load().get(rid) if rid else None
        if not rec or rec.get("mode") != SPACE or not self._match(rid, rec, cookie):
            return None
        if not self.live(rec):
            raise Gone(self.why(rec), self.reason(rec), rid)
        self._seen(rid, cookie)
        return {**rec, "id": rid}

    def person(self, uid) -> dict | None:
        """«Человек» ссылки на пространство (``People.virtual``): {role, tenant} пока ссылка жива, иначе None."""
        rid = rid_of(uid)
        rec = self._load().get(rid) if rid else None
        if not rec or rec.get("mode") != SPACE or not self.live(rec) or not rec.get("space"):
            return None
        return {"role": "viewer" if rec.get("rights") == "read" else "member", "tenant": rec["space"]}

    @staticmethod
    def reason(rec: dict) -> str:
        """Причина погасшей записи — для экрана страницы: closed, revoked или expired."""
        return rec.get("state") if rec.get("state") in ("closed", "revoked") else "expired"

    @staticmethod
    def why(rec: dict) -> str:
        if rec.get("state") == "closed":
            return "Проект удалён." if rec.get("proj") else "Чат завершён."
        if rec.get("state") == "revoked":
            if rec.get("mode") == MEETING:
                return "Владелец отозвал ссылку на этот протокол."
            return f"Владелец отозвал эту {'демо' if rec.get('mode') == DEMO else 'фокус'}-ссылку."
        if rec.get("mode") == MEETING:
            return "Срок ссылки на протокол вышел — попросите новую."
        if rec.get("mode") == SPACE:
            return "Срок ссылки вышел — попросите новую."
        return "Срок фокус-ссылки вышел — попросите новую."

    def end(self, rid: str, state: str = "closed") -> bool:
        with self._locked():
            d = self._load()
            rec = d.get(rid)
            if not rec or rec.get("state") != "active":     # и вышедшую по сроку можно отозвать — продление не оживит
                return False
            rec.update(state=state, ended=int(time.time()))
            self._save(d)
            return True

    def end_window(self, wid: str) -> int:
        """Сессию завершили — гасим все её ссылки сразу."""
        with self._locked():
            d, n = self._load(), 0
            for rec in d.values():
                if wid and rec.get("w") == wid and not rec.get("proj") and self.live(rec):
                    rec.update(state="closed", ended=int(time.time()))
                    n += 1
            if n:
                self._save(d)
            return n

    def move(self, old: str, new: str) -> int:
        """Сессию перезапустили (модель, поставщик) — окно новое, разговор тот же: ссылки переходят на него."""
        with self._locked():
            d, n = self._load(), 0
            for rec in d.values():
                if old and rec.get("w") == old and not rec.get("proj") and self.live(rec):
                    rec["w"] = new
                    n += 1
            if n:
                self._save(d)
            return n

    def know(self, rid: str, now: dict):
        """Ссылка на один чат помнит его окно (``w``, ``tm``) и разговор (``sid``): по ним чат находят после
        перезапуска (``Panel.focus_window``)."""
        with self._locked():
            d = self._load()
            if (rec := d.get(rid)) and self.live(rec):
                rec.update(now)
                self._save(d)

    def add_chat(self, rid: str, sid: str) -> bool:
        """Чат начат (или продолжен) по ссылке ``rid``: его id — в записи ссылки. Только такие завершённые чаты ссылка
        показывает и продолжает (штаб 25.11: чаты проекта, начатые владельцем, по ссылке не видны)."""
        sid = str(sid or "")
        if not sid:
            return False
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec:
                return False
            added = sid not in (rec.get("sids") or [])
            if added:
                rec["sids"] = [*(rec.get("sids") or []), sid][-CHATS_MAX:]
            if self._merge_people(d) or added:           # и остальным ссылкам этого человека
                self._save(d)
            return added

    @staticmethod
    def chats(rec: dict) -> set[str]:
        """Чаты, начатые по этой ссылке (``add_chat``) или возвращённые ей владельцем (штаб 25.11)."""
        return {str(x) for x in rec.get("sids") or []}

    @staticmethod
    def whole_project(rec: dict) -> bool:
        """Ссылка видит весь проект — все окна и все завершённые чаты, как до 25.11: демо-ссылка (показ клиенту) и
        личная ссылка владельца (флаг ``owner_link``: владелец открывает свой проект на другом устройстве, людям её не
        дают; штаб 25.11 — ссылки владельца на штаб). Флаг ставит только владелец, вручную; по умолчанию его нет."""
        return Focus.is_demo(rec) or rec.get("owner_link") is True

    @staticmethod
    def owns_window(rec: dict, w: dict) -> bool:
        """Окно — этой ссылки: в метке ``@gas_pult_focus`` её id (меток может быть несколько, через пробел — у проекта
        бывает несколько ссылок) или разговор окна записан в ссылке (``chats``: вернули чат — видно и живое окно)."""
        rid = str(rec.get("id") or "")
        return bool(rid) and (rid in str(w.get("focus") or "").split() or str(w.get("sid") or "") in Focus.chats(rec))

    @staticmethod
    def allowed_agents(rec: dict) -> set[str]:
        """Дополнительные агенты (Codex, Antigravity…), явно разрешённые владельцем для этой ссылки."""
        if not rec or Focus.is_demo(rec) or rec.get("mode") in (SPACE, MEETING) or rec.get("space"):
            return set()
        return {str(x) for x in rec.get("agents") or [] if str(x)}

    def shares(self, w: dict) -> bool:
        """Окно открыто по действующей ссылке (метка ``@gas_pult_focus``) или роздано ссылкой на чат — агенту в нём
        даём гостевые подключения, а не владельца (guest_agents.py)."""
        marks, wid, now = set(str(w.get("focus") or "").split()), str(w.get("id") or ""), time.time()
        return any(self.live(v, now) and v.get("mode") not in (DEMO, SPACE, MEETING)
                   and (k in marks or (bool(wid) and v.get("w") == wid and not v.get("proj")))
                   for k, v in self._load().items())

    def given(self, w: dict) -> bool:
        """Окно или его разговор открыт кому-то действующей ссылкой: чат уже не только владельца."""
        sid, now = str(w.get("sid") or ""), time.time()
        return self.shares(w) or any(sid in self.chats(v) and self.live(v, now) for v in self._load().values() if sid)

    def set_agents(self, rid: str, agents: list[str] | set[str]) -> list[str]:
        """Разрешить (или убрать) дополнительных агентов для конкретной живой фокус-ссылки."""
        vals = sorted({str(x).strip() for x in agents or [] if str(x).strip()})
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if (not rec or not self.live(rec) or self.is_demo(rec) or rec.get("mode") in (SPACE, MEETING)
                    or rec.get("space")):
                return []
            if vals:
                rec["agents"] = vals
            else:
                rec.pop("agents", None)
            self._save(d)
            return vals

    @staticmethod
    def _replace_sid(lst: list, old_sid: str, new_sid: str) -> tuple[list[str], bool]:
        """Заменить ``old_sid`` на ``new_sid`` без дублей и с сохранением порядка."""
        out: list[str] = []
        changed = False
        for x in lst or []:
            s = str(x)
            if old_sid and s == old_sid:
                s, changed = new_sid, True
            if s and s not in out:
                out.append(s)
            elif s in out:
                changed = True
        return out[-CHATS_MAX:], changed

    def adopt_copy(self, old_sid: str, new_sid: str, rids: list[str] | set[str] = ()) -> int:
        """Запасной поставщик создал чистую копию журнала (новый ``sid``): заменить ``old_sid`` на ``new_sid`` во всех
        ссылках и в ``focus_people.json`` (чтобы старый дубль не воскрешался при ``sync_people`` и не висел рядом с
        новым), а живым ссылкам из ``rids`` (метка ``@gas_pult_focus`` окна) добавить ``new_sid``, если старого
        не было."""
        old_sid, new_sid = str(old_sid or ""), str(new_sid or "")
        if not new_sid:
            return 0
        wanted = {str(x) for x in rids or () if str(x)}
        with self._locked():
            d, n, dirty = self._load(), 0, False
            for k, rec in d.items():
                if self.is_demo(rec) or rec.get("mode") in (SPACE, MEETING) or rec.get("space"):
                    continue
                cur = [str(x) for x in rec.get("sids") or []]
                if old_sid and old_sid in cur:
                    rec["sids"], ch = self._replace_sid(cur, old_sid, new_sid)
                    if ch:
                        dirty = True
                        if self.live(rec):
                            n += 1
                elif self.live(rec) and k in wanted and new_sid not in cur:
                    rec["sids"] = [*cur, new_sid][-CHATS_MAX:]
                    n, dirty = n + 1, True
            if old_sid:
                p = self._people_path()
                with jstore.locked(p):
                    old_reg = jstore.load(p)
                    reg = {k: [str(x) for x in v] for k, v in old_reg.items() if isinstance(v, list)}
                    reg_changed = False
                    for k, lst in list(reg.items()):
                        if old_sid in lst:
                            reg[k], ch = self._replace_sid(lst, old_sid, new_sid)
                            reg_changed = reg_changed or ch
                    if reg_changed:
                        jstore.save(p, reg, ensure_ascii=False)
            if self._merge_people(d) or dirty:
                self._save(d)
            return n

    def set_browser(self, rid: str, on: bool) -> bool:
        """Разрешить (или запретить) фокус-пользователю подключить свой браузер (владелец 17.11)."""
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec or not self.live(rec) or self.is_demo(rec) or rec.get("mode") in (SPACE, MEETING):
                return False
            rec["browser"] = bool(on)
            self._save(d)
            return True

    @staticmethod
    def auto_adopt(rec: dict) -> bool:
        """Новые окна владельца в папке проекта видны по этой ссылке (владелец 25.11: по умолчанию — да; выключается
        у ссылки в «Настройки» → «Фокус-ссылки»)."""
        return rec.get("auto_adopt") is not False

    def set_auto_adopt(self, rid: str, on: bool) -> bool:
        """Переключатель «Новые окна владельца видны человеку» у ссылки на проект (не демо, не пространство)."""
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec or not self.live(rec) or not rec.get("proj") or self.is_demo(rec) or rec.get("space"):
                return False
            rec["auto_adopt"] = bool(on)
            self._save(d)
            return True

    def browser_ok(self, rid: str) -> bool:
        """Устройство фокус-ссылки ``rid`` может работать: ссылка жива и браузер разрешён."""
        rec = self._load().get(str(rid or ""))
        return bool(rec) and self.live(rec) and bool(rec.get("browser"))

    def revoke(self, rid: str) -> bool:
        return self.end(str(rid or ""), "revoked")

    EXTEND_DAYS = (1, 7, 30)                         # «Продлить»: на сколько дней можно (шторка ссылки)
    EXPIRED_SHOW = 30 * 86400                        # истёкшие, но не отозванные — видны в списке столько, «Продлить»

    def extend(self, rid: str, days: int = 7, now: float | None = None) -> dict:
        """«Продлить» (владелец 30.11): та же ссылка — тот же адрес у человека и вся её история (чаты ``sids``, метки
        окон), новый срок. Раньше по истечении владелец выпускал новую ссылку, и она начиналась пустой — у человека
        «пропадали» чаты. Продлевается только не отозванная и не закрытая: ``state == "active"`` (и истёкшая тоже)."""
        if int(days) not in self.EXTEND_DAYS:
            raise ValueError("продлить можно на 1, 7 или 30 дней")
        now = time.time() if now is None else now
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec or rec.get("state") != "active":
                raise LookupError("ссылки нет или её отозвали — продлить нельзя, выпустите новую")
            if rec.get("forever"):
                return {"ok": True, "exp": rec.get("exp")}
            rec["exp"] = int(max(now, rec.get("exp", 0)) + int(days) * 86400)
            self._save(d)
            return {"ok": True, "exp": rec["exp"]}

    def set_forever(self, rid: str, on: bool, now: float | None = None) -> dict:
        """«Без срока» (владелец 01.12: «у Алексея и Наташи не должно быть ограничений по времени»): явный режим ссылки
        на проект или на чат, как у пространств (``forever``) — запись живёт, пока её не отозвали. «Продлить» его не
        ломает. Выключить — срок снова 7 дней от сейчас. Демо, протокол и пространство — у них свои сроки."""
        now = time.time() if now is None else now
        with self._locked():
            d = self._load()
            rec = d.get(str(rid or ""))
            if not rec or rec.get("state") != "active":
                raise LookupError("ссылки нет или её отозвали")
            if self.is_demo(rec) or rec.get("mode") in (SPACE, MEETING):
                raise ValueError("у этой ссылки срок задаётся при выпуске")
            if on:
                rec["forever"], rec["exp"] = True, int(now + FOREVER)
            else:
                rec.pop("forever", None)
                rec["exp"] = int(now + TTL)
            self._save(d)
            return {"ok": True, "forever": bool(on), "exp": rec["exp"]}

    def owns(self, rid: str, by) -> bool:
        """Ссылку ``rid`` выпустил ``by`` (поле ``by`` записи): человеку — только свои ссылки."""
        rec = self._load().get(str(rid or ""))
        return bool(rec) and by is not None and str(rec.get("by")) == str(by)

    def listing(self, expired: bool = False, by=None) -> list[dict]:
        """Действующие ссылки для «Настройки» → «Фокус-ссылки»: без токенов и секретов. ``expired`` — и истёкшие за
        ``EXPIRED_SHOW`` (не отозванные), с ``expired: True``: их можно продлить с той же историей. ``by`` — только
        ссылки этого человека (не владелец видит свои)."""
        now = time.time()
        out = [{"id": k, "name": v.get("name", ""), "w": v.get("w"), "space": v.get("space"), "proj": v.get("proj"),
                "created": v.get("created"), "browser": bool(v.get("browser")), "auto_adopt": Focus.auto_adopt(v),
                "agents": sorted(Focus.allowed_agents(v)),
                "exp": v.get("exp"), "autoext": v.get("autoext"), "forever": bool(v.get("forever")),
                "opened": v.get("opened"),
                "device": v.get("device", ""),
                **({"profile": v["profile"], "devices": len(v.get("devs") or {}), "max": v.get("max", 0)}
                   if v.get("profile") else {}),
                **({"saved": Focus.saved(v)} if v.get("auth") else {}),
                **({"mode": DEMO, "devices": len(v.get("devs") or {}), "opens": v.get("opens", 0)}
                   if v.get("mode") == DEMO else {}),
                **({"mode": MEETING, "mt": v.get("mt"), "devices": len(v.get("devs") or {}), "opens": v.get("opens", 0)}
                   if v.get("mode") == MEETING else {}),
                **({"mode": SPACE, "devices": len(v.get("devs") or {}), "max": v.get("max", 0),
                    "rights": v.get("rights", "full"), "forever": bool(v.get("forever"))}
                   if v.get("mode") == SPACE else {}),
                **({"expired": True} if not self.live(v, now) else {})}
               for k, v in self._load().items() if (by is None or str(v.get("by")) == str(by)) and (self.live(v, now)
               or (expired and v.get("state") == "active" and now - v.get("exp", 0) < self.EXPIRED_SHOW))]
        return sorted(out, key=lambda x: -(x["created"] or 0))
