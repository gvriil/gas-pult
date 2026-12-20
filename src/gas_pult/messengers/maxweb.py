"""MAX, личный аккаунт — как «ещё одно устройство» по QR (веб-клиент MAX), решение владельца 20.12 и 0014 (фаза теста).

Официального API личного аккаунта у MAX нет (dev.max.ru: только боты, мини-приложения, каналы). Мост входит так же, как
web.max.ru: WebSocket MAX, QR → подтверждение в приложении MAX («Устройства» → привязать) → сессия. Работает через
неофициальную библиотеку PyMax (``maxapi-python``, MIT; ставится в свой venv ``maxweb/venv`` самим пультом,
``install.install_maxweb``). Проверено 20.12 с сервера: запрос QR отвечает ``https://max.ru/:auth/<id>``; скан и
дальнейшее — с телефона владельца не проверено.

Чтение чатов и истории — сразу; ответ — только подтверждённым черновиком (``host.apply``). Сессия — ``work/session.db``
(0600), «Отключить» стирает её, переписка остаётся (``inbox.jsonl``). Библиотека импортируется только в процессе моста.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from gas_pult import messengers as M

QR_WAIT = 25


def _secs(t) -> float:
    """Время MAX — секунды или миллисекунды Unix: приводим к секундам."""
    t = float(t or 0)
    return t / 1000 if t > 1e11 else t


class MaxWeb:
    OPS = ("status", "link", "chats", "messages", "inbox")

    def __init__(self, d: Path):
        self.d, self.client, self.task = d, None, None
        self.qr, self.err, self.ready = "", "", False
        self.work = d / "work"

    # ---------- запуск ----------
    def _session(self) -> Path:
        return self.work / "session.db"

    def _new_client(self):
        from pymax import ExtraConfig, WebClient  # только в процессе моста (внешний пакет)
        outer = self

        class Show:
            async def show_qr(self, qr_url: str) -> None:
                outer.qr = str(qr_url)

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

    async def _run(self):
        try:
            await self.client.start()
        except asyncio.CancelledError:
            raise
        except Exception as e:                              # QR истёк, отказ MAX, сеть — текстом, без секретов
            self.err = str(e)[:200] or type(e).__name__
        finally:
            self.ready = False

    def _launch(self):
        self.err, self.qr, self.ready = "", "", False
        self.client = self._new_client()
        self.task = asyncio.ensure_future(self._run())

    async def start(self):
        if M.account("maxweb") and self._session().is_file():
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
        me = getattr(client, "me", None)
        who = ""
        for n in getattr(me, "names", None) or []:
            who = getattr(n, "name", "") or ""
            if who:
                break
        M.write_private(self.d / "account.json", json.dumps({"connected": True, "who": M.mask(who or "MAX")}))
        self.qr, self.ready = "", True
        sess = self._session()
        if sess.is_file():
            sess.chmod(0o600)

    def _on_message(self, m):
        text = getattr(m, "text", "") or ""
        me = getattr(getattr(self.client, "me", None), "id", None)
        if not text or getattr(m, "sender", None) == me:
            return
        M.inbox_append(self.d, [{"id": str(getattr(m, "id", "")), "chat": str(getattr(m, "chat_id", "")),
                                 "name": self._name(getattr(m, "sender", None)), "from": self._name(m.sender),
                                 "ts": _secs(getattr(m, "time", 0)) or time.time(), "text": text[:2000]}])

    def _name(self, uid) -> str:
        for u in (getattr(self.client, "contacts", None) or []):
            if u is not None and getattr(u, "id", None) == uid:
                for n in getattr(u, "names", None) or []:
                    if getattr(n, "name", None):
                        return n.name
        return ""

    # ---------- операции ----------
    async def status(self) -> dict:
        return {"linked": bool(M.account("maxweb")), "ready": self.ready, "qr": bool(self.qr), "error": self.err}

    async def link(self) -> dict:
        """QR для привязки: ссылка (панель рисует картинку). Подключён — ``linked``; QR истёк — выдаём новый."""
        if M.account("maxweb") and self.ready:
            return {"linked": True}
        if not self.task or self.task.done():
            if not M.account("maxweb"):                     # неудачная попытка мешает новой — чистый лист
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

    def _api(self):
        if not (self.client and self.ready):
            raise RuntimeError("MAX не на связи — привяжите устройство или повторите через минуту")
        return self.client._app.api.messages

    async def chats(self, limit: int = 40) -> dict:
        out = []
        for c in (getattr(self.client, "chats", None) or [])[:int(limit)]:
            me = getattr(getattr(self.client, "me", None), "id", None)
            others = [p for p in (getattr(c, "participants", None) or {}) if p != me]
            name = getattr(c, "title", None) or (self._name(others[0]) if others else "") or "Без названия"
            kind = "group" if getattr(c, "title", None) else "user"
            out.append({"id": str(c.id), "name": name, "kind": kind, "last": getattr(c, "last_event_time", 0)})
        return {"chats": out}

    async def messages(self, chat: str = "", limit: int = 30) -> dict:
        got = await self._api().fetch_history(int(chat), backward=min(int(limit), 100))
        me = getattr(getattr(self.client, "me", None), "id", None)
        rows = [{"id": m.id, "ts": _secs(m.time),
                 "from": "Вы" if m.sender == me else self._name(m.sender), "text": m.text or "[вложение]"}
                for m in sorted(got, key=lambda x: x.time or 0)]
        return {"messages": rows}

    async def inbox(self, since: float = 0) -> dict:
        return {"items": M.inbox_read(self.d, float(since))}

    async def send(self, params: dict) -> dict:
        await self._api().send_message(int(params["chat"]), str(params["text"]))
        return {"ok": True, "sent": True}
