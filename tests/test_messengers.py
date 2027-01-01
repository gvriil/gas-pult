"""Мессенджеры «как пользователь» (messengers/): выбор человека обязателен, отправка — только черновиком после «Да»,
секреты — 0600 и не в ответах API, мост спит по простою. Без сети: подделки вместо Telethon, signal-cli и Node."""

import asyncio
import contextlib
import json
import os
import stat
import sys
import textwrap
from datetime import datetime
from pathlib import Path

import pytest

from gas_pult import brief
from gas_pult import messengers as M
from gas_pult.connectors import _core
from gas_pult.messengers import host as H
from gas_pult.messengers import mcp_server, panel


@pytest.fixture(autouse=True)
def dirs(monkeypatch, tmp_path):
    monkeypatch.delenv("GAS_MSG_DIR", raising=False)          # корень — папка данных пульта из conftest (короткий путь)
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))
    for k in ("GAS_MSG_TELETHON_PY", "GAS_MSG_SIGNAL_CLI", "GAS_MSG_NODE"):
        monkeypatch.delenv(k, raising=False)


def mode(p) -> int:
    return stat.S_IMODE(os.stat(p).st_mode)


# ---------- выбор человека: без него мост не стартует ----------
def test_bridge_does_not_start_without_choice():
    for svc in M.SERVICES:
        with pytest.raises(M.ConsentRequired):
            M.spawn(svc)
        assert H.main([svc]) == 3                    # второй замок — в самом процессе моста
    with pytest.raises(M.ConsentRequired):
        panel.post("/api/messengers/tg/login", {"phone": "+79990000000"}, 1)
    with pytest.raises(M.ConsentRequired):                        # и привязка без выбора человека не идёт
        panel.post("/api/messengers/link", {"svc": "signal"}, 1)


def test_whatsapp_and_signal_open_for_test_accounts_0014():
    """Решение 0014 (фаза теста): WhatsApp и Signal подключаются как связанные устройства; MAX — бот по токену."""
    for svc in ("whatsapp", "signal"):
        assert next(c for c in M.CATALOG if c["id"] == svc)["kind"] == "risk" and svc not in M.OFF
        assert panel.post("/api/messengers/consent", {"svc": svc, "accepted": True}, 1)["consented"] is True
        assert "заблокировать" not in M.CONSENT_TEXT[svc] and "Неофициальный" not in M.CONSENT_TEXT[svc]
    assert next(c for c in M.CATALOG if c["id"] == "max")["kind"] == "token"


def test_choice_is_recorded_with_time_and_who_and_cancel_removes_it():
    r = M.consent("whatsapp", 42, True)
    assert r["consented"] and r["at"]
    f = M.svc_dir("whatsapp") / "consent.json"
    rec = json.loads(f.read_text())
    assert rec["by"] == "42" and rec["at"] and "связанное устройство" in rec["text"]
    assert mode(f) == 0o600 and mode(f.parent) == 0o700
    assert M.consented("whatsapp")
    M.consent("whatsapp", 42, False)                 # «Отмена»
    assert not f.exists() and not M.consented("whatsapp")


def test_telegram_choice_text_names_clause_1_5():
    assert "п. 1.5" in M.CONSENT_TEXT["telegram"] and "согласие собеседников" in M.CONSENT_TEXT["telegram"]


def test_max_is_only_a_line():
    """MAX: личного аккаунта у платформы нет — только бот организации, вход ключом (tokenbot.py, #1007)."""
    mx = next(c for c in M.CATALOG if c["id"] == "max")
    assert mx["kind"] == "token" and "Бот" in mx["about"] and "личного аккаунта у MAX нет" in mx["how"]


# ---------- секреты: 0600, не в ответах ----------
HASH = "0123456789abcdef0123456789abcdef"


def test_secrets_are_private_and_never_in_api():
    M.consent("telegram", 1, True)
    M.save_tg_api("1234567", HASH)
    f = M.svc_dir("telegram") / "api.json"
    assert mode(f) == 0o600
    M.write_private(M.svc_dir("telegram") / "account.json",
                    json.dumps({"connected": True, "who": M.mask("+79991234567")}))
    M.consent("signal", 1, True)
    M.write_private(M.svc_dir("signal") / "account.json",
                    json.dumps({"connected": True, "who": M.mask("+4915112345678"), "number": "+4915112345678"}))
    calls = []
    out = json.dumps(_get(calls), ensure_ascii=False)
    assert calls and calls[0][:2] == ("add-json", "msg-telegram")      # подключили — модель получила инструменты
    for secret in (HASH, "1234567", "+79991234567", "79991234567", "+4915112345678"):
        assert secret not in out
    assert "*** 4567" in out


def _get(calls):
    def fake_claude(*a):
        calls.append(a)
        return type("R", (), {"returncode": 0})()
    import gas_pult.mcp
    old, gas_pult.mcp._claude = gas_pult.mcp._claude, fake_claude
    try:
        return panel.get()
    finally:
        gas_pult.mcp._claude = old


def test_bad_telegram_keys_rejected():
    with pytest.raises(ValueError):
        M.save_tg_api("abc", HASH)
    with pytest.raises(ValueError):
        M.save_tg_api("123456", "not-a-hash")


def test_signal_link_gives_qr_and_open_link(monkeypatch):
    """Signal: QR для другого устройства и ссылка «Открыть в Signal» — на этом же телефоне, без сканирования экрана."""
    panel.post("/api/messengers/consent", {"svc": "signal", "accepted": True}, 1)
    monkeypatch.setattr(M, "call", lambda svc, op, **k: {"uri": "sgnl://linkdevice?uuid=x"})
    r = panel.post("/api/messengers/link", {"svc": "signal"}, 1)
    assert r["qr"].startswith("data:image/png") and r["open"].startswith("sgnl://")


def test_whatsapp_pair_code_on_same_phone(monkeypatch):
    panel.post("/api/messengers/consent", {"svc": "whatsapp", "accepted": True}, 1)
    seen = {}
    monkeypatch.setattr(M, "call", lambda svc, op, **k: seen.update(op=op, **k) or {"code": "ABCD-1234"})
    r = panel.post("/api/messengers/pair", {"svc": "whatsapp", "phone": "+7 999 123-45-67"}, 1)
    assert r["code"] == "ABCD-1234"
    assert seen["op"] == "pair"
    panel.post("/api/messengers/consent", {"svc": "signal", "accepted": True}, 1)
    with pytest.raises(ValueError, match="только у WhatsApp"):
        panel.post("/api/messengers/pair", {"svc": "signal"}, 1)


def test_telegram_needs_no_keys_from_person_when_server_has_app_keys(monkeypatch):
    monkeypatch.delenv("GAS_MSG_TG_API_ID", raising=False)
    monkeypatch.setattr(M, "app_api", lambda: None)
    assert M.state("telegram")["api"] is False
    monkeypatch.setenv("GAS_MSG_TG_API_ID", "1234567")
    monkeypatch.setenv("GAS_MSG_TG_API_HASH", "0123456789abcdef0123456789abcdef")
    monkeypatch.undo()
    monkeypatch.setenv("GAS_MSG_TG_API_ID", "1234567")
    monkeypatch.setenv("GAS_MSG_TG_API_HASH", "0123456789abcdef0123456789abcdef")
    assert M.app_api() == {"api_id": 1234567, "api_hash": "0123456789abcdef0123456789abcdef"}
    assert M.state("telegram")["api"] is True


def test_whatsapp_qr_fits():
    """Строка QR WhatsApp — ~280 знаков (замер 22.11): QR панели теперь до версии 15 (412 байт)."""
    from gas_pult import qr
    assert len(qr.encode("2@" + "x" * 275)) == 12 * 4 + 17          # версия 12


def test_need_install_shows_command(monkeypatch, tmp_path):
    monkeypatch.setattr(M.shutil, "which", lambda name: None)
    monkeypatch.setattr(M.importlib.util, "find_spec", lambda name: None)
    assert "pip install telethon==" in M.need_install("telegram")["cmd"]
    assert "signal-cli" in M.need_install("signal")["cmd"]
    assert M.need_install("whatsapp")["what"].startswith("Node")
    monkeypatch.setenv("GAS_MSG_NODE", "/usr/bin/true")
    assert "npm ci" in (need := M.need_install("whatsapp"))["cmd"] and need["what"].startswith("Baileys")
    M.consent("signal", 1, True)
    from gas_pult.messengers import install

    def no_net():
        raise M.NotInstalled("Signal: не скачать signal-cli (нет сети)")
    monkeypatch.setattr(install, "install_signal", no_net)
    with pytest.raises(M.NotInstalled, match="нет сети"):                 # сам пробует поставить, причина — человеку
        M.spawn("signal")


# ---------- мост: сокет 0600, сон по простою, отправка только черновиком ----------
class Fake:
    OPS = ("status", "inbox")

    def __init__(self):
        self.sent, self.stopped = [], False

    async def start(self):
        pass

    async def stop(self):
        self.stopped = True

    async def status(self):
        return {"ok": True}

    async def inbox(self, since=0):
        return {"items": [{"chat": "1", "text": "привет", "ts": 1}]}

    async def send(self, params):
        self.sent.append(params)
        return {"ok": True, "sent": True}


async def ask(sock, req):
    r, w = await asyncio.open_unix_connection(str(sock))
    w.write((json.dumps(req) + "\n").encode())
    await w.drain()
    out = json.loads(await r.readline())
    w.close()
    return out


def test_host_sleeps_when_idle_and_socket_is_private():
    M.consent("telegram", 1, True)
    d, fake = M.svc_dir("telegram"), Fake()
    host = H.Host("telegram", d, fake, idle=0.4, tick=0.05)

    async def go():
        task = asyncio.ensure_future(host.run())
        for _ in range(50):
            if (d / "host.sock").exists():
                break
            await asyncio.sleep(0.02)
        assert mode(d / "host.sock") == 0o600
        assert (await ask(d / "host.sock", {"op": "ping"}))["ok"]
        assert (await ask(d / "host.sock", {"op": "inbox"}))["items"][0]["text"] == "привет"
        for _ in range(4):                            # «жив?» из панели — не работа: сну не мешает
            await asyncio.sleep(0.15)
            if not task.done():
                with contextlib.suppress(OSError):  # мост мог уснуть между проверкой и запросом
                    await ask(d / "host.sock", {"op": "ping"})
        await asyncio.wait_for(task, 3)               # никто не спрашивает — мост выключился сам
    asyncio.run(go())
    assert not (d / "host.sock").exists() and fake.stopped


def test_send_only_through_confirmed_draft(tmp_path, monkeypatch):
    import panel_stub  # «Да» человека — в памяти службы панели (approvals.py, #421)
    for k, v in panel_stub.env(tmp_path).items():
        if k != "GAS_CONFIRM_DIR":
            monkeypatch.setenv(k, v)
    M.consent("whatsapp", 1, True)
    d, fake = M.svc_dir("whatsapp"), Fake()
    host = H.Host("whatsapp", d, fake, idle=30, tick=0.05)

    async def go():
        assert "нет такой операции" in (await host_call(host, {"op": "send", "chat": "1", "text": "x"}))["error"]
        pid = _core.propose("whatsapp", "send", {"chat": "1", "text": "Привет"}, "Отправить")["id"]
        assert "нет подтверждения" in (await host_call(host, {"op": "apply", "id": pid}))["error"]
        panel_stub.grant("whatsapp", pid)             # «Да» в панели (команды confirm больше нет)
        assert (await host_call(host, {"op": "apply", "id": pid}))["sent"]
        assert "не найден" in (await host_call(host, {"op": "apply", "id": pid}))["error"]   # один раз
    asyncio.run(go())
    assert fake.sent == [{"chat": "1", "text": "Привет"}]


async def host_call(host, req):
    class W:
        def __init__(self):
            self.buf = b""

        def write(self, b):
            self.buf += b

        async def drain(self):
            pass

        def close(self):
            pass
    r = asyncio.StreamReader()
    r.feed_data((json.dumps(req) + "\n").encode())
    r.feed_eof()
    w = W()
    await host.client(r, w)
    return json.loads(w.buf)


# ---------- модель: читает только открытые чаты Telegram, отправить — только черновик ----------
def tool(svc, name):
    return next(t for t in mcp_server.server(svc)["tools"] if t["name"] == f"{svc}_{name}")


def test_mcp_has_no_direct_send_and_draft_goes_to_yes(monkeypatch):
    names = {t["name"] for t in mcp_server.server("whatsapp")["tools"]}
    assert names == {"whatsapp_chats", "whatsapp_read", "whatsapp_draft", "whatsapp_apply"}
    r = tool("whatsapp", "draft")["fn"]({"chat": "49151@s.whatsapp.net", "text": "Буду в 7", "name": "Анна"})
    assert "ждёт подтверждения" in r["status"]
    f = _core._dir("whatsapp") / f"{r['id']}.json"
    assert mode(f) == 0o600 and "Анна" in json.loads(f.read_text())["summary"]


def test_telegram_model_sees_only_allowed_chats(monkeypatch):
    M.consent("telegram", 1, True)
    chats = [{"id": "1", "name": "Анна"}, {"id": "2", "name": "B"}]
    monkeypatch.setattr(M, "call", lambda svc, op, **k: {"chats": chats, "messages": [{"text": "x"}]})
    assert "не открыт" in tool("telegram", "chats")["fn"]({})
    with pytest.raises(_core.ToolError):
        tool("telegram", "read")["fn"]({"chat": "2"})
    with pytest.raises(_core.ToolError):
        tool("telegram", "draft")["fn"]({"chat": "2", "text": "hi"})
    M.set_allowed("telegram", ["1"])
    assert [c["id"] for c in tool("telegram", "chats")["fn"]({})] == ["1"]
    assert tool("telegram", "read")["fn"]({"chat": "1"}) == [{"text": "x"}]
    assert mode(M.svc_dir("telegram") / "allowed.json") == 0o600


# ---------- подделки внешних программ: signal-cli и Node ----------
def fake_exe(tmp_path, name, body):
    p = tmp_path / name
    p.write_text(f"#!{sys.executable}\n" + textwrap.dedent(body))
    p.chmod(0o755)
    return str(p)


def test_signal_link_and_receive_with_fake_cli(tmp_path):
    from gas_pult.messengers.signal_cli import Signal
    cli = fake_exe(tmp_path, "signal-cli", """
        import json, sys
        a = sys.argv
        if "link" in a:
            print("sgnl://linkdevice?uuid=abc&pub_key=def", flush=True)
            print("Associated with: +4915112345678", flush=True)
        elif "receive" in a:
            print(json.dumps({"envelope": {"sourceNumber": "+4917", "sourceName": "Анна", "timestamp": 1700000000000,
                                           "dataMessage": {"message": "Привет"}}}))
        elif "send" in a:
            open(sys.argv[0] + ".sent", "w").write(json.dumps(a[a.index("send"):]))
    """)
    M.consent("signal", 1, True)
    d = M.svc_dir("signal")

    async def go():
        s = Signal(d, cli)
        assert (await s.link())["uri"].startswith("sgnl://linkdevice")
        await s.linking
        assert (await s.status())["linked"]
        got = (await s.inbox(0))["items"]
        assert got[0]["text"] == "Привет" and got[0]["chat"] == "+4917"
        await s.send({"chat": "+4917", "text": "Ок"})
    asyncio.run(go())
    acc = json.loads((d / "account.json").read_text())
    assert acc["who"] == "*** 5678" and mode(d / "account.json") == 0o600 and mode(d / "inbox.jsonl") == 0o600
    assert json.loads(Path(cli + ".sent").read_text()) == ["send", "-m", "Ок", "+4917"]


def test_whatsapp_qr_and_inbox_with_fake_node(tmp_path):
    from gas_pult.messengers.wa import WhatsApp
    node = fake_exe(tmp_path, "node", """
        import json, sys
        print(json.dumps({"ev": "qr", "qr": "2@ref,key1,key2,adv"}), flush=True)
        print(json.dumps({"ev": "msg", "chat": "49@s.whatsapp.net", "name": "Анна", "from": "Анна", "ts": 5,
                          "text": "Привет"}), flush=True)
        for line in sys.stdin:
            pass
    """)
    mods = tmp_path / "mods"
    mods.mkdir()
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")

    async def go():
        w = WhatsApp(d, node, mods)
        assert (await w.link())["uri"] == "2@ref,key1,key2,adv"
        await asyncio.sleep(0.2)
        assert M.inbox_read(d)[0]["text"] == "Привет"
        await w.stop()
    asyncio.run(go())
    assert mode(d / "auth") == 0o700 and (mods / "wa_bridge.mjs").is_file()


def test_whatsapp_qr_first_scanned_status_and_failed_auth_is_cleared(tmp_path):
    """#987 (20.12): QR — главный путь; после скана — {scanned}, потом {linked}; неудачный вход (creds без account)
    стирается перед новой попыткой, привязанный — нет."""
    from gas_pult.messengers.wa import WhatsApp
    node = fake_exe(tmp_path, "node", """
        import json, sys, time
        print(json.dumps({"ev": "qr", "qr": "2@ref"}), flush=True)
        time.sleep(0.6)
        print(json.dumps({"ev": "scanned"}), flush=True)
        time.sleep(0.6)
        print(json.dumps({"ev": "open", "who": "491234567890"}), flush=True)
        for line in sys.stdin:
            pass
    """)
    mods = tmp_path / "mods"
    mods.mkdir()
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")
    (d / "auth").mkdir()
    (d / "auth" / "creds.json").write_text("{}")                    # хвост неудачной привязки
    seen = []

    async def go():
        w = WhatsApp(d, node, mods)
        seen.append(await w.link())
        assert not (d / "auth" / "creds.json").exists()              # неудачный вход стёрт до запуска
        await asyncio.sleep(0.8)
        seen.append(await w.link())
        await asyncio.sleep(0.8)
        seen.append(await w.link())
        await w.stop()
    asyncio.run(go())
    assert seen[0] == {"uri": "2@ref"} and seen[1] == {"scanned": True} and seen[2] == {"linked": True}
    assert M.account("whatsapp")["connected"]


def test_whatsapp_history_names_and_no_duplicates(tmp_path):
    """#987: при привязке приходит недавняя история; чаты — с именами контактов и групп, не голыми jid; повторная
    привязка (та же история ещё раз) дублей не даёт; свои сообщения из истории в «Сегодня» не попадают."""
    from gas_pult.messengers.wa import WhatsApp
    node = fake_exe(tmp_path, "node", """
        import json, sys
        h = [{"id": "A1", "chat": "4911@s.whatsapp.net", "name": "", "from": "Анна", "ts": 100, "text": "привет"},
             {"id": "A2", "chat": "4911@s.whatsapp.net", "name": "", "from": "Вы", "me": True, "ts": 101, "text": "ок"},
             {"id": "G1", "chat": "120@g.us", "name": "", "from": "Борис", "ts": 200, "text": "в группе"},
             {"id": "N1", "chat": "4922@s.whatsapp.net", "name": "", "from": "", "ts": 150, "text": "без имени"}]
        names = [["4911@s.whatsapp.net", "Анна К."], ["120@g.us", "Семья"]]
        print(json.dumps({"ev": "names", "list": names}), flush=True)
        print(json.dumps({"ev": "history", "items": h}), flush=True)
        print(json.dumps({"ev": "history", "items": h}), flush=True)       # повторная привязка
        for line in sys.stdin:
            pass
    """)
    mods = tmp_path / "mods"
    mods.mkdir()
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")
    M.write_private(d / "account.json", json.dumps({"connected": True, "who": "***"}))
    (d / "auth").mkdir()
    (d / "auth" / "creds.json").write_text("{}")

    async def go():
        w = WhatsApp(d, node, mods)
        await w._spawn()
        await asyncio.sleep(1.0)
        r = await w.chats()
        await w.stop()
        return r
    r = asyncio.run(go())
    by = {c["id"]: c for c in r["chats"]}
    assert by["4911@s.whatsapp.net"]["name"] == "Анна К." and by["120@g.us"]["name"] == "Семья"
    assert by["120@g.us"]["kind"] == "group" and by["4922@s.whatsapp.net"]["name"].startswith("***")
    assert not any("@" in c["name"] for c in r["chats"])                       # голых jid нет
    assert next(c["id"] for c in r["chats"]) == "120@g.us"                      # по времени последнего
    assert len(M.inbox_read(d)) == 4                                           # дублей нет (id)


# ---------- «Сегодня»: входящие мессенджеров ----------
def test_brief_today_gets_messenger_rows():
    ts = datetime(2026, 11, 22, 14, 5).timestamp()

    def recent(since):
        return ([{"svc": "telegram", "chat": "1", "name": "Анна", "from": "Анна", "ts": ts, "text": "Буду к семи"}],
                [{"id": "msg:telegram", "label": "Telegram", "state": "ok"}])
    rows, st = brief.messenger_rows(0, recent)
    assert rows[0]["text"] == "14:05 · Анна: Буду к семи"
    assert rows[0]["source"] == {"kind": "msg", "label": "Telegram · Анна"} and st[0]["state"] == "ok"
    assert "messengers" in brief.SOURCES


def test_brief_available_lists_connected_messengers():
    M.consent("whatsapp", 1, True)
    M.write_private(M.svc_dir("whatsapp") / "account.json", json.dumps({"connected": True, "who": "*** 1"}))
    assert M.connected() == ["whatsapp"]
    assert brief.chosen({}, {"messengers": [{"id": "whatsapp"}]})["sources"].count("messengers") == 1


def test_disconnect_wipes_session_and_choice():
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")
    (d / "auth").mkdir()
    (d / "auth" / "creds.json").write_text("{}")
    M.write_private(d / "account.json", json.dumps({"connected": True}))
    M.inbox_append(d, [{"chat": "1", "text": "x", "ts": 1}])
    panel.drop_mcp("whatsapp", claude=lambda *a: None)
    M.write_private(d / "names.json", "{}")
    assert M.state("whatsapp")["messages"] == 1 and M.card("whatsapp")["messages"] == 1   # число — до стирания
    M.disconnect("whatsapp")
    assert not any(x.name in ("auth", "account.json", "consent.json") for x in d.iterdir())
    assert (d / "inbox.jsonl").is_file() and (d / "names.json").is_file()        # переписка не пропадает без «да»
    with pytest.raises(ValueError, match="подтвердите"):
        panel.post("/api/messengers/history-erase", {"svc": "whatsapp"}, 1)
    assert (d / "inbox.jsonl").is_file()
    assert panel.post("/api/messengers/history-erase", {"svc": "whatsapp", "confirm": True}, 1)["erased"] == 1
    assert not (d / "inbox.jsonl").exists() and not (d / "names.json").exists()


def test_person_only_paths():
    """T327: у каждого человека свои каналы — участнику и выше; наблюдателю, пространству и ссылке — закрыто."""
    from gas_pult import access
    mine = set(access.MESSENGERS) | set(access.MAILBOX) | set(access.INBOX)
    assert mine <= access.MEMBER_ONLY and not mine & access.OWNER_ONLY
    assert not mine & access.SPACE_OK and mine <= access.SPACE_CLOSED


def test_backend_for_each_service(monkeypatch):
    """Подмодуль signal_cli не должен затирать функцию пакета (22.11: мост Signal падал на старте)."""
    from gas_pult.messengers import signal_cli, wa  # noqa: F401 — как в процессе моста
    monkeypatch.setenv("GAS_MSG_SIGNAL_CLI", "/bin/true")
    monkeypatch.setenv("GAS_MSG_NODE", "/bin/true")
    assert callable(M.signal_bin)
    assert type(H.backend_for("signal", M.svc_dir("signal"))).__name__ == "Signal"
    assert type(H.backend_for("whatsapp", M.svc_dir("whatsapp"))).__name__ == "WhatsApp"


# ---------- один мост на папку входа; «440» — стоп, а не цикл (GAS: T591 шаг 0, 25.12) ----------
def test_second_bridge_on_the_same_folder_leaves_and_keeps_first_socket(tmp_path, monkeypatch):
    """25.12 два подключения одного входа выбивали друг друга (1 313 обрывов «440»), второй мост ещё и стирал сокет
    первого. Теперь замок на папку: второй процесс уходит сразу, сокет и первый мост целы."""
    root = tmp_path / "msg"
    monkeypatch.setenv("GAS_MSG_DIR", str(root))
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")
    first = M.acquire_lock(d)
    assert first is not None and mode(d / "host.lock") == 0o600
    assert (d / "host.lock").read_text() == str(os.getpid())
    assert M.acquire_lock(d) is None                                  # второй: папка занята
    sock = d / "host.sock"
    sock.write_text("первый")
    assert H.main(["whatsapp"]) == 0 and sock.read_text() == "первый"       # ушёл, ничего не стёр
    first.close()
    again = M.acquire_lock(d)                                         # первый вышел — замок свободен
    assert again is not None
    again.close()


def test_lock_is_per_folder_so_people_do_not_block_each_other(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_MSG_DIR", str(tmp_path / "msg"))
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    la, lb = M.acquire_lock(a), M.acquire_lock(b)
    assert la is not None and lb is not None                          # у каждого человека — свой мост
    la.close()
    lb.close()


def test_conflict_440_stops_reconnecting_and_reconnect_clears_it(tmp_path):
    """Мост сообщает «440» и выходит: пульт записывает «conflict», автоповтор молчит, чтение отдаёт сохранённое,
    отправка — отказ с понятной причиной; «Переподключить» снимает ограничение."""
    from gas_pult.messengers.wa import WhatsApp
    node = fake_exe(tmp_path, "node", """
        import json, sys
        print(json.dumps({"ev": "close", "reason": "440"}), flush=True)
    """)
    ok = fake_exe(tmp_path, "node2", """
        import json, sys
        print(json.dumps({"ev": "open", "who": "491234567890"}), flush=True)
        for line in sys.stdin:
            pass
    """)
    mods = tmp_path / "mods"
    mods.mkdir()
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")
    M.write_private(d / "account.json", json.dumps({"connected": True, "who": "***"}))
    (d / "auth").mkdir()
    (d / "auth" / "creds.json").write_text("{}")
    M.inbox_append(d, [{"id": "A1", "chat": "4911@s.whatsapp.net", "name": "Анна", "from": "Анна", "ts": 100,
                        "text": "сохранено"}])

    async def go():
        w = WhatsApp(d, node, mods)
        await w.start()
        await asyncio.sleep(0.5)
        assert M.link_state(d)["state"] == "conflict" and w.open is False
        w2 = WhatsApp(d, node, mods)                                   # мост перезапущен, ограничение ещё действует
        await w2.start()
        assert w2.proc is None                                         # автоповтора нет: Node даже не запущен
        got = await w2.messages(chat="4911@s.whatsapp.net")
        assert got["messages"][0]["text"] == "сохранено"               # чтение — из сохранённого
        with pytest.raises(RuntimeError, match="открыт ещё где-то"):
            await w2.send({"chat": "4911@s.whatsapp.net", "text": "x"})
        w3 = WhatsApp(d, ok, mods)                                     # человек закрыл лишний вход → «Переподключить»
        assert (await w3.reconnect()) == {"open": True} and M.link_state(d) == {}
        await w3.stop()
    asyncio.run(go())


WA_FAKE = Path(__file__).parent / "fixtures" / "wa"


def fake_mods(tmp_path) -> Path:
    """Папка с поддельными Baileys и pino и настоящим ``wa_bridge.mjs`` (как ``baileys_dir`` на сервере)."""
    import shutil
    mods = tmp_path / "mods"
    for name in ("@whiskeysockets/baileys", "pino"):
        pkg = mods / "node_modules" / name
        pkg.mkdir(parents=True, exist_ok=True)
        (pkg / "package.json").write_text(json.dumps({"name": name, "type": "module", "main": "index.js"}))
    shutil.copyfile(WA_FAKE / "baileys.mjs", mods / "node_modules/@whiskeysockets/baileys/index.js")
    (mods / "node_modules/pino/index.js").write_text("export default function pino() { return {}; }")
    shutil.copyfile(Path(M.__file__).with_name("wa_bridge.mjs"), mods / "wa_bridge.mjs")
    return mods


def run_bridge(tmp_path, script: list, seconds: float, events: list | None = None, ops: list | None = None):
    """Настоящий ``wa_bridge.mjs`` под Node с подделкой Baileys (``tests/fixtures/wa/baileys.mjs``): ``script`` —
    события ``connection.update`` по подключениям, ``events`` — ``messages.upsert`` после открытия, ``ops`` — stdin."""
    import shutil
    import subprocess
    mods = fake_mods(tmp_path)
    auth = tmp_path / "auth"
    auth.mkdir(exist_ok=True)
    env = {**os.environ, "FAKE_SCRIPT": json.dumps(script), "FAKE_EVENTS": json.dumps(events or [])}
    p = subprocess.Popen([shutil.which("node"), str(mods / "wa_bridge.mjs"), str(auth)], cwd=mods, env=env, text=True,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for op in ops or []:
        p.stdin.write(json.dumps(op) + "\n")
        p.stdin.flush()
    try:
        p.wait(timeout=seconds)
        died = True
    except subprocess.TimeoutExpired:
        died = False
        p.kill()
    # не communicate(): на 3.11/3.12 его flush() даёт «I/O operation on closed file» (CI, #1147)
    try:
        p.stdin.close()
    except (OSError, ValueError):
        pass
    out, err = p.stdout.read(), p.stderr.read()
    p.wait()
    return (died, [json.loads(x) for x in out.splitlines() if x.startswith("{")],
            [json.loads(x) for x in err.splitlines() if x.startswith("{")])


CLOSE_440 = [{"connection": "close", "lastDisconnect": {"error": {"output": {"statusCode": 440}}}}]
CLOSE_503 = [{"connection": "close", "lastDisconnect": {"error": {"output": {"statusCode": 503}}}}]


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="нужен node")
def test_real_bridge_stops_on_440_without_reconnecting(tmp_path):
    died, out, err = run_bridge(tmp_path, CLOSE_440, 5)
    assert died is True                                               # процесс вышел сам, а не крутил переподключения
    assert {"ev": "close", "reason": "440"} in out
    assert sum(1 for x in err if x.get("ev") == "fake-connect") == 1  # подключились один раз
    assert any(x.get("ev") == "conflict" for x in err)


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="нужен node")
def test_real_bridge_backs_off_between_reconnects_instead_of_every_3_seconds(tmp_path):
    died, _out, err = run_bridge(tmp_path, CLOSE_503, 1.5)
    assert died is False                                              # живёт и ждёт паузу, не ушёл
    retries = [x for x in err if x.get("ev") == "retry"]
    assert retries and retries[0]["in_s"] == 3                        # первая пауза 3 с, дальше растёт до 300 с


# ---------- WhatsApp: все виды сообщений, свои с телефона, без дублей (T591 шаг 0) ----------
OPEN = [{"connection": "open"}]


def wa_msg(mid, message, *, me=False, chat="4911@s.whatsapp.net", ts=1000, name="Анна", who=""):
    key = {"id": mid, "remoteJid": chat, "fromMe": me, **({"participant": who} if who else {})}
    return {"key": key, "pushName": name, "messageTimestamp": ts, "message": message}


def media(extra: dict) -> dict:
    return {"mediaKey": "AAEC", "url": "https://mmg.example/x", "directPath": "/v/x", "fileLength": 2048, **extra}


UPSERTS = [
    {"type": "notify", "messages": [
        wa_msg("T1", {"conversation": "Привет"}, ts=1001),
        wa_msg("V1", {"audioMessage": media({"ptt": True, "seconds": 12, "mimetype": "audio/ogg"})}, ts=1002),
        wa_msg("P1", {"imageMessage": media({"caption": "Смотри", "mimetype": "image/jpeg"})}, ts=1003),
        wa_msg("D1", {"documentMessage": media({"fileName": "смета.pdf", "mimetype": "application/pdf"})}, ts=1004),
        wa_msg("C1", {"ptvMessage": media({"seconds": 7, "mimetype": "video/mp4"})}, ts=1005),
        wa_msg("E1", {"ephemeralMessage": {"message": {"extendedTextMessage": {"text": "исчезающее"}}}}, ts=1006),
        wa_msg("G1", {"conversation": "в группе"}, chat="120@g.us", who="4933@s.whatsapp.net", name="Борис", ts=1007),
        wa_msg("R1", {"reactionMessage": {"text": "👍"}}, ts=1008),
        wa_msg("X1", {"protocolMessage": {"type": 0}}, ts=1009),
        wa_msg("S1", {"conversation": "статус"}, chat="status@broadcast", ts=1010)]},
    {"type": "append", "messages": [                                   # со своего телефона и пришедшее, пока мост спал
        wa_msg("M1", {"conversation": "я с телефона"}, me=True, ts=1011),
        wa_msg("T1", {"conversation": "Привет"}, ts=1001)]},          # тот же id ещё раз — дубля быть не должно
]


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="нужен node")
def test_real_bridge_keeps_own_voice_photo_file_circle_and_late_messages_without_duplicates(tmp_path, monkeypatch):
    from gas_pult.messengers.wa import WhatsApp
    monkeypatch.setenv("FAKE_SCRIPT", json.dumps(OPEN))
    monkeypatch.setenv("FAKE_EVENTS", json.dumps(UPSERTS))
    mods = fake_mods(tmp_path)
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")
    M.write_private(d / "account.json", json.dumps({"connected": True, "who": "***"}))
    (d / "auth").mkdir()
    (d / "auth" / "creds.json").write_text("{}")

    async def go():
        w = WhatsApp(d, __import__("shutil").which("node"), mods)
        await w._spawn()
        await asyncio.sleep(1.2)
        got = await w.messages(chat="4911@s.whatsapp.net", limit=50)
        grp = await w.messages(chat="120@g.us")
        await w.stop()
        return got["messages"], grp["messages"]
    rows, grp = asyncio.run(go())
    by = {x["id"]: x for x in rows}
    assert set(by) == {"T1", "V1", "P1", "D1", "C1", "E1", "M1"}              # реакция, служебное и статус отброшены
    assert by["T1"]["text"] == "Привет" and by["T1"]["kind"] == "text"
    assert by["M1"]["me"] is True and by["M1"]["from"] == "Вы"                                         # своё с телефона
    assert by["M1"]["text"] == "я с телефона"
    assert by["V1"]["kind"] == "voice" and by["V1"]["text"] == "[голосовое, 0:12]"
    assert by["V1"]["file"]["seconds"] == 12
    assert by["P1"]["kind"] == "image" and by["P1"]["text"] == "Смотри"                                # подпись цела
    assert by["D1"]["kind"] == "file" and by["D1"]["text"] == "[файл: смета.pdf]" and by["D1"]["file"]["size"] == 2048
    assert by["C1"]["kind"] == "video_note" and by["C1"]["text"] == "[кружок, 0:07]"
    assert by["E1"]["text"] == "исчезающее"                                                             # обёртка снята
    assert grp[0]["sender"] == "4933" and grp[0]["text"] == "в группе"
    assert all("media" not in x for x in [*rows, *grp]) and by["V1"]["has_media"] is True       # ключей наружу нет
    assert "T1" in [x["id"] for x in M.inbox_read(d)] and [x["id"] for x in M.inbox_read(d)].count("T1") == 1
    raw = {x["id"]: x for x in M.inbox_read(d)}
    assert "mediaKey" in raw["V1"]["media"] and mode(d / "inbox.jsonl") == 0o600               # только в файле 0600


def test_placeholder_and_public_row_rules():
    assert M.placeholder("text") == "" and M.placeholder("") == "" and M.placeholder("nope") == ""
    assert M.placeholder("voice", {"seconds": 75}) == "[голосовое, 1:15]"
    assert M.placeholder("image") == "[фото]" and M.placeholder("sticker") == "[стикер]"
    assert M.placeholder("file", {"name": "а" * 100}).startswith("[файл: " + "а" * 60) and M.clock(3725) == "1:02:05"
    row = M.public_row({"id": "1", "media": "секретный-ключ", "text": "x"})
    assert row == {"id": "1", "text": "x", "has_media": True}


def test_history_items_with_media_get_the_same_rows(tmp_path):
    from gas_pult.messengers.wa import WhatsApp
    r = WhatsApp._row({"id": "H1", "chat": "49@s.whatsapp.net", "ts": 5, "from": "Анна", "kind": "voice",
                       "file": {"seconds": 3}, "text": "", "me": False})
    assert r["text"] == "[голосовое, 0:03]" and "me" not in r
    assert WhatsApp._row({"id": "H2", "chat": "c", "ts": 1, "me": True, "from": "Вы", "text": "ok"})["me"] is True


# ---------- подключённый мост не засыпает; упавший поднимает бот (T591 шаг 0) ----------
def test_connected_bridge_does_not_sleep_but_unconnected_does(monkeypatch):
    """Подключённый канал (account.json) мост держит всегда: сообщения во сне терялись. Без входа — сон по простою,
    как раньше; ``GAS_MSG_IDLE`` возвращает сон (проверки)."""
    M.consent("telegram", 1, True)
    d = M.svc_dir("telegram")
    fake = Fake()
    host = H.Host("telegram", d, fake, idle=0.3, tick=0.05)

    async def awake_for(seconds):
        task = asyncio.ensure_future(host.run())
        await asyncio.sleep(seconds)
        alive = not task.done()
        if alive:
            host.done.set()
        await asyncio.wait_for(task, 3)
        return alive
    monkeypatch.delenv("GAS_MSG_IDLE", raising=False)
    assert asyncio.run(awake_for(1.0)) is False                         # не подключён — уснул (1.0 с > idle 0.3 с)
    M.write_private(d / "account.json", json.dumps({"connected": True, "who": "***"}))
    host = H.Host("telegram", d, Fake(), idle=0.3, tick=0.05)
    assert asyncio.run(awake_for(1.0)) is True                          # подключён — бодрствует
    monkeypatch.setenv("GAS_MSG_IDLE", "1")
    host = H.Host("telegram", d, Fake(), idle=0.3, tick=0.05)
    assert asyncio.run(awake_for(1.0)) is False                         # явный GAS_MSG_IDLE — сон вернулся


def test_keepalive_starts_only_connected_bridges_that_are_down_and_skips_conflict(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("GAS_MSG_DIR", str(data / "messengers"))
    started = []
    monkeypatch.setattr(M, "spawn", lambda svc, wait=15.0: started.append(
        (M._PERSON.get() and M._PERSON.get().name, svc)))
    monkeypatch.setattr(M, "running", lambda svc: svc == "maxweb")        # maxweb уже работает

    def connect(svc, uid=None):
        with M.person(data, uid):
            M.consent(svc, 1, True)
            M.write_private(M.svc_dir(svc) / "account.json", json.dumps({"connected": True, "who": "***"}))
    connect("whatsapp")                                                 # владелец: упал
    connect("maxweb")                                                   # владелец: работает
    connect("whatsapp", 77)                                             # человек 77: упал
    with M.person(data, 5):
        M.consent("signal", 1, True)                                    # согласие есть, входа нет — не трогаем
    with M.person(data, 88):
        M.consent("whatsapp", 1, True)
        M.write_private(M.svc_dir("whatsapp") / "account.json", json.dumps({"connected": True, "who": "***"}))
        M.set_link_state(M.svc_dir("whatsapp"), "conflict", code="440")  # «440» — ждёт человека
    assert sorted(M.keepalive(data)) == ["77:whatsapp", "whatsapp"]
    assert started == [(None, "whatsapp"), ("77", "whatsapp")]
    assert M.bridge_owners(data) == [None, 5, 77, 88]


def test_keepalive_survives_a_failing_bridge(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("GAS_MSG_DIR", str(data / "messengers"))
    M.consent("whatsapp", 1, True)
    M.write_private(M.svc_dir("whatsapp") / "account.json", json.dumps({"connected": True, "who": "***"}))
    M.consent("maxweb", 1, True)
    M.write_private(M.svc_dir("maxweb") / "account.json", json.dumps({"connected": True, "who": "***"}))
    monkeypatch.setattr(M, "running", lambda svc: False)
    got = []

    def spawn(svc, wait=15.0):
        if svc == "whatsapp":
            raise M.BridgeError("мост не запустился")
        got.append(svc)
    monkeypatch.setattr(M, "spawn", spawn)
    assert M.keepalive(data) == ["maxweb"] and got == ["maxweb"]        # сбой одного не мешает остальным


def test_host_does_not_log_traceback_when_the_asker_hangs_up(tmp_path, capsys):
    """В host.log MAX было 284 «Unhandled exception in client_connected_cb: ConnectionResetError»: панель закрывала
    сокет раньше ответа. Теперь это тихо."""
    M.consent("telegram", 1, True)
    d = M.svc_dir("telegram")
    host = H.Host("telegram", d, Fake(), idle=5, tick=0.05)

    async def go():
        task = asyncio.ensure_future(host.run())
        for _ in range(50):
            if (d / "host.sock").exists():
                break
            await asyncio.sleep(0.02)
        _r, w = await asyncio.open_unix_connection(str(d / "host.sock"))
        w.write(b'{"op": "inbox"}\n')
        await w.drain()
        w.transport.abort()                                           # ушёл, не дожидаясь ответа
        await asyncio.sleep(0.3)
        host.done.set()
        await asyncio.wait_for(task, 3)
    loop_errors = []
    loop = asyncio.new_event_loop()
    loop.set_exception_handler(lambda lp, ctx: loop_errors.append(ctx))
    loop.run_until_complete(go())
    loop.close()
    assert loop_errors == []


# ---------- вложения по запросу (T591 шаг 6) ----------
def test_media_path_is_safe_and_size_text():
    d = Path("/x")
    assert M.media_path(d, "../../etc/pass", {"name": "смета.PDF"}) == d / "media" / "etcpass.pdf"
    assert M.media_path(d, "A1", {}) == d / "media" / "A1" and M.media_path(d, "///", None).name == "x"
    assert "25 МБ" in M.too_big_text(40 * 1048576)


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="нужен node")
def test_download_saves_attachment_0600_once_and_respects_the_limit(tmp_path, monkeypatch):
    from gas_pult.messengers.wa import WhatsApp
    monkeypatch.setenv("FAKE_SCRIPT", json.dumps(OPEN))
    monkeypatch.setenv("FAKE_EVENTS", json.dumps(UPSERTS))
    mods = fake_mods(tmp_path)
    M.consent("whatsapp", 1, True)
    d = M.svc_dir("whatsapp")
    M.write_private(d / "account.json", json.dumps({"connected": True, "who": "***"}))
    (d / "auth").mkdir()
    (d / "auth" / "creds.json").write_text("{}")
    chat = "4911@s.whatsapp.net"

    async def go():
        w = WhatsApp(d, __import__("shutil").which("node"), mods)
        await w._spawn()
        await asyncio.sleep(1.2)
        got = await w.download(chat, "D1")
        again = await w.download(chat, "D1")
        for mid in ("T1", "нет"):                                  # текст и несуществующее — не вложение
            with pytest.raises(RuntimeError, match="нет вложения"):
                await w.download(chat, mid)
        monkeypatch.setattr(M, "MEDIA_MAX", 1000)                                     # 2048 байт больше лимита
        with pytest.raises(RuntimeError, match="лимита"):
            await w.download(chat, "P1")
        await w.stop()
        return got, again
    got, again = asyncio.run(go())
    p = Path(got["path"])
    assert p == d / "media" / "D1.pdf" and p.read_bytes() == "данные".encode() and mode(p) == 0o600
    assert mode(d / "media") == 0o700 and got["name"] == "смета.pdf" and got["size"] == len(p.read_bytes())
    assert again["cached"] is True and again["path"] == got["path"]
    assert not list((d / "media").glob("P1*")) and "media" not in M.public_row(M.inbox_read(d)[0])

# ---------- «огонёк» канала (T591, шаг 5) ----------
def _linked(svc="whatsapp"):
    M.consent(svc, 1, True)
    d = M.svc_dir(svc)
    M.write_private(d / "account.json", json.dumps({"connected": True, "who": "***"}))
    return d


def test_lamp_states_are_honest_and_carry_no_secrets(monkeypatch):
    assert M.lamp("whatsapp")["state"] == "off"                                   # выбора человека нет
    M.consent("whatsapp", 1, True)
    assert M.lamp("whatsapp")["state"] == "login"                                 # выбран, но не привязан
    d = _linked()
    monkeypatch.setattr(M, "running", lambda svc: False)
    assert M.lamp("whatsapp")["state"] == "reconnecting"                          # мост не поднят
    M.set_link_state(d, "conflict", code="440")
    got = M.lamp("whatsapp")
    assert got["state"] == "attention" and "Переподключить" in got["why"]         # «440» — нужно внимание
    M.set_link_state(d, "")
    monkeypatch.setattr(M, "running", lambda svc: True)
    for st, want in (({"open": True}, "online"), ({"ready": True}, "online"), ({"qr": "x"}, "login"),
                     ({"open": False, "linked": True, "error": "сеть"}, "reconnecting")):
        monkeypatch.setattr(M, "_talk", lambda *a, _s=st, **k: _s)
        assert M.lamp("whatsapp")["state"] == want
    monkeypatch.setattr(M, "_talk", lambda *a, **k: (_ for _ in ()).throw(OSError("нет сокета")))
    assert M.lamp("whatsapp")["state"] == "reconnecting"
    assert "***" not in json.dumps(M.lamp("whatsapp"), ensure_ascii=False)


def test_lamp_has_last_message_time_and_state_card_carry_it(monkeypatch):
    d = _linked()
    M.inbox_append(d, [{"id": "a", "chat": "c", "ts": 100, "text": "один"},
                       {"id": "b", "chat": "c", "ts": 250, "text": "два"}])
    monkeypatch.setattr(M, "running", lambda svc: True)
    monkeypatch.setattr(M, "_talk", lambda *a, **k: {"open": True})
    got = M.lamp("whatsapp")
    assert got["last_message"] == 250 and "один" not in json.dumps(got, ensure_ascii=False)
    assert M.state("whatsapp")["lamp"]["state"] == "online"


def test_reconnect_is_whatsapp_only_and_in_the_owner_route_list():
    from gas_pult.access import MESSENGERS
    assert "/api/messengers/reconnect" in MESSENGERS


def _send_with(tmp_path, monkeypatch, svc, reply):
    """Одна подтверждённая отправка через мост; → (ответ моста, запись .done)."""
    import panel_stub
    for k, v in panel_stub.env(tmp_path).items():
        monkeypatch.setenv(k, v)
    M.consent(svc, 1, True)
    fake = Fake()

    async def send(params):
        return reply
    fake.send = send
    host = H.Host(svc, M.svc_dir(svc), fake, idle=30, tick=0.05)
    pid = _core.propose(svc, "send", {"chat": "42", "text": "Привет"}, "Отправить")["id"]
    panel_stub.grant(svc, pid)
    res = asyncio.run(host_call(host, {"op": "apply", "id": pid}))
    return res, json.loads((_core._dir(svc) / f"{pid}.done").read_text())


def test_whatsapp_status_is_message_id_from_bridge(tmp_path, monkeypatch):
    """T696: «принято» — только с id сообщения от моста; id пишется в итог, чтобы статус брался из записи."""
    res, rec = _send_with(tmp_path, monkeypatch, "whatsapp", {"ok": True, "sent": True, "message_id": "3EB0ABC"})
    out = json.loads(rec["result"])
    assert res["status"] == "принято WhatsApp" and out["message_id"] == "3EB0ABC" and out["chat"] == "42" and out["at"]


def test_whatsapp_without_id_is_not_confirmed(tmp_path, monkeypatch):
    """Мост не вернул id — «принято» не пишем: «не подтверждено, проверьте чат, не повторять»."""
    _res, rec = _send_with(tmp_path, monkeypatch, "whatsapp", {"ok": True, "sent": True, "message_id": ""})
    out = json.loads(rec["result"])
    assert out["status"].startswith("не подтверждено") and "не повторять" in out["status"] and "message_id" not in out


def test_max_status_is_message_id(tmp_path, monkeypatch):
    res, rec = _send_with(tmp_path, monkeypatch, "maxweb", {"ok": True, "sent": True, "message_id": "777"})
    assert res["message_id"] == "777" and json.loads(rec["result"])["message_id"] == "777"
