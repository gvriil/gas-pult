"""#1007: VK (сообщество) и MAX (бот) по официальным API с ключом — на локальном двойнике сервера (имитация)."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from gas_pult import messengers as M
from gas_pult.messengers import panel, tokenbot

TOKEN = "t" * 40
SENT = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, obj, code=200):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        SENT.append((self.path, body, self.headers.get("Authorization")))
        self.reply({"success": True})

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        auth = self.headers.get("Authorization", "")
        host = f"http://127.0.0.1:{self.server.server_address[1]}"
        p = u.path
        if p.startswith("/vk/"):
            if auth != f"Bearer {TOKEN}":
                return self.reply({"error": {"error_code": 5, "error_msg": "bad"}})
            m = p[4:]
            if m == "groups.getById":
                return self.reply({"response": {"groups": [{"id": 77, "name": "Кафе «Лагода»"}]}})
            if m == "groups.getLongPollServer":
                return self.reply({"response": {"server": host + "/lp", "key": "k", "ts": "1"}})
            if m == "messages.getConversations":
                return self.reply({"response": {"items": [{"conversation": {"peer": {"id": 5, "type": "user"},
                                                                            "unread_count": 2}}],
                                                "profiles": [{"id": 5, "first_name": "Анна", "last_name": "К."}]}})
            if m == "messages.getHistory":
                items = [{"id": 2, "date": 20, "from_id": 77, "out": 1, "text": "ок"},
                         {"id": 1, "date": 10, "from_id": 5, "out": 0, "text": "привет"}]
                return self.reply({"response": {"items": items}})
            if m == "messages.send":
                SENT.append(("vk.send", q, auth))
                return self.reply({"response": 9})
        if p == "/lp":
            return self.reply({"ts": "2", "updates": [{"type": "message_new", "object": {"message": {
                "id": 11, "date": 30, "peer_id": 5, "from_id": 5, "text": "заказ на пятницу"}}}]})
        if p == "/max/me":
            ok = auth == TOKEN
            return self.reply({"user_id": 1, "name": "Бот кафе"}) if ok else self.reply({"code": "verify"}, 401)
        if p == "/max/updates":
            return self.reply({"marker": 5, "updates": [{"update_type": "message_created", "message": {
                "sender": {"user_id": 9, "name": "Борис"}, "recipient": {"chat_id": 42}, "timestamp": 40000,
                "body": {"mid": "m1", "text": "можно столик?"}}}]})
        if p == "/max/chats":
            return self.reply({"chats": [{"chat_id": 42, "title": "Борис", "type": "dialog"}]})
        if p == "/max/messages":
            return self.reply({"messages": [{"timestamp": 40000, "sender": {"name": "Борис"},
                                             "body": {"mid": "m1", "text": "можно столик?"}}]})
        self.reply({}, 404)


@pytest.fixture
def api(monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("GAS_MSG_VK_API", base + "/vk")
    monkeypatch.setenv("GAS_MSG_MAX_API", base + "/max")
    SENT.clear()
    yield base
    srv.shutdown()


def run(coro):
    return asyncio.run(coro)


def test_vk_community_connect_read_poll_and_send(api):
    d = M.svc_dir("vk")

    async def go():
        b = tokenbot.Vk(d)
        with pytest.raises(ValueError, match="ключ сообщества"):
            await b.token("короткий")
        with pytest.raises(RuntimeError, match="ключ не принят"):
            await b.token("x" * 40)
        r = await b.token(TOKEN)
        await asyncio.sleep(0.5)                                       # Long Poll принёс сообщение
        chats, hist = await b.chats(), await b.messages("5")
        await b.send({"chat": "5", "text": "Ждём вас в пятницу"})
        await b.stop()
        return r, chats, hist
    r, chats, hist = run(go())
    assert r["who"] == "Кафе «Лагода»" and (d / "token.json").stat().st_mode & 0o777 == 0o600
    assert chats["chats"][0]["name"] == "Анна К." and hist["messages"][0]["text"] == "привет"
    assert any(x["text"] == "заказ на пятницу" for x in M.inbox_read(d))
    assert next(s for s in SENT if s[0] == "vk.send")[1]["peer_id"] == "5"
    assert TOKEN not in json.dumps(M.state("vk")) and TOKEN not in json.dumps(M.card("vk"))     # ключ наружу не уходит


def test_max_bot_connect_read_poll_and_send(api):
    d = M.svc_dir("max")

    async def go():
        b = tokenbot.Max(d)
        with pytest.raises(RuntimeError):                               # чужой токен — 401 с понятным текстом
            await b.token("z" * 40)
        r = await b.token(TOKEN)
        await asyncio.sleep(0.5)
        chats, hist = await b.chats(), await b.messages("42")
        await b.send({"chat": "42", "text": "Да, столик на 19:00"})
        await b.stop()
        return r, chats, hist
    r, chats, hist = run(go())
    assert r["who"] == "Бот кафе" and chats["chats"][0]["name"] == "Борис" and hist["messages"][0]["from"] == "Борис"
    assert any(x["text"] == "можно столик?" and x["chat"] == "42" for x in M.inbox_read(d))
    _, body, auth = next(s for s in SENT if s[0].startswith("/max/messages"))
    assert body == {"text": "Да, столик на 19:00"} and auth == TOKEN


def test_catalog_vk_max_and_personal_vk_is_explained():
    ids = {c["id"]: c for c in M.CATALOG}
    assert ids["vk"]["kind"] == "token" and ids["max"]["kind"] == "token"
    assert ids["vk-personal"]["kind"] == "off" and "access-rights" in ids["vk-personal"]["how"]
    cards = {c["id"]: c for c in M.states()["cards"]}
    assert cards["vk"]["inputs"] == ["token"] and cards["max"]["post"] == ["token"]
    assert cards["vk-personal"]["state"] == "unavailable"


def test_token_endpoint_needs_consent_and_only_vk_max(monkeypatch):
    with pytest.raises(M.ConsentRequired):
        panel.post("/api/messengers/token", {"svc": "vk", "token": TOKEN}, 1)
    M.consent("whatsapp", 1, True)
    with pytest.raises(ValueError, match="только для VK и MAX"):
        panel.post("/api/messengers/token", {"svc": "whatsapp", "token": TOKEN}, 1)
    M.consent("vk", 1, True)
    monkeypatch.setattr(M, "call", lambda svc, op, **k: {"ok": True, "who": "Сообщество"})
    assert panel.post("/api/messengers/token", {"svc": "vk", "token": TOKEN}, 1)["who"] == "Сообщество"


def test_max_falls_back_to_old_host_only_on_certificate_error(monkeypatch):
    monkeypatch.delenv("GAS_MSG_MAX_API", raising=False)
    seen = []

    def fake(method, url, headers, body=None, timeout=40):
        seen.append(url)
        if "platform-api2" in url:
            raise RuntimeError("сервер не ответил: [SSL: CERTIFICATE_VERIFY_FAILED]")
        return {"name": "Бот"}
    monkeypatch.setattr(tokenbot, "_http", fake)
    assert tokenbot.Max(M.svc_dir("max"))._api("GET", "/me", TOKEN) == {"name": "Бот"}
    assert seen == ["https://platform-api2.max.ru/me", "https://platform-api.max.ru/me"]
    monkeypatch.setattr(tokenbot, "_http", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("сервер ответил 401")))
    with pytest.raises(RuntimeError, match="401"):
        tokenbot.Max(M.svc_dir("max"))._api("GET", "/me", TOKEN)
