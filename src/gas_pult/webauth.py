"""Вход в панель из обычного браузера.

**Через Telegram** (основной, ``TgLogins``): браузер получает ссылку ``t.me/<бот>?start=login_<nonce>`` и свой
секретный номер ожидания ``rid``. Человек нажимает «Start» у себя в Telegram — бот видит, *кто* это, спрашивает
«войти?» и отмечает вход. Браузер, опрашивая по ``rid``, получает сессию этого человека. ``nonce`` из ссылки не даёт
войти: опрашивают по ``rid``, который знает только браузер. Ожидающие входы — в файле: их видят и панель, и бот.

**Кодом владельцу** (запасной, ``Auth.start/verify``): 6 цифр приходят владельцам, код живёт 5 минут.

Сессия — cookie на 30 дней (HttpOnly, Secure, SameSite=Strict) с Telegram ID человека; роль проверяется на каждый
запрос (``people.py``). На сервере хранятся только SHA-256 от кодов, номеров ожидания и сессий. Срок скользящий:
человек заходит — раз в ``RENEW_EVERY`` срок снова 30 дней (``touch``), выходит из панели только через 30 дней
тишины. Сессии — в файле (``web_sessions.json``): перезапуск службы их не теряет. Файл пишут и панель, и бот —
изменения под файловым замком (``_locked`` = ``store.locked``), чтобы одна запись не затирала другую. Чтение и запись
— ``store.load`` / ``store.save``: в режиме хранения dual или sqlite сессии живут и в SQLite (docs/STORAGE.md).

**Подтверждение кодом** (аудит 09.11): сессии моложе ``CONFIRM_FRESH`` выполнять команды на сервере и писать в
терминал (``webapp.CONFIRM``) не могут, пока человек не введёт код (``confirm_start`` / ``confirm_verify``); после
этого сессия помечена «подтверждена» до конца её срока. Код живёт ``CONFIRM_TTL``, 5 попыток, привязан к сессии.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path

from gas_pult import store as jstore
from gas_pult.config import write_private

CODE_TTL = 300
CODE_TRIES = 5
START_LIMIT = (5, 600)                   # не больше 5 кодов за 10 минут — чтобы бот не засыпали
SESSION_TTL = 30 * 86400
ABSOLUTE_MAX = 90 * 86400                # жёсткий предел сессии с входа (T072 п.4, 04.12): скольжение его не двигает
RENEW_EVERY = 86400                      # продлить срок сессии не чаще раза в сутки (меньше записей на диск)
SEEN_EVERY = 600                         # «последний раз» в сеансе — не чаще раза в 10 минут (список «Сеансы», 19.12)
COOKIE = "gp_session"
LOGIN_TTL = 300
LEGACY = -1                              # сессия по коду владельцу (до входа через Telegram): права владельца
CONFIRM_FRESH = 24 * 3600                # сессия моложе суток — команды на сервере только после кода
CONFIRM_TTL = 600


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class Auth:
    def __init__(self, store: Path):
        self.store, self.lock = store, threading.Lock()
        self.codes: dict[str, dict] = {}         # id запроса → {hash, exp, tries}
        self.starts: list[float] = []
        self.cstarts: list[float] = []          # коды подтверждения — свой счётчик: не мешают входу кодом

    def _load(self) -> dict:
        return jstore.load(self.store)

    def _save(self, d: dict):
        jstore.save(self.store, d)

    def _locked(self):
        """Замок потоков и файловый замок (панель и бот — разные процессы): прочитать → изменить → записать. Тот же
        файл ``.web_sessions.json.lock``, что и до ``store.py``."""
        return jstore.locked(self.store)

    def touch(self, token: str, now: float | None = None) -> bool:
        """Скользящий срок: живая сессия, которую не продлевали ``RENEW_EVERY``, снова получает ``SESSION_TTL``.
        True — продлили (браузеру нужно обновить cookie). Истёкшую не оживляем."""
        if not token:
            return False
        now = time.time() if now is None else now
        h = _h(token)
        s = self._load().get(h)
        if not s or not self._alive(s, now):
            return False
        renew = s["exp"] - now <= SESSION_TTL - RENEW_EVERY
        if not renew and now - s.get("last", s.get("created", 0)) < SEEN_EVERY:
            return False
        with self._locked():
            d = self._load()
            if not (s := d.get(h)) or not self._alive(s, now):
                return False
            s["last"] = now                                  # «последний раз» для списка сеансов (не чаще SEEN_EVERY)
            if renew:
                born = s.setdefault("born", now)            # запись без даты входа (до 04.12) — предел с этого дня
                s["exp"] = min(now + SESSION_TTL, born + ABSOLUTE_MAX)
            self._save(d)
        return renew

    @staticmethod
    def _alive(s: dict, now: float) -> bool:
        """Сессия жива: скользящий срок не вышел и жёсткий предел 90 дней с входа (``born``) не наступил."""
        return s["exp"] > now and now < s.get("born", now) + ABSOLUTE_MAX

    def start(self) -> tuple[str, str]:
        """Новый код: (id запроса, код). Код уходит владельцу, id — браузеру."""
        now = time.time()
        with self.lock:
            self.starts = [t for t in self.starts if now - t < START_LIMIT[1]]
            if len(self.starts) >= START_LIMIT[0]:
                raise ValueError("слишком много запросов кода — подождите 10 минут")
            self.starts.append(now)
            self.codes = {k: v for k, v in self.codes.items() if v["exp"] > now}
            rid, code = secrets.token_urlsafe(16), f"{secrets.randbelow(10**6):06d}"
            self.codes[rid] = {"hash": _h(code), "exp": now + CODE_TTL, "tries": 0}
        return rid, code

    def _take(self, rid: str, code: str, sess: str | None = None):
        """Проверить код запроса ``rid`` (под замком): верный — запрос гасится, иначе ValueError с остатком попыток.
        ``sess`` — код подтверждения годится только той сессии, для которой его запросили."""
        c = self.codes.get(rid)
        if not c or c["exp"] < time.time() or c.get("sess") != sess:
            raise ValueError("код устарел — запросите новый")
        c["tries"] += 1
        if c["tries"] > CODE_TRIES:
            self.codes.pop(rid, None)
            raise ValueError("слишком много попыток — запросите новый код")
        if not hmac.compare_digest(c["hash"], _h(str(code).strip())):
            raise ValueError(f"неверный код, осталось попыток: {CODE_TRIES - c['tries']}")
        self.codes.pop(rid, None)

    def verify(self, rid: str, code: str, ua: str = "") -> str:
        """Верный код → новая сессия (её значение — в cookie браузера)."""
        with self.lock:
            self._take(rid, code)
        return self.issue(LEGACY, ua)

    def needs_confirm(self, token: str, fresh: int = CONFIRM_FRESH) -> bool:
        """Сессии нужен код перед командами на сервере: она моложе ``fresh`` и ещё не подтверждена. Сессии без
        отметки времени (выданы до неё) считаются старыми."""
        s = self._load().get(_h(token)) if token else None
        if not s or s.get("confirmed") or not s.get("created"):
            return False
        return time.time() - s["created"] < fresh

    def confirm_start(self, token: str) -> tuple[str, str]:
        """Код подтверждения для сессии ``token``: (id запроса — браузеру, код — человеку). Лимит — как у входа."""
        if self.uid(token) is None:
            raise ValueError("нужен вход")
        now = time.time()
        with self.lock:
            self.cstarts = [t for t in self.cstarts if now - t < START_LIMIT[1]]
            if len(self.cstarts) >= START_LIMIT[0]:
                raise ValueError("слишком много запросов кода — подождите 10 минут")
            self.cstarts.append(now)
            self.codes = {k: v for k, v in self.codes.items() if v["exp"] > now}
            rid, code = secrets.token_urlsafe(16), f"{secrets.randbelow(10**6):06d}"
            self.codes[rid] = {"hash": _h(code), "exp": now + CONFIRM_TTL, "tries": 0, "sess": _h(token)}
        return rid, code

    def confirm_verify(self, token: str, rid: str, code: str):
        """Верный код → сессия подтверждена до конца своего срока."""
        with self.lock:
            self._take(str(rid), code, _h(token))
        with self._locked():
            d = self._load()
            if (s := d.get(_h(token))) is None or s["exp"] < time.time():
                raise ValueError("сессия истекла — войдите снова")
            s["confirmed"] = time.time()
            self._save(d)

    def confirm_hash(self, sess: str) -> bool:
        """Подтвердить сессию по её отпечатку (кнопка в боте, ``TgConfirm``): False — сессии нет или истекла."""
        with self._locked():
            d = self._load()
            if (s := d.get(sess)) is None or s["exp"] < time.time():
                return False
            s["confirmed"] = time.time()
            self._save(d)
            return True

    def issue(self, uid: int, ua: str = "", ttl: int = SESSION_TTL) -> str:
        """Новая сессия человека ``uid`` (её значение — в cookie браузера). ``ttl`` — срок с выдачи, не больше
        ``ABSOLUTE_MAX`` (проверочный сеанс на 90 дней, ``smoke_session``)."""
        token = secrets.token_urlsafe(32)
        with self._locked():
            d = {k: v for k, v in self._load().items() if v["exp"] > time.time()}
            now = time.time()
            d[_h(token)] = {"exp": now + min(int(ttl), ABSOLUTE_MAX), "ua": ua[:120], "created": now, "born": now,
                              "uid": uid}
            self._save(d)
        return token

    def uid(self, token: str) -> int | None:
        """Чья сессия: Telegram ID, LEGACY (вход кодом владельцу) или None (нет/истекла)."""
        if not token:
            return None
        s = self._load().get(_h(token))
        return s.get("uid", LEGACY) if s and self._alive(s, time.time()) else None

    def check(self, token: str) -> bool:
        return self.uid(token) is not None

    def drop(self, uid: int) -> int:
        """Погасить все сессии человека (его отключили или вход перенесён). Возвращает, сколько."""
        with self._locked():
            d = self._load()
            keep = {k: v for k, v in d.items() if v.get("uid", LEGACY) != int(uid)}
            if len(keep) != len(d):
                self._save(keep)
        return len(d) - len(keep)

    def sessions_of(self, uids, token: str = "", now: float | None = None) -> list[dict]:
        """Живые входы из браузера человека (``uids`` — его Telegram ID, у владельца ещё и LEGACY): для «Сеансы».
        Только то, что можно показать: хэш-идентификатор (не сам токен), устройство, первый и последний вход."""
        now = time.time() if now is None else now
        ids = {int(u) for u in (uids if isinstance(uids, (list, tuple, set)) else [uids])}
        mine = _h(token) if token else ""
        out = []
        for h, s in self._load().items():
            if int(s.get("uid", LEGACY)) in ids and self._alive(s, now):
                first = s.get("born") or s.get("created") or 0
                out.append({"id": h[:16], "device": device(s.get("ua", "")), "os": device_parts(s.get("ua", ""))[0],
                            "browser": device_parts(s.get("ua", ""))[1], "first": int(first),
                            "last": int(s.get("last") or s.get("created") or first), "current": h == mine})
        return sorted(out, key=lambda x: (not x["current"], -x["last"]))

    def counts(self, now: float | None = None) -> dict[int, int]:
        """Живых входов из браузера у каждого человека (Telegram ID → число; вход кодом владельцу — под LEGACY)."""
        now = time.time() if now is None else now
        out: dict[int, int] = {}
        for s in self._load().values():
            if self._alive(s, now):
                u = int(s.get("uid", LEGACY))
                out[u] = out.get(u, 0) + 1
        return out

    def end_session(self, uids, sid: str) -> bool:
        """Завершить один вход человека по идентификатору из ``sessions_of``. Чужой или неизвестный — False."""
        sid = str(sid or "")
        ids = {int(u) for u in (uids if isinstance(uids, (list, tuple, set)) else [uids])}
        if len(sid) < 12:
            return False
        with self._locked():
            d = self._load()
            hit = [h for h, s in d.items() if h.startswith(sid) and int(s.get("uid", LEGACY)) in ids]
            for h in hit:
                d.pop(h)
            if hit:
                self._save(d)
        return bool(hit)

    def end_others(self, uids, token: str = "") -> int:
        """Завершить все входы человека, кроме текущего (``token``); без токена — все. Сколько завершено."""
        ids = {int(u) for u in (uids if isinstance(uids, (list, tuple, set)) else [uids])}
        keep_h = _h(token) if token else ""
        with self._locked():
            d = self._load()
            hit = [h for h, s in d.items() if int(s.get("uid", LEGACY)) in ids and h != keep_h]
            for h in hit:
                d.pop(h)
            if hit:
                self._save(d)
        return len(hit)

    def logout(self, token: str):
        with self._locked():
            d = self._load()
            if d.pop(_h(token), None) is not None:
                self._save(d)


def device_parts(ua: str) -> tuple[str, str]:
    """Устройство и браузер по User-Agent понятными именами: («iPhone», «Safari»); не узнали — пустая строка."""
    ua = ua or ""
    os_ = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
                               ("Mac OS X", "Mac"), ("Macintosh", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux"))
                if k in ua), "")
    br = next((n for k, n in (("YaBrowser", "Яндекс Браузер"), ("Edg/", "Edge"), ("OPR/", "Opera"),
                              ("Firefox/", "Firefox"), ("CriOS", "Chrome"), ("Chrome/", "Chrome"),
                              ("Safari/", "Safari")) if k in ua), "")
    return os_, br


def device(ua: str) -> str:
    """Устройство коротко — для «вошёл: имя, устройство, время»: «iPhone · Safari», «Windows · Chrome»."""
    return " · ".join(x for x in device_parts(ua) if x) or "браузер"


def cookie_value(header: str) -> str:
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return ""


def set_cookie(token: str, max_age: int = SESSION_TTL) -> str:
    return f"{COOKIE}={token}; Path=/; Max-Age={max_age}; HttpOnly; Secure; SameSite=Strict"


class TgLogins:
    """Ожидающие входы «через Telegram» — в файле 0600: панель их создаёт и опрашивает, бот отмечает."""

    def __init__(self, store: Path):
        self.store, self.lock = store, threading.Lock()

    def _load(self) -> dict:
        try:
            d = json.loads(self.store.read_text())
        except (OSError, ValueError):
            return {}
        now = time.time()
        return {k: v for k, v in d.items() if v["exp"] > now}

    def _save(self, d: dict):
        write_private(self.store, json.dumps(d))

    def start(self, ip: str = "", ua: str = "", offer: dict | None = None, invite: str = "",
              link: int | None = None, focus: str = "", back: bool = False) -> tuple[str, str]:
        """(rid — браузеру для опроса, nonce — в ссылку на бота). ``offer`` — вход с предложения (offers.py): имя
        бизнеса, начало кода, выбранный модуль, страна, версия условий — без ПДн; бот покажет это владельцу.
        ``link`` — гость без Telegram привязывает свой Telegram (``People.adopt``): бот переносит запись.
        ``focus`` — «Сохранить вход» по фокус-ссылке (id записи), ``back`` — возврат в свой чат с нового устройства:
        ни то, ни другое не даёт входа в панель — ``poll`` отдаёт такие записи только своему виду."""
        rid, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(12)
        with self.lock:
            d = self._load()
            if len(d) >= 20:
                raise ValueError("слишком много входов сразу — подождите пару минут")
            d[nonce] = {"rid": _h(rid), "exp": time.time() + LOGIN_TTL, "ip": ip[:45], "ua": ua[:120],
                        "uid": None, "state": "wait", **({"offer": offer} if offer else {}),
                        **({"invite": invite} if invite else {}),      # приглашение (invites.py): доступ — сразу
                        **({"link": int(link)} if link is not None else {}),
                        **({"focus": focus} if focus else {}), **({"back": True} if back else {})}
            self._save(d)
        return rid, nonce

    def info(self, nonce: str) -> dict | None:
        """Для бота: откуда входят (адрес, браузер) — только пока вход ждёт решения."""
        e = self._load().get(nonce)
        return e if e and e["state"] == "wait" else None

    def decide(self, nonce: str, uid: int, ok: bool) -> bool:
        with self.lock:
            d = self._load()
            e = d.get(nonce)
            if not e or e["state"] != "wait":
                return False
            e.update(state="ok" if ok else "no", uid=int(uid))
            self._save(d)
        return True

    @staticmethod
    def kind(entry: dict) -> str:
        """Зачем вход: ``panel`` (в пульт), ``focus`` (сохранить вход по ссылке), ``back`` (вернуться в свой чат)."""
        return "focus" if entry.get("focus") else "back" if entry.get("back") else "panel"

    def poll(self, rid: str, kind: str = "panel") -> tuple[str, int | None]:
        """«wait», («ok», uid) — вход подтверждён (запись гасится), «no» — отказ, «expired» — ссылка устарела.
        ``kind`` обязан совпасть с видом записи: подтверждение «открыть чат по ссылке» нельзя обменять на вход в
        пульт с ролью этого человека."""
        h = _h(rid or "")
        with self.lock:
            d = self._load()
            nonce = next((k for k, v in d.items() if hmac.compare_digest(v["rid"], h)), None)
            if not nonce or self.kind(d[nonce]) != kind:
                return "expired", None
            e = d[nonce]
            if e["state"] == "wait":
                return "wait", None
            d.pop(nonce)
            self._save(d)
        return (e["state"], e["uid"]) if e["state"] == "ok" else ("no", None)


class TgConfirm:
    """Кнопка «✅ Подтвердить вход» в сообщении бота с кодом подтверждения (владелец 21.11: «чтобы код сразу
    подсказывался» — iOS подставляет коды только из SMS, поэтому вместо цифр — одно нажатие в Telegram).

    Панель (``offer``) и бот (``approve``) — разные процессы: запрос лежит в ``web_confirm_tg.json`` (0600) под тем же
    замком, что и сессии. Нажатие подтверждает только ту сессию браузера, что запросила код; только тот Telegram, кому
    код ушёл (вход кодом владельца — любой владелец); срок — ``CONFIRM_TTL``; один раз."""

    def __init__(self, auth: Auth):
        self.auth, self.store = auth, auth.store.with_name("web_confirm_tg.json")

    def _load(self) -> dict:
        try:
            d = json.loads(self.store.read_text())
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in d.items() if isinstance(v, dict) and v.get("exp", 0) > time.time()}

    def offer(self, rid: str, token: str, uid: int, by_owner: bool = False):
        """``by_owner`` — у человека нет Telegram (гость по приглашению): подтверждает владелец пульта."""
        with self.auth._locked():
            d = self._load()
            d[rid] = {"sess": _h(token), "uid": uid, "exp": time.time() + CONFIRM_TTL,
                      **({"by_owner": True} if by_owner else {})}
            write_private(self.store, json.dumps(d))

    def approve(self, rid: str, uid: int, owners) -> bool:
        with self.auth._locked():
            d = self._load()
            rec = d.pop(str(rid), None)
            write_private(self.store, json.dumps(d))
        if not rec or not (rec["uid"] == uid or ((rec["uid"] == LEGACY or rec.get("by_owner"))
                                                      and uid in owners)):
            return False
        return self.auth.confirm_hash(rec["sess"])
