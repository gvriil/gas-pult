"""Telegram — свой аккаунт человека через MTProto (Telethon, официальный клиентский API со своим api_id).

Работает внутри процесса моста (``host.py``), запущенного Python с Telethon (``messengers.telethon_python``).
Вход: номер → код (приходит в приложение Telegram или SMS) → облачный пароль, если включён. Номер не хранится
(в ``account.json`` — только последние 4 цифры); сессия — ``tg.session`` (0600), api_id/api_hash — ``api.json`` (0600).

Вход общий с агентами (``shared``, 01.01): у владельца Telegram уже подключён коннектором ``tgself_mcp``, второй вход не
нужен. Каждый запрос — короткое подключение тем же входом и под тем же замком: два соединения одного входа сразу
Telegram сбрасывает у всех (``AUTH_KEY_DUPLICATED``, core.telegram.org/api/errors). Постоянной связи мост не держит.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path

from gas_pult import messengers as M
from gas_pult.connectors import _core

LOST = ("не авторизована", "AuthKey", "SessionRevoked", "SessionExpired")   # вход сбросился: повтор не поможет
SERVICE = 777000                                           # служебный чат Telegram: сюда приходят коды входа


class Telegram:
    OPS = ("status", "login", "code", "password", "chats", "messages", "inbox", "contacts")

    def __init__(self, d: Path, session: str | None = None, api: dict | None = None, shared: bool = False):
        self.d, self.session = d, session or str(d / "tg")
        self.api, self.client, self.phone, self.hash = api, None, "", ""
        self.shared, self.turn = shared, asyncio.Lock()

    async def _do(self, work):
        """Выполнить ``work(client)``: свой вход — по связи моста, вход агентов — коротким подключением по очереди."""
        if not self.shared:
            return await work(await self._client())
        from gas_pult.connectors import tgself_mcp as T
        async with self.turn:                              # внутри моста — тоже по одному
            try:
                res = await asyncio.to_thread(T._run, work)
            except _core.ToolError as e:
                if any(x in str(e) for x in LOST):         # «нужен вход» видно в «огоньке», а не тихая пустая лента
                    M.set_link_state(self.d, "login")
                raise
        if M.link_state(self.d):
            M.set_link_state(self.d)
        return res

    def _own(self):
        if self.shared:
            raise ValueError("Telegram уже подключён через вход агентов — номер и код не нужны")

    def _api(self) -> dict:
        api = self.api or M.read_json(self.d / "api.json") or M.app_api()
        if not isinstance(api, dict) or not api.get("api_id") or not api.get("api_hash"):
            raise ValueError(
                "на сервере нет ключей приложения Telegram — их один раз задаёт владелец (docs/MESSENGERS.md)")
        return api

    async def _client(self):
        if self.client is None:
            from telethon import TelegramClient  # только в процессе моста (внешний пакет)
            api = self._api()
            old = os.umask(0o077)                          # файл сессии — 0600 с рождения
            try:
                self.client = TelegramClient(self.session, int(api["api_id"]), str(api["api_hash"]),
                                             device_model="gas-pult", app_version="gas-pult")
                await self.client.connect()
            finally:
                os.umask(old)
        return self.client

    def _secure(self):
        f = Path(self.session + ".session")
        if f.exists():
            f.chmod(0o600)

    async def start(self):
        if self.shared:                                    # связь — только на время запроса
            return
        if (self.d / "api.json").is_file() or self.api or M.app_api():
            try:
                await self._client()
            except Exception:                              # нет сети — подключимся при первом запросе
                self.client = None

    async def stop(self):
        if self.client is not None:
            await self.client.disconnect()
            self.client = None

    async def status(self) -> dict:
        if self.shared:                                    # без подключения: вход проверяет каждый запрос
            lost = M.link_state(self.d).get("state") == "login"
            return {"authorized": not lost, "shared": True, **({"linked": False} if lost else {})}
        c = await self._client()
        return {"authorized": bool(await c.is_user_authorized())}

    async def login(self, phone: str = "") -> dict:
        self._own()
        phone = "+" + re.sub(r"\D", "", str(phone))
        if not 8 <= len(phone) <= 16:
            raise ValueError("номер — с кодом страны, например +7 999 123-45-67")
        c = await self._client()
        sent = await c.send_code_request(phone)
        self.phone, self.hash = phone, sent.phone_code_hash
        where = {"SentCodeTypeApp": "app", "SentCodeTypeSms": "sms"}.get(type(sent.type).__name__, "other")
        return {"sent": where}

    async def _done(self) -> dict:
        me = await self.client.get_me()
        who = M.mask(getattr(me, "phone", "") or self.phone)
        M.write_private(self.d / "account.json", json.dumps({"connected": True, "who": who}))
        self._secure()
        self.phone = self.hash = ""
        return {"ok": True, "who": who}

    async def code(self, code: str = "") -> dict:
        self._own()
        from telethon.errors import SessionPasswordNeededError
        if not self.hash:
            raise ValueError("сначала запросите код")
        try:
            await self.client.sign_in(phone=self.phone, code=re.sub(r"\D", "", str(code)),
                                      phone_code_hash=self.hash)
        except SessionPasswordNeededError:
            return {"need": "password"}
        return await self._done()

    async def password(self, password: str = "") -> dict:
        self._own()
        await self.client.sign_in(password=str(password))
        return await self._done()

    async def chats(self, limit: int = 40) -> dict:
        async def work(c):
            out = []
            async for d in c.iter_dialogs(limit=min(int(limit), 200)):
                kind = "user" if d.is_user else "group" if d.is_group else "channel"
                out.append({"id": str(d.id), "name": d.name or "", "unread": d.unread_count, "kind": kind,
                            "last": d.date.timestamp() if d.date else 0})
            return {"chats": out}
        return await self._do(work)

    async def contacts(self, limit: int = 300) -> dict:
        """Признаки собеседников для объединения контактов: телефон и ник у личных чатов (то, что Telegram отдаёт самому
        человеку — книга контактов и открытые профили). Группы и каналы не отдаём; тексты не трогаем."""
        async def work(c):
            out = []
            async for d in c.iter_dialogs(limit=min(int(limit), 500)):
                if not d.is_user:
                    continue
                e = d.entity
                if getattr(e, "bot", False):
                    continue
                out.append({"chat": str(d.id), "phone": getattr(e, "phone", "") or "",
                            "nick": getattr(e, "username", "") or "", "name": d.name or ""})
            return {"contacts": out}
        return await self._do(work)

    async def messages(self, chat: str = "", limit: int = 30) -> dict:
        async def work(c):
            out = []
            async for m in c.iter_messages(int(chat), limit=min(int(limit), 200)):
                s = m.sender
                names = (getattr(s, "first_name", "") or "", getattr(s, "last_name", "") or "")
                out.append({"id": m.id, "ts": m.date.timestamp() if m.date else 0, "out": bool(m.out),
                            "from": " ".join(x for x in names if x) or getattr(s, "title", "") or "",
                            "text": m.text or ("[файл]" if m.file else "")})
            out.reverse()
            return {"messages": out}
        return await self._do(work)

    async def inbox(self, since: float = 0, limit: int = 20) -> dict:
        """Непрочитанные входящие новее ``since`` — для «Сегодня» и «Входящих». Отметку «прочитано» не ставит: человек
        прочитает сам."""
        pick = self._last if self.shared else self._unread
        return await self._do(lambda c: pick(c, float(since), int(limit)))

    async def _unread(self, c, since: float, limit: int) -> dict:
        """Свой вход: до 3 последних сообщений на чат — связь уже открыта."""
        out = []
        async for d in c.iter_dialogs(limit=60):
            if not d.unread_count or d.archived:
                continue
            async for m in c.iter_messages(d.entity, limit=min(d.unread_count, 3)):
                ts = m.date.timestamp() if m.date else 0
                if m.out or ts < since:
                    continue
                s = m.sender
                who = getattr(s, "first_name", "") or getattr(s, "title", "") or ""
                out.append({"chat": str(d.id), "name": d.name or "", "from": who, "ts": ts,
                            "text": (m.text or ("[файл]" if m.file else ""))[:300]})
            if len(out) >= limit:
                break
        return {"items": out}

    async def _last(self, c, since: float, limit: int) -> dict:
        """Вход агентов: последнее сообщение каждого непрочитанного чата — одним запросом, чтобы не держать очередь. Без
        каналов, ботов, архива и групп без звука: там не пишут лично вам. Без служебного чата: в нём коды входа."""
        out, now = [], time.time()
        async for d in c.iter_dialogs(limit=60):
            m = d.message
            ts = m.date.timestamp() if m is not None and m.date else 0
            if not d.unread_count or d.archived or m is None or m.out or ts < since or d.id == SERVICE:
                continue
            if not (d.is_user or d.is_group) or getattr(d.entity, "bot", False) or (d.is_group and _muted(d, now)):
                continue
            s = m.sender
            who = getattr(s, "first_name", "") or getattr(s, "title", "") or ""
            out.append({"chat": str(d.id), "id": m.id, "name": d.name or "", "ts": ts,
                        "from": f"{d.name} · {who}" if d.is_group and who else who or d.name or "",
                        "text": (m.text or ("[файл]" if m.file else ""))[:300]})
            if len(out) >= limit:
                break
        return {"items": out}

    async def send(self, params: dict) -> dict:
        async def work(c):
            try:
                sent = await c.send_message(int(params["chat"]), str(params["text"]))
            except (OSError, asyncio.CancelledError) as e:   # связь оборвалась на отправке: ушло или нет — не знаем
                raise _core.ToolError(f"связь с Telegram оборвалась во время отправки ({type(e).__name__}), итог "
                                      "НЕИЗВЕСТНО — проверьте чат") from None
            if not (mid := getattr(sent, "id", None)):       # без id сообщения «отправлено» не пишем
                raise _core.ToolError("Telegram не вернул id сообщения: итог НЕИЗВЕСТНО — проверьте чат")
            return {"ok": True, "sent": True, "message_id": mid}
        return await self._do(work)


def _muted(d, now: float) -> bool:
    """Звук чата выключен (``notify_settings.mute_until`` в будущем)."""
    until = getattr(getattr(getattr(d, "dialog", None), "notify_settings", None), "mute_until", None)
    return bool(until) and (until.timestamp() if hasattr(until, "timestamp") else float(until)) > now
