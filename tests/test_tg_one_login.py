"""Один вход Telegram у владельца: пульт показывает чаты через вход, который уже есть у агентов (01.01.2027).

Без сети и без настоящего входа: папка агентов — временная, Telethon — подделка в ``sys.modules``. Главное: чужой
человек этот вход не получает, два подключения одновременно не открываются, «Отключить» вход агентов не трогает.
"""

import asyncio
import contextlib
import fcntl
import importlib.machinery
import json
import os
import subprocess
import sys
import threading
import time
import types
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from gas_pult import config
from gas_pult import messengers as M
from gas_pult.connectors import _core, tgself_mcp
from gas_pult.hub import feed
from gas_pult.messengers import host as H
from gas_pult.messengers import panel
from gas_pult.messengers.tg import SERVICE, Telegram

NOW = time.time()


def msg(i=1, text="привет", out=False, ts=None, who="Анна"):
    return NS(id=i, text=text, out=out, file=None, date=datetime.fromtimestamp(NOW if ts is None else ts),
              sender=NS(first_name=who, last_name="", title=""))


def dlg(i, name, kind="user", unread=1, m=None, **kw):
    """Чат, как его отдаёт Telethon: ``kw`` — ``archived``, ``bot``, ``mute`` (до какого времени звук выключен)."""
    m = msg(who=name) if m is None else m
    return NS(id=i, name=name, unread_count=unread, is_user=kind == "user", is_group=kind == "group",
              is_channel=kind == "channel", archived=kw.get("archived", False), message=m, date=m.date,
              entity=NS(id=i, bot=kw.get("bot", False), phone="", username=""),
              dialog=NS(notify_settings=NS(mute_until=kw.get("mute"))))


class Client:
    """Подделка Telethon: считает, сколько подключений открыто одновременно."""
    live = peak = opened = 0
    authorized, dialogs, sent, fail, no_id = True, [], [], None, False

    def __init__(self, session, api_id, api_hash, **kw):
        self.session = session

    async def connect(self):
        Client.live, Client.opened = Client.live + 1, Client.opened + 1
        Client.peak = max(Client.peak, Client.live)
        await asyncio.sleep(0.02)

    async def disconnect(self):
        Client.live -= 1

    async def is_user_authorized(self):
        return Client.authorized

    async def iter_dialogs(self, limit=None):
        for d in Client.dialogs[:limit]:
            yield d

    async def iter_messages(self, chat, limit=None, **kw):
        for m in [msg(2, "второе"), msg(1, "первое")][:limit]:
            yield m

    async def send_message(self, chat, text, **kw):
        if Client.fail:
            raise Client.fail
        Client.sent.append((chat, text))
        return NS(id=None if Client.no_id else 77)


@pytest.fixture(autouse=True)
def agents(monkeypatch, tmp_path):
    """Telegram уже подключён для агентов: настройки, файл входа и Python с Telethon — во временной папке."""
    for k in ("GAS_MSG_DIR", "GAS_MSG_PROGRAMS", "GAS_MSG_TELETHON_PY", "GAS_MSG_IDLE", "GAS_TG_LOCK_WAIT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))
    base = tmp_path / "agents"
    monkeypatch.setenv("GAS_TG_CONFIG_DIR", str(base))
    for d in ("config", "data", "venv/bin"):
        (base / d).mkdir(parents=True)
    (base / "config" / "config.yaml").write_text("telegram:\n  api_id: 1\n  api_hash: 'synthetic'\n")
    (base / "data" / "telegram_session.session").write_bytes(b"login of the agents")
    (base / "venv" / "bin" / "python").symlink_to(sys.executable)
    fake = types.ModuleType("telethon")
    fake.TelegramClient, fake.__spec__ = Client, importlib.machinery.ModuleSpec("telethon", None)
    monkeypatch.setitem(sys.modules, "telethon", fake)
    Client.live = Client.peak = Client.opened = 0
    Client.authorized, Client.fail, Client.no_id = True, None, False
    Client.dialogs, Client.sent = [dlg(1, "Анна"), dlg(-2, "Стройка", "group", unread=0)], []
    return base


def tg() -> Telegram:
    return Telegram(M.svc_dir("telegram"), shared=True)


def files(base) -> dict:
    return {str(p.relative_to(base)): p.read_bytes() for p in base.rglob("*") if p.is_file() and p.suffix != ".lock"}


# ---------- карточка и согласие ----------
def test_card_is_one_button_without_number():
    c = M.card("telegram")
    assert c["state"] == "consent" and c["shared"] and c["inputs"] == [] and c["post"] == ["consent"]
    assert "номер и код не нужны" in c["consent"]["text"] and "п. 1.5" not in c["consent"]["text"]
    assert not M.state("telegram")["connected"] and "telegram" not in M.connected()       # без выбора человека — нет


def test_one_press_connects():
    panel.post("/api/messengers/consent", {"svc": "telegram", "accepted": True}, 1)
    s = M.state("telegram")
    assert s["connected"] and s["shared"] and s["lamp"]["state"] == "online"
    assert M.card("telegram")["state"] == "connected"
    assert s["who"] == M.SHARED_WHO and "telegram" in M.connected()
    rec = json.loads((M.svc_dir("telegram") / "consent.json").read_text())
    assert rec["text"] == M.SHARED_TEXT and rec["by"] == "1"
    assert [x["state"] for x in feed.lights() if x["svc"] == "telegram"] == ["ok"]        # процесса нет — и не ждём


def test_without_agents_login_everything_is_as_before(agents):
    (agents / "data" / "telegram_session.session").unlink()
    c = M.card("telegram")
    assert not c.get("shared") and c["inputs"] == ["phone", "code", "password"]
    M.consent("telegram", 1, True)
    assert M.account("telegram") is None and "п. 1.5" in M.state("telegram")["text"]


def test_own_finished_login_is_more_important():
    M.write_private(M.svc_dir("telegram") / "account.json", json.dumps({"connected": True, "who": "*** 4567"}))
    M.consent("telegram", 1, True)
    assert not M.agents_login("telegram") and M.account("telegram")["who"] == "*** 4567"
    assert not M.state("telegram").get("shared")


# ---------- чужой человек вход владельца не получает ----------
@pytest.mark.parametrize("who", [42, "s:demo"])
def test_member_and_space_never_get_this_login(who):
    M.consent("telegram", 1, True)
    with M.person(config.data_dir(), who):
        assert not M.agents_login("telegram") and not M.card("telegram").get("shared")
        M.consent("telegram", who, True)
        assert M.account("telegram") is None and "telegram" not in M.connected()
        assert not H.backend_for("telegram", M.svc_dir("telegram")).shared


@pytest.mark.parametrize("programs", [False, True])
def test_bridge_process_of_a_member_never_gets_it(programs):
    """Процесс моста знает человека только по ``GAS_MSG_DIR`` — проверяем настоящим процессом."""
    def ask(folder):
        env = {**os.environ, "GAS_MSG_DIR": str(folder), "PYTHONPATH": str(M.SRC),
               **({"GAS_MSG_PROGRAMS": str(M.shared_root())} if programs else {})}
        code = "from gas_pult import messengers as M; print(M.agents_login('telegram'))"
        return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True,
                              timeout=60).stdout.strip()
    data = config.data_dir()
    assert ask(data / "messengers") == "True"                          # мост самого владельца
    assert ask(data / "people" / "42" / "messengers") == "False"
    assert ask(data / "spaces" / "demo" / "messengers") == "False"


# ---------- по очереди ----------
def test_requests_never_open_two_connections_at_once():
    M.consent("telegram", 1, True)
    t = tg()

    async def go():
        await t.start()
        assert Client.opened == 0                                      # постоянной связи мост не держит
        return await asyncio.gather(t.chats(), t.inbox(), t.messages(chat="1"), t.contacts())
    chats, inbox, messages, contacts = asyncio.run(go())
    assert (Client.opened, Client.peak, Client.live) == (4, 1, 0)
    assert [c["name"] for c in chats["chats"]] == ["Анна", "Стройка"] and inbox["items"][0]["name"] == "Анна"
    assert [m["text"] for m in messages["messages"]] == ["первое", "второе"]
    assert [c["name"] for c in contacts["contacts"]] == ["Анна"]


def test_bridge_waits_for_an_agent_and_then_refuses_clearly(monkeypatch):
    M.consent("telegram", 1, True)

    @contextlib.contextmanager
    def agent_is_busy():
        with open(tgself_mcp.lock_file(), "w") as f:                   # как агент: тот же файл замка
            fcntl.flock(f, fcntl.LOCK_EX)
            yield f
    with agent_is_busy() as f:
        threading.Timer(0.5, lambda: fcntl.flock(f, fcntl.LOCK_UN)).start()
        t0 = time.monotonic()
        assert asyncio.run(tg().chats())["chats"] and time.monotonic() - t0 > 0.3
    monkeypatch.setenv("GAS_TG_LOCK_WAIT", "0.3")
    with agent_is_busy():
        opened = Client.opened
        with pytest.raises(_core.ToolError, match="занята"):
            asyncio.run(tg().chats())
        assert Client.opened == opened                                 # без очереди не подключаемся
    assert M.lamp("telegram")["state"] == "online"                     # «занято» — не потеря входа


def test_bridge_is_started_with_a_short_queue(monkeypatch):
    M.consent("telegram", 1, True)
    got = {}
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: got.update(cmd=cmd, env=kw["env"]))
    with contextlib.suppress(M.BridgeError):
        M.spawn("telegram", wait=0)
    assert got["env"]["GAS_TG_LOCK_WAIT"] == "20"
    assert got["cmd"][0] == str(tgself_mcp.base() / "venv" / "bin" / "python")     # Telethon — тот же, что у агентов


def test_bridge_sleeps_and_nobody_keeps_it_running(monkeypatch):
    M.consent("telegram", 1, True)
    host = H.Host("telegram", M.svc_dir("telegram"), H.backend_for("telegram", M.svc_dir("telegram")))
    assert host.backend.shared and not host.keep_awake()
    monkeypatch.setattr(M, "spawn", lambda *a, **k: pytest.fail("мост не нужен без запроса"))
    assert M.keepalive(config.data_dir()) == []


# ---------- вход сбросился ----------
@pytest.mark.parametrize("why", ["not authorized", "AuthKeyDuplicatedError"])
def test_lost_login_is_visible_and_clears_itself(monkeypatch, why):
    M.consent("telegram", 1, True)
    if why == "not authorized":
        Client.authorized = False
    else:
        err = type(why, (Exception,), {})("the key was used twice")
        monkeypatch.setattr(Client, "is_user_authorized", lambda self: (_ for _ in ()).throw(err))
    with pytest.raises(_core.ToolError):
        asyncio.run(tg().chats())
    assert M.lamp("telegram")["state"] == "login"
    assert [x["state"] for x in feed.lights() if x["svc"] == "telegram"] == ["login"]
    assert asyncio.run(tg().status()) == {"authorized": False, "shared": True, "linked": False}
    if why == "not authorized":                                        # вход восстановили — «огонёк» гаснет сам
        Client.authorized = True
        asyncio.run(tg().chats())
        assert M.lamp("telegram")["state"] == "online"


# ---------- «Входящие»: только то, что написали вам ----------
def test_inbox_has_people_and_groups_but_no_noise():
    later = datetime.now() + timedelta(days=30)
    Client.dialogs = [
        dlg(1, "Анна"), dlg(-2, "Стройка", "group", m=msg(5, "Завезли плитку", who="Пётр")),
        dlg(2, "Без звука, но личное", mute=later), dlg(3, "Бот доставки", bot=True), dlg(-100, "Новости", "channel"),
        dlg(-3, "Шумная группа", "group", mute=later), dlg(4, "Архив", archived=True), dlg(5, "Прочитано", unread=0),
        dlg(6, "Ответил сам", m=msg(out=True)), dlg(7, "Давно", m=msg(ts=NOW - 9999)), dlg(SERVICE, "Telegram"),
        dlg(8, "Картинка", m=NS(**{**vars(msg(9, "", who="Ольга")), "file": NS(size=1)}))]
    got = asyncio.run(tg().inbox(since=NOW - 100, limit=20))["items"]
    assert [x["name"] for x in got] == ["Анна", "Стройка", "Без звука, но личное", "Картинка"]
    assert got[1]["from"] == "Стройка · Пётр" and got[1]["id"] == 5 and got[3]["text"] == "[файл]"
    assert Client.opened == 1 and len(asyncio.run(tg().inbox(since=NOW - 100, limit=2))["items"]) == 2


# ---------- отправка ----------
def test_send_returns_the_id():
    assert asyncio.run(tg().send({"chat": "1", "text": "Да, буду"})) == {"ok": True, "sent": True, "message_id": 77}
    assert Client.sent == [(1, "Да, буду")]


@pytest.mark.parametrize("fail,no_id,unknown", [(ConnectionError("cut"), False, True), (None, True, True),
                                                (RuntimeError("chat not found"), False, False)])
def test_send_says_unknown_only_when_it_is(fail, no_id, unknown):
    Client.fail, Client.no_id = fail, no_id
    with pytest.raises(_core.ToolError) as e:
        asyncio.run(tg().send({"chat": "1", "text": "Да, буду"}))
    assert ("НЕИЗВЕСТНО" in str(e.value)) is unknown


# ---------- вход и инструменты агентов остаются ----------
def test_switch_off_leaves_the_agents_login(agents, monkeypatch):
    d = M.svc_dir("telegram")
    for name in ("api.json", "tg.session"):                            # след прежней попытки войти отдельно
        M.write_private(d / name, "{}")
    M.consent("telegram", 1, True)
    before = files(agents)
    monkeypatch.setattr(panel, "drop_mcp", lambda svc: pytest.fail("инструменты агентов не трогаем"))
    assert panel.post("/api/messengers/off", {"svc": "telegram"}, 1)["ok"]
    assert files(agents) == before and M.account("telegram") is None and not M.consented("telegram")
    assert (d / "api.json").is_file() and (d / "tg.session").is_file()
    assert M.card("telegram")["state"] == "consent"                    # вернуть — одной кнопкой
    M.consent("telegram", 1, True)
    assert M.account("telegram")["shared"]


def test_agents_get_no_second_set_of_tools():
    M.consent("telegram", 1, True)
    calls = []
    assert panel.ensure_mcp("telegram", claude=lambda *a: calls.append(a)) is False and not calls
    assert not (M.svc_dir("telegram") / "mcp.json").exists()


def test_number_and_code_are_refused():
    M.consent("telegram", 1, True)
    for path in ("login", "code", "password"):
        with pytest.raises(ValueError, match="через вход агентов"):
            panel.post(f"/api/messengers/tg/{path}", {"phone": "+79990000000", "code": "1", "password": "x"}, 1)
        with pytest.raises(ValueError, match="через вход агентов"):
            asyncio.run(getattr(tg(), path)())
    assert Client.opened == 0
