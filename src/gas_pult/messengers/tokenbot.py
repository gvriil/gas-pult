"""VK (сообщество) и MAX (бот) — по официальным API с ключом: человек один раз вставляет ключ, пульт проверяет его,
слушает входящие (Long Poll) и читает чаты; отправка — только подтверждённым черновиком (``host.apply``).

Первоисточники (проверено 20.12):
- VK: сообщения сообществ — https://dev.vk.com/ru/api/community-messages/getting-started (ключ сообщества с правом
  ``messages``, заголовок ``Authorization: Bearer``); события — https://dev.vk.com/ru/api/bots-long-poll/getting-started.
  Личный аккаунт: право ``messages`` для ключа пользователя «для новых приложений не выдаётся»
  (https://dev.vk.com/ru/reference/access-rights), поэтому личные сообщения VK официальным путём недоступны.
- MAX: https://dev.max.ru/docs-api — токен бота в заголовке ``Authorization``, адрес ``platform-api2.max.ru``
  (запасной — ``platform-api.max.ru``), события — ``GET /updates`` (Long Polling).
  Платформа — для юрлиц, ИП и самозанятых, резидентов РФ; API личного аккаунта нет.

Ключ — файл ``token.json`` (0600) в папке моста, обратно не возвращается и в журнал не пишется. Базовые адреса можно
переопределить (``GAS_MSG_VK_API``, ``GAS_MSG_MAX_API``) — для проверки на локальном двойнике.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from gas_pult import messengers as M

VK_API = "https://api.vk.com/method"
VK_V = "5.199"
MAX_API = "https://platform-api2.max.ru"           # основной; нужен сертификат Минцифры (см. docs/connectors/max.md)
MAX_API_OLD = "https://platform-api.max.ru"        # запасной, если сертификат не доверен
TIMEOUT = 40


def _http(method: str, url: str, headers: dict, body: dict | None = None, timeout: float = TIMEOUT) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raw = e.read() or b"{}"
        try:
            err = json.loads(raw)
        except ValueError:
            err = {}
        raise RuntimeError(_why(err) or f"сервер ответил {e.code}") from None
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise RuntimeError(f"сервер не ответил: {getattr(e, 'reason', e)}") from None
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        raise RuntimeError("сервер ответил непонятно") from None


def _why(err: dict) -> str:
    e = err.get("error")
    if isinstance(e, dict):                                # VK: {"error": {"error_code", "error_msg"}}
        return {5: "ключ не принят — проверьте, что скопировали ключ сообщества целиком",
                15: "у ключа нет права «сообщения» — создайте ключ с правом «Сообщения сообщества»",
                7: "нет прав на это действие"}.get(e.get("error_code"), str(e.get("error_msg") or "")[:160])
    return str(err.get("message") or err.get("code") or e or "")[:160]


class _Base:
    OPS = ("status", "token", "chats", "messages", "inbox")
    svc = ""

    def __init__(self, d: Path):
        self.d, self.task, self.cfg = d, None, {}

    def _token(self) -> str:
        rec = M.read_json(self.d / "token.json")
        if not isinstance(rec, dict) or not rec.get("token"):
            raise ValueError("нет ключа — вставьте его на экране подключения")
        return str(rec["token"])

    async def _run(self, fn, *a, **k):
        return await asyncio.get_running_loop().run_in_executor(None, functools.partial(fn, *a, **k))

    async def start(self):
        if (self.d / "token.json").is_file() and M.account(self.svc):
            self.task = asyncio.ensure_future(self._poll())

    async def stop(self):
        if self.task:
            self.task.cancel()

    async def status(self) -> dict:
        return {"connected": bool(M.account(self.svc)), "polling": bool(self.task and not self.task.done())}

    async def _saved(self, token: str, who: str, extra: dict | None = None) -> dict:
        M.write_private(self.d / "token.json", json.dumps({"token": token, **(extra or {})}))
        M.write_private(self.d / "account.json", json.dumps({"connected": True, "who": who}))
        if self.task:
            self.task.cancel()
        self.task = asyncio.ensure_future(self._poll())
        return {"ok": True, "who": who}

    async def _poll(self):
        backoff = 2
        while True:
            try:
                await self._poll_once()
                backoff = 2
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)


class Vk(_Base):
    """Сообщество VK: ключ сообщества → Bots Long Poll → входящие; чаты и история — messages.*."""
    svc = "vk"

    def _api(self, method: str, token: str, **params) -> dict:
        base = os.environ.get("GAS_MSG_VK_API", VK_API)
        q = urllib.parse.urlencode({"v": VK_V, **{k: v for k, v in params.items() if v is not None}})
        out = _http("GET", f"{base}/{method}?{q}", {"Authorization": f"Bearer {token}"})
        if "error" in out:
            raise RuntimeError(_why(out) or "VK вернул ошибку")
        return out.get("response") or {}

    async def token(self, token: str = "") -> dict:
        token = str(token or "").strip()
        if len(token) < 20:
            raise ValueError("ключ сообщества — длинная строка из настроек сообщества (Работа с API → Ключи доступа)")
        r = await self._run(self._api, "groups.getById", token)
        g = (r.get("groups") if isinstance(r, dict) else r) or [{}]
        g = g[0] if g else {}
        if not g.get("id"):
            raise ValueError("это ключ не сообщества — нужен ключ доступа сообщества с правом «Сообщения»")
        await self._run(self._api, "groups.getLongPollServer", token, group_id=g["id"])   # право и Long Poll включены?
        return await self._saved(token, str(g.get("name") or f"сообщество {g['id']}")[:60], {"group_id": g["id"]})

    async def _poll_once(self):
        token, gid = self._token(), (M.read_json(self.d / "token.json") or {}).get("group_id")
        lp = await self._run(self._api, "groups.getLongPollServer", token, group_id=gid)
        ts = lp["ts"]
        while True:
            url = f"{lp['server']}?act=a_check&key={lp['key']}&ts={ts}&wait=25"
            r = await self._run(_http, "GET", url, {}, None, 40)
            if "failed" in r:
                if r["failed"] == 1:
                    ts = r.get("ts", ts)
                    continue
                return                                         # ключ или сервер устарели — новый круг
            ts = r.get("ts", ts)
            items = []
            for u in r.get("updates") or []:
                m = (u.get("object") or {}).get("message") if u.get("type") == "message_new" else None
                if m and m.get("text"):
                    items.append({"id": str(m.get("id") or ""), "chat": str(m.get("peer_id")), "name": "",
                                  "from": str(m.get("from_id")), "ts": float(m.get("date") or time.time()),
                                  "text": str(m["text"])[:2000]})
            M.inbox_append(self.d, items)

    async def chats(self, limit: int = 40) -> dict:
        r = await self._run(self._api, "messages.getConversations", self._token(), count=min(int(limit), 100),
                            extended=1)
        names = {p["id"]: " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x) or p.get("name", "")
                 for p in (r.get("profiles") or []) + [{"id": -g["id"], "name": g.get("name", "")}
                                                       for g in r.get("groups") or []]}
        out = []
        for it in r.get("items") or []:
            c = it.get("conversation") or {}
            pid = (c.get("peer") or {}).get("id")
            kind = "user" if (c.get("peer") or {}).get("type") == "user" else "group"
            name = names.get(pid) or (c.get("chat_settings") or {}).get("title") or "Без имени"
            out.append({"id": str(pid), "name": name, "unread": c.get("unread_count", 0), "kind": kind})
        return {"chats": out}

    async def messages(self, chat: str = "", limit: int = 30) -> dict:
        r = await self._run(self._api, "messages.getHistory", self._token(), peer_id=int(chat),
                            count=min(int(limit), 200))
        out = [{"id": m.get("id"), "ts": m.get("date"), "out": m.get("out") == 1, "from": str(m.get("from_id")),
                "text": m.get("text") or "[вложение]"} for m in reversed(r.get("items") or [])]
        return {"messages": out}

    async def inbox(self, since: float = 0) -> dict:
        return {"items": M.inbox_read(self.d, float(since))}

    async def send(self, params: dict) -> dict:
        await self._run(self._api, "messages.send", self._token(), peer_id=int(params["chat"]),
                        message=str(params["text"]), random_id=random.randint(1, 2**31 - 1))
        return {"ok": True, "sent": True}


class Max(_Base):
    """Бот MAX: токен бота → GET /updates (Long Polling) → входящие; чаты и история — GET /chats, /messages."""
    svc = "max"

    def _api(self, method: str, path: str, token: str, params: dict | None = None, body: dict | None = None,
             timeout: float = TIMEOUT) -> dict:
        q = ("?" + urllib.parse.urlencode(params)) if params else ""
        bases = [os.environ["GAS_MSG_MAX_API"]] if os.environ.get("GAS_MSG_MAX_API") else [MAX_API, MAX_API_OLD]
        for i, base in enumerate(bases):
            try:
                return _http(method, f"{base}{path}{q}", {"Authorization": token}, body, timeout)
            except RuntimeError as e:
                if i + 1 == len(bases) or "CERTIFICATE" not in str(e).upper():     # только «сертификат не доверен»
                    raise
        raise RuntimeError("MAX недоступен")

    async def token(self, token: str = "") -> dict:
        token = str(token or "").strip()
        if len(token) < 20:
            raise ValueError("токен бота — длинная строка из кабинета MAX для партнёров (Чат-боты → Интеграция)")
        me = await self._run(self._api, "GET", "/me", token)
        if not me.get("user_id") and not me.get("name"):
            raise ValueError("токен не принят — проверьте, что скопировали его целиком")
        return await self._saved(token, str(me.get("name") or me.get("username") or "бот MAX")[:60])

    async def _poll_once(self):
        token, marker = self._token(), None
        while True:
            params = {"timeout": 30, "types": "message_created", **({"marker": marker} if marker else {})}
            r = await self._run(self._api, "GET", "/updates", token, params, None, 45)
            marker = r.get("marker", marker)
            items = []
            for u in r.get("updates") or []:
                m = u.get("message") if u.get("update_type") == "message_created" else None
                text = ((m or {}).get("body") or {}).get("text")
                if m and text:
                    rec, snd = m.get("recipient") or {}, m.get("sender") or {}
                    items.append({"id": str((m.get("body") or {}).get("mid") or ""),
                                  "chat": str(rec.get("chat_id") or snd.get("user_id")),
                                  "name": str(snd.get("name") or ""), "from": str(snd.get("name") or ""),
                                  "ts": float(m.get("timestamp") or 0) / 1000 or time.time(), "text": str(text)[:2000]})
            M.inbox_append(self.d, items)

    async def chats(self, limit: int = 40) -> dict:
        r = await self._run(self._api, "GET", "/chats", self._token(), {"count": min(int(limit), 100)})
        return {"chats": [{"id": str(c.get("chat_id")), "name": c.get("title") or "Без названия",
                           "kind": "user" if c.get("type") == "dialog" else "group", "unread": 0}
                          for c in r.get("chats") or []]}

    async def messages(self, chat: str = "", limit: int = 30) -> dict:
        params = {"chat_id": chat, "count": min(int(limit), 100)}
        r = await self._run(self._api, "GET", "/messages", self._token(), params)
        out = [{"id": (m.get("body") or {}).get("mid"), "ts": float(m.get("timestamp") or 0) / 1000,
                "from": (m.get("sender") or {}).get("name", ""),
                "text": (m.get("body") or {}).get("text") or "[вложение]"} for m in reversed(r.get("messages") or [])]
        return {"messages": out}

    async def inbox(self, since: float = 0) -> dict:
        return {"items": M.inbox_read(self.d, float(since))}

    async def send(self, params: dict) -> dict:
        await self._run(self._api, "POST", "/messages", self._token(), {"chat_id": params["chat"]},
                        {"text": str(params["text"])})
        return {"ok": True, "sent": True}
