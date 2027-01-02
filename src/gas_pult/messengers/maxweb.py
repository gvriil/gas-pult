"""MAX, личный аккаунт — как «ещё одно устройство» по QR (веб-клиент MAX), решение владельца 20.12 и 0014 (фаза теста).

Официального API личного аккаунта у MAX нет (dev.max.ru: только боты, мини-приложения, каналы). Мост входит так же, как
web.max.ru: WebSocket MAX, QR → подтверждение в приложении MAX («Устройства» → привязать) → сессия. Работает через
неофициальную библиотеку PyMax (``maxapi-python``, MIT; ставится в свой venv ``maxweb/venv`` самим пультом,
``install.install_maxweb``). Вход и чтение работают с 20.12. MAX может сам отозвать вход: мост тогда новых кодов не
запрашивает и ждёт человека (``link.json``: ``login``) — «Подключения» → «MAX» → «Войти заново».

Чтение чатов и истории — сразу; ответ — только подтверждённым черновиком (``host.apply``). Сессия — ``work/session.db``
(0600), «Отключить» стирает её, переписка остаётся (``inbox.jsonl``). Библиотека импортируется только в процессе моста.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

from gas_pult import messengers as M

QR_WAIT = 25
LOST = "вход в MAX слетел — войдите заново: «Подключения» → «MAX»"


ATTACH_KINDS = {"PHOTO": "image", "VIDEO": "video", "AUDIO": "voice", "FILE": "file", "STICKER": "sticker",
                "CONTACT": "contact", "POLL": "poll", "SHARE": "other", "CALL": "other"}


def _dur(v) -> int:
    """Длительность вложения MAX: миллисекунды (как в ``Message.time``) или секунды — по величине."""
    v = int(v)
    return v // 1000 if v > 3600 else v


def attach_info(m) -> tuple[str, dict]:
    """Вид и сведения о файле по вложениям сообщения MAX: первое значимое вложение (служебное ``CONTROL`` и клавиатуры
    пропускаем). Нет вложений — («text», {})."""
    for a in getattr(m, "attaches", None) or []:
        kind = ATTACH_KINDS.get(str(getattr(getattr(a, "type", ""), "value", getattr(a, "type", ""))).upper())
        if not kind:
            continue
        info = {}
        if getattr(a, "name", None):
            info["name"] = str(a.name)[:120]
        if getattr(a, "size", None):
            info["size"] = int(a.size)
        if (kind == "voice" and getattr(a, "duration", None)) or (getattr(a, "duration", None) and kind == "video"):
            info["seconds"] = _dur(a.duration)
        return kind, info
    return "text", {}


def _secs(t) -> float:
    """Время MAX — секунды или миллисекунды Unix: приводим к секундам."""
    t = float(t or 0)
    return t / 1000 if t > 1e11 else t


class MaxWeb:
    OPS = ("status", "link", "chats", "messages", "inbox", "contacts")

    def __init__(self, d: Path):
        self.d, self.client, self.task = d, None, None
        self.qr, self.err, self.ready = "", "", False
        self.was_ready, self.reconnecting = False, 0.0
        self.lost = M.link_state(d).get("state") == "login"    # MAX отозвал вход: ждём человека
        self.work, self.users, self.loaded, self.extra = d / "work", {}, -1e9, {}
        self.phones, self.links = {}, {}                       # id собеседника → телефон / ссылка профиля

    # ---------- запуск ----------
    def _session(self) -> Path:
        return self.work / "session.db"

    def _new_client(self):
        from pymax import ExtraConfig, WebClient  # только в процессе моста (внешний пакет)
        outer = self

        class Show:
            async def show_qr(self, qr_url: str) -> None:
                outer.qr = str(qr_url)
                outer._login_asked()

        self.work.mkdir(exist_ok=True, mode=0o700)
        old = os.umask(0o077)                               # файл сессии — 0600 с рождения
        try:
            c = WebClient(session_name="session.db", work_dir=str(self.work), qr_provider=Show(),
                          extra_config=ExtraConfig(log_level="WARNING"))
        finally:
            os.umask(old)

        @c.on_start()
        async def started(client):
            await outer._on_start(client)

        @c.on_message()
        async def got(message, client):
            outer._on_message(message)
        return c

    def _login_asked(self):
        """Библиотека просит QR, хотя вход был: MAX его отозвал. Сами новых кодов не запрашиваем — ждём, пока человек
        нажмёт «Войти заново» (``link``). Переписка остаётся."""
        if M.account("maxweb") and not self.lost:
            self.lost = True
            M.set_link_state(self.d, "login")
            print(f"{time.strftime('%H:%M:%S')} maxweb: MAX отозвал вход — ждём, пока человек войдёт заново",
                  file=sys.stderr, flush=True)

    RETRY = (15, 30, 60, 120, 300)                          # с: паузы между переподключениями (последняя — потолок)

    async def _run(self):
        """Держит соединение: привязанный вход после обрыва (сеть, перезапуск MAX) подключается заново с растущей паузой
        (мост не спит и сам этого не заметил бы). Не привязан (идёт QR) или MAX отозвал вход — одна попытка, без
        повторов: новый код нужен, только когда его ждёт человек (``link``)."""
        fails = 0
        while True:
            self.was_ready = False
            try:
                await self.client.start()
            except asyncio.CancelledError:
                raise
            except Exception as e:                          # QR истёк, отказ MAX, сеть — текстом, без секретов
                self.err = str(e)[:200] or type(e).__name__
                print(f"{time.strftime('%H:%M:%S')} maxweb остановился: {type(e).__name__}: {self.err}",
                      file=sys.stderr, flush=True)
            finally:
                self.ready = False
            if self.lost or not (M.account("maxweb") and self._session().is_file()):
                self.qr = ""                                # код истёк: новый — когда человек откроет карточку
                return
            fails = 0 if self.was_ready else fails + 1      # был на связи — отсчёт пауз с начала
            wait = self.RETRY[min(fails, len(self.RETRY)) - 1] if fails else self.RETRY[0]
            self.reconnecting = time.time()
            print(f"{time.strftime('%H:%M:%S')} maxweb: переподключение через {wait} с", file=sys.stderr, flush=True)
            await asyncio.sleep(wait)
            self.err, self.qr = "", ""
            self.client = self._new_client()

    def _launch(self):
        self.err, self.qr, self.ready = "", "", False
        self.client = self._new_client()
        self.task = asyncio.ensure_future(self._run())

    async def start(self):
        if M.account("maxweb") and self._session().is_file() and not self.lost:
            self._launch()

    async def stop(self):
        if self.task:
            self.task.cancel()
        if self.client:
            try:
                await asyncio.wait_for(self.client.close(), 5)
            except Exception:
                pass

    async def _on_start(self, client):
        who = ""
        for n in getattr(getattr(getattr(client, "me", None), "contact", None), "names", None) or []:
            who = getattr(n, "name", "") or ""
            if who:
                break
        M.write_private(self.d / "account.json", json.dumps({"connected": True, "who": M.mask(who or "MAX")}))
        self.lost = False
        M.set_link_state(self.d)                            # вход снова есть — «нужен вход» снимаем
        self.qr, self.ready, self.was_ready, self.reconnecting = "", True, True, 0.0
        n = len(getattr(client, "chats", None) or [])
        print(f"{time.strftime('%H:%M:%S')} maxweb на связи (чатов при входе: {n})", file=sys.stderr, flush=True)
        sess = self._session()
        if sess.is_file():
            sess.chmod(0o600)

    def _row(self, m, chat=None) -> dict | None:
        """Строка входящих из сообщения MAX: свои (``me``) и без текста (голосовое, фото, файл — с видом и
        подписью-заменой) тоже; пустое служебное — ``None``."""
        kind, file = attach_info(m)
        text = (getattr(m, "text", "") or "")[:2000]
        if not text and kind == "text":
            return None
        mine = getattr(m, "sender", None) == self._me_id()
        row = {"id": str(getattr(m, "id", "")), "chat": str(chat if chat is not None else getattr(m, "chat_id", "")),
               "name": "" if mine else self._name(getattr(m, "sender", None)),
               "from": "Вы" if mine else self._name(getattr(m, "sender", None)),
               "ts": _secs(getattr(m, "time", 0)) or time.time(), "text": text or M.placeholder(kind, file),
               "kind": kind}
        if file:
            row["file"] = file
        if mine:
            row["me"] = True
        return row

    def _on_message(self, m):
        if (row := self._row(m)) is not None:
            M.inbox_append(self.d, [row])

    def _me_id(self):
        """Свой id в MAX: ``client.me`` — профиль (``Profile``), id лежит в ``me.contact.id`` (не ``me.id``)."""
        me = getattr(self.client, "me", None)
        return getattr(getattr(me, "contact", None), "id", None) or getattr(me, "id", None)

    def _remember(self, u) -> None:
        """Телефон и ссылка профиля собеседника — для объединения контактов (в журнал и наружу не идут)."""
        uid = getattr(u, "id", None)
        if uid is None:
            return
        if getattr(u, "phone", None):
            self.phones[uid] = str(u.phone)
        if getattr(u, "link", None):
            self.links[uid] = str(u.link)

    def _name(self, uid) -> str:
        if uid in self.users:
            return self.users[uid]
        for u in (getattr(self.client, "contacts", None) or []):
            if u is not None and getattr(u, "id", None) == uid:
                for n in getattr(u, "names", None) or []:
                    if getattr(n, "name", None):
                        return n.name
        return ""

    # ---------- операции ----------
    async def status(self) -> dict:
        return {"linked": bool(M.account("maxweb")) and not self.lost, "ready": self.ready, "qr": bool(self.qr),
                "error": self.err}

    async def link(self) -> dict:
        """QR для привязки: ссылка (панель рисует картинку). Подключён — ``linked``; QR истёк — выдаём новый."""
        if M.account("maxweb") and self.ready:
            return {"linked": True}
        if not self.task or self.task.done():
            if self.lost or not M.account("maxweb"):        # отозванный вход и неудачная попытка мешают новой
                self._session().unlink(missing_ok=True)
            self._launch()
        until = time.monotonic() + QR_WAIT
        while time.monotonic() < until:
            if self.ready:
                return {"linked": True}
            if self.qr:
                return {"uri": self.qr}
            if self.task.done():
                raise RuntimeError(self.err or "MAX не выдал QR — повторите")
            await asyncio.sleep(0.2)
        raise RuntimeError("MAX не выдал QR за 25 секунд — повторите")

    async def _ready(self, wait: float = 30.0):
        """Мост только что запущен (или сессия подключается): ждём «на связи», а не отвечаем пустотой. Вход слетел —
        говорим об этом сразу."""
        if self.lost:
            raise RuntimeError(LOST)
        if not self.ready and M.account("maxweb") and self._session().is_file() and (not self.task or self.task.done()):
            self._launch()
        until = time.monotonic() + wait
        while not self.ready and not self.lost and time.monotonic() < until and self.task and not self.task.done():
            await asyncio.sleep(0.2)
        if not self.ready:
            raise RuntimeError(LOST if self.lost else self.err or
                               "MAX не на связи — привяжите устройство или повторите через минуту")

    def _api(self):
        if not (self.client and self.ready):
            raise RuntimeError("MAX не на связи — привяжите устройство или повторите через минуту")
        return self.client._app.api.messages

    PAGES_MAX = 10                                          # страниц списка чатов по запросу (≈ до 500 чатов)

    def _all_chats(self) -> list:
        """Чаты входа + догруженные страницами (без повторов; свежие данные клиента важнее)."""
        got = {c.id: c for c in self.extra.values()}
        got.update({c.id: c for c in (self.client.chats or [])})
        return list(got.values())

    async def _load_all(self):
        """После входа MAX отдаёт только первую порцию чатов: остальные — страницами ``fetch_chats`` (маркер — время
        последнего события самого старого чата), затем имена собеседников одним запросом ``get_users``."""
        api = self.client._app.api
        have = {c.id for c in (self.client.chats or [])}
        last = min([getattr(c, "last_event_time", 0) or 0 for c in (self.client.chats or [])] or [0]) or None
        for _ in range(self.PAGES_MAX):
            page = await api.chats.fetch_chats(last)
            fresh = [c for c in page if c.id not in have]
            if not fresh:
                break
            have |= {c.id for c in fresh}
            self.extra.update({c.id: c for c in fresh})
            last = min(getattr(c, "last_event_time", 0) or last or 0 for c in fresh) or None
        me = self._me_id()
        known = {getattr(u, "id", None) for u in (self.client.contacts or []) if u is not None} | set(self.users)
        need = sorted({p for c in self._all_chats() for p in (getattr(c, "participants", None) or {})
                       if p != me and p not in known})[:200]
        if need:
            try:
                for u in await api.users.get_users(need):
                    self._remember(u)
                    for n in getattr(u, "names", None) or []:
                        if getattr(n, "name", None):
                            self.users[u.id] = n.name
                            break
            except Exception as e:                          # имена — не критично: чат покажется без имени
                print(f"{time.strftime('%H:%M:%S')} maxweb: имена не загрузились: {type(e).__name__}", file=sys.stderr,
                      flush=True)
        self.loaded = time.monotonic()

    async def chats(self, limit: int = 40) -> dict:
        await self._ready()
        if time.monotonic() - self.loaded > 300:
            await self._load_all()
        me = self._me_id()
        out = []
        for c in sorted(self._all_chats(), key=lambda x: -(getattr(x, "last_event_time", 0) or 0))[:int(limit)]:
            others = [p for p in (getattr(c, "participants", None) or {}) if p != me]
            title = getattr(c, "title", None)
            name = title or (self._name(others[0]) if others else "") or "Без названия"
            out.append({"id": str(c.id), "name": name, "kind": "group" if title else "user",
                        "last": _secs(getattr(c, "last_event_time", 0))})
        return {"chats": out}

    async def contacts(self, limit: int = 300) -> dict:
        """Признаки собеседников личных чатов для объединения контактов: телефон и ссылка профиля, если MAX их отдал.
        Группы не отдаём."""
        await self._ready()
        if time.monotonic() - self.loaded > 300:
            await self._load_all()
        for u in (self.client.contacts or []):
            if u is not None:
                self._remember(u)
        me = self._me_id()
        out = []
        for c in self._all_chats():
            if getattr(c, "title", None):
                continue
            others = [p for p in (getattr(c, "participants", None) or {}) if p != me]
            if len(others) != 1:
                continue
            out.append({"chat": str(c.id), "phone": self.phones.get(others[0], ""),
                        "nick": self.links.get(others[0], ""), "name": self._name(others[0])})
        return {"contacts": out[:int(limit)]}

    async def messages(self, chat: str = "", limit: int = 30) -> dict:
        await self._ready()
        got = await self._api().fetch_history(int(chat), backward=min(int(limit), 100))
        me = self._me_id()
        rows = []
        for m in sorted(got, key=lambda x: x.time or 0):
            kind, file = attach_info(m)
            rows.append({"id": m.id, "ts": _secs(m.time), "from": "Вы" if m.sender == me else self._name(m.sender),
                         "text": m.text or M.placeholder(kind, file) or "[вложение]", "kind": kind,
                         **({"file": file} if file else {}), **({"me": True} if m.sender == me else {})})
        return {"messages": rows}

    CATCHUP_CHATS = 40                                       # чатов, куда заглядываем при пробуждении
    CATCHUP_PER_CHAT = 10

    async def _catch_up(self, since: float):
        """Мост спит по простою и живых сообщений не слышит: при запросе докачиваем свежее по чатам с событием после
        ``since`` (до 10 сообщений на чат; дубли отсекает ``inbox_append`` по id). В MAX прочитанным не отмечаем."""
        fresh = [c for c in sorted(self._all_chats(), key=lambda x: -(getattr(x, "last_event_time", 0) or 0))
                 if _secs(getattr(c, "last_event_time", 0)) > since][:self.CATCHUP_CHATS]
        items = []
        for c in fresh:
            try:
                got = await self._api().fetch_history(int(c.id), backward=self.CATCHUP_PER_CHAT)
            except Exception:
                continue
            for m in got:
                if _secs(m.time) > since and (row := self._row(m, c.id)) is not None:
                    items.append(row)
        M.inbox_append(self.d, items)

    async def inbox(self, since: float = 0) -> dict:
        try:
            await self._ready()
            if time.monotonic() - self.loaded > 300:
                await self._load_all()
            await self._catch_up(float(since))
        except Exception as e:                               # не на связи — отдаём то, что уже накоплено
            if not self.lost:                                # о слетевшем входе уже записано один раз
                print(f"{time.strftime('%H:%M:%S')} maxweb inbox: {type(e).__name__}: {str(e)[:120]}",
                      file=sys.stderr, flush=True)
        return {"items": M.inbox_read(self.d, float(since))}

    async def send(self, params: dict) -> dict:
        await self._ready()
        sent = await self._api().send_message(int(params["chat"]), str(params["text"]))
        mid = getattr(sent, "id", None) or (sent.get("id") if isinstance(sent, dict) else None)
        return {"ok": True, "sent": True, "message_id": str(mid or "")}
