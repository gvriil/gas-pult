"""Каналы пространства (владелец 28.12): человек подключает свои мессенджеры и почту, агент читает и готовит черновик,
отправляет только панель после «Да»; другие пространства и владелец не видят ничего."""
import hashlib
import json
import socket
import time
from types import SimpleNamespace

import pytest
from test_space_isolation import cookie_of, iso, request  # noqa: F401
from test_tenant_testers import TESTER, call, world  # noqa: F401

from gas_pult import access, mailsetup, member_reply, space_channels, tenants
from gas_pult import messengers as M

TOK = "tok-" + "d" * 40
BASE_CHANNELS = {"/api/messengers", "/api/mailbox", "/api/inbox", "/api/inbox/replies"}


@pytest.fixture
def ch(iso, monkeypatch):  # noqa: F811
    w, p = iso, iso["p"]
    p.cfg.space_channels = ["demo"]
    (tenants.paths("demo")["base"] / "bridge.sha256").write_text(hashlib.sha256(TOK.encode()).hexdigest())
    (tenants.paths("other")["base"] / "bridge.sha256").write_text(hashlib.sha256(b"tok-other").hexdigest())
    with M.person(p.cfg.data, "s:demo"):
        M.write_private(M.svc_dir("whatsapp") / "account.json", json.dumps({"connected": True, "who": "+79990001122"}))
        M.consent("whatsapp", 1, True)
        M.write_private(mailsetup.key_dir() / "mail-main.json", json.dumps(
            {"host": "imap.example.org", "user": "kostya@example.org", "app_password": "x"}))
    w["calls"], w["answer"] = [], {"ok": True, "sent": True}

    def fake(svc, op, timeout=30.0, start=True, **a):
        w["calls"].append((svc, op, a, M.space_slug()))
        if op == "chats":
            return {"chats": [{"id": "7@s.whatsapp.net", "name": "Анна", "kind": "user"},
                              {"id": "9@g.us", "name": "Стройка", "kind": "group"}]}
        if op == "messages":
            return {"messages": [{"from": "Анна", "text": "привет", "ts": 1}, *w.get("sent_by_me", [])]}
        if op == "apply":
            rec = json.loads((M.confirm_dir() / svc / f"{a['id']}.json").read_text())
            assert p.approvals.take("", svc, a["id"], rec["digest"])      # как мост: без «Да» отправки нет
            if isinstance(w["answer"], Exception):
                raise w["answer"]
            w["sent"] = [*w.get("sent", []), rec["params"]]
            return w["answer"]
        return {}
    monkeypatch.setattr(M, "call", fake)
    return w


def agent(w, method, tok=TOK, **params):
    code, r = request(w, "POST", "/api/bridge/rpc", {"msg": {"jsonrpc": "2.0", "id": 5, "method": method,
                                                             "params": params}}, {"X-GP-Space-Token": tok})
    return code, r


def tool(w, name, tok=TOK, **a):
    code, r = agent(w, "tools/call", tok, name="channel_" + name, arguments=a)
    assert code == 200, r
    if "result" not in r:
        return True, r["error"]["message"]
    return r["result"]["isError"], r["result"]["content"][0]["text"]


def wait_state(w, pid, state):
    for _ in range(60):
        d = call(w, "/api/drafts")[1]
        hit = [x for x in d["recent"] if x["id"] == pid]
        if hit and hit[0]["state"] == state:
            return hit[0]
        time.sleep(0.05)
    raise AssertionError((state, d))


def test_closed_until_space_is_listed(iso):  # noqa: F811
    for path in BASE_CHANNELS:
        assert request(iso, "GET", path, {}, cookie_of(iso))[0] == 403, path
    assert "channels" not in call(iso, "/api/meta")[1]["space"]


def test_open_only_channels_and_not_tasks(ch):
    assert call(ch, "/api/meta")[1]["space"]["channels"] is True
    for path in BASE_CHANNELS:
        code, body = request(ch, "GET", path, {}, cookie_of(ch))
        assert code == 200, (path, code, body)
    assert "/api/inbox/task" not in access.SPACE_CHANNELS and "/api/hub/user" not in access.SPACE_CHANNELS
    assert request(ch, "POST", "/api/inbox/task", {"id": "x"}, cookie_of(ch))[0] == 403


def test_folder_of_space_is_apart_and_closed(ch):
    data = ch["p"].cfg.data
    d = data / "space-channels" / "demo"
    assert (d / "messengers/whatsapp/account.json").stat().st_mode & 0o077 == 0
    assert (d / "messengers").stat().st_mode & 0o077 == 0
    with M.person(data, "s:other"):
        assert M.account("whatsapp") is None and mailsetup.boxes() == []
    assert M.account("whatsapp") is None                                  # и у владельца его нет
    for bad in ("s:../x", "s:", "s:a/b", "s:.."):
        with pytest.raises(ValueError), M.person(data, bad):
            pass
    assert "s:demo" in M.bridge_owners(data)                              # мост поднимается после перезагрузки


def test_agent_works_without_browser_and_sees_tools(ch):
    code, r = agent(ch, "initialize", protocolVersion="2025-06-18")
    assert code == 200 and "tools" in r["result"]["capabilities"]
    names = {t["name"] for t in agent(ch, "tools/list")[1]["result"]["tools"]}
    assert {"channel_list", "channel_chats", "channel_read", "channel_draft", "channel_mails"} <= names
    assert not [n for n in names if "send" in n or "apply" in n or "yes" in n]      # отправить агент не может
    err, text = tool(ch, "read", channel="whatsapp", chat="7@s.whatsapp.net")
    assert not err and "привет" in text and ch["calls"][-1][3] == "demo"
    err, text = tool(ch, "list")
    assert not err and "kostya@example.org" not in text and "app_password" not in text


def test_agent_of_other_space_gets_nothing(ch):
    err, text = tool(ch, "read", tok="tok-other", channel="whatsapp", chat="7@s.whatsapp.net")
    assert err and "привет" not in text and not ch["calls"]
    ch["p"].cfg.space_channels = ["demo", "other"]                       # даже если каналы открыты и там
    err, text = tool(ch, "read", tok="tok-other", channel="whatsapp", chat="7@s.whatsapp.net")
    assert err and "не подключён" in text and not ch["calls"]
    assert agent(ch, "tools/list", tok="wrong")[0] == 403


def test_draft_goes_only_after_yes_and_once(ch):
    err, text = tool(ch, "draft", channel="whatsapp", chat="7@s.whatsapp.net", text="Буду в три")
    assert not err
    pid = json.loads(text)["id"]
    assert not ch.get("sent")
    d = [x for x in call(ch, "/api/drafts")[1]["drafts"] if x["id"] == pid]
    assert d and d[0]["text"] == "Буду в три" and "Анна" in d[0]["summary"]
    ok = {"svc": "whatsapp", "id": pid}
    assert request(ch, "POST", "/api/drafts/yes", ok, cookie_of(ch))[0] == 200
    wait_state(ch, pid, "done")
    request(ch, "POST", "/api/drafts/yes", ok, cookie_of(ch))             # второе «Да» — без второй отправки
    time.sleep(0.2)
    assert ch["sent"] == [{"chat": "7@s.whatsapp.net", "text": "Буду в три"}]


def test_no_means_never(ch):
    pid = json.loads(tool(ch, "draft", channel="whatsapp", chat="7@s.whatsapp.net", text="нет")[1])["id"]
    assert request(ch, "POST", "/api/drafts/no", {"svc": "whatsapp", "id": pid}, cookie_of(ch))[0] == 200
    assert request(ch, "POST", "/api/drafts/yes", {"svc": "whatsapp", "id": pid}, cookie_of(ch))[0] == 400
    time.sleep(0.2)
    assert not ch.get("sent")


@pytest.mark.parametrize("answer", [{}, TimeoutError(), M.BridgeError("мост не отвечает: timed out"),
                                    M.BridgeError("Telegram не вернул id сообщения: итог НЕИЗВЕСТНО — проверьте чат")])
def test_unknown_result_is_not_success(ch, answer):
    ch["answer"] = answer
    pid = json.loads(tool(ch, "draft", channel="whatsapp", chat="7@s.whatsapp.net", text="x")[1])["id"]
    request(ch, "POST", "/api/drafts/yes", {"svc": "whatsapp", "id": pid}, cookie_of(ch))
    assert "Проверьте чат" in wait_state(ch, pid, "failed")["error"]
    assert request(ch, "POST", "/api/drafts/retry", {"svc": "whatsapp", "id": pid}, cookie_of(ch))[0] == 200
    assert pid in [x["id"] for x in call(ch, "/api/drafts")[1]["drafts"]]          # снова ждёт «Да», сам не ушёл


def test_agent_cannot_invent_chat(ch):
    err, text = tool(ch, "draft", channel="whatsapp", chat="999@s.whatsapp.net", text="x")
    assert err and "нет в списке" in text


def test_mail_draft_from_own_box(ch, monkeypatch):
    from gas_pult.connectors import mail_mcp
    sent = []
    monkeypatch.setattr(mail_mcp, "_send", lambda box, msg: sent.append((msg["From"], msg["To"])))
    err, text = tool(ch, "mail_draft", to=["a@example.org"], subject="Смета", body="Добрый день")
    assert not err and sent == []
    pid = json.loads(text)["id"]
    request(ch, "POST", "/api/drafts/yes", {"svc": "mail", "id": pid}, cookie_of(ch))
    wait_state(ch, pid, "done")
    assert sent == [("kostya@example.org", "a@example.org")]


def test_mail_form_cannot_probe_server_network(ch, monkeypatch):
    seen = []
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: seen.append(a) or (_ for _ in ()).throw(OSError()))
    with M.person(ch["p"].cfg.data, "s:demo"):
        for host in ("127.0.0.1", "localhost", "192.168.122.1", "169.254.169.254", "::1"):
            assert not mailsetup.public_host(host), host
            r = mailsetup.connect("a@example.org", "pw", host=host, smtp_host=host)
            assert r["ok"] is False and "не найден в интернете" in r["receive"]["why"]
    assert not seen and mailsetup.public_host("127.0.0.1")               # владельцу свой сервер можно


def test_member_outside_space_still_mail_only(ch):
    with M.person(ch["p"].cfg.data, 11), pytest.raises(ValueError):
        member_reply.create({"svc": "whatsapp", "chat": "1", "from": "x"}, "текст")


def test_enabled_is_exact():
    C = SimpleNamespace(space_channels=["demo"])
    assert space_channels.enabled(C, "demo")
    assert not space_channels.enabled(C, "dem") and not space_channels.enabled(C, None)
    every = SimpleNamespace(space_channels=["*"])
    assert space_channels.enabled(every, "demo") and not space_channels.enabled(every, None)


def test_telemost_official_server_in_space_catalog():
    from gas_pult import mcp, space_mcp
    p = next(x for x in space_mcp.presets() if x["id"] == "telemost")
    cfg = mcp.http_config(p, mcp.values_of(p, {"token": "y0_test"}))
    assert cfg == {"type": "http", "url": "https://mcp.360.yandex.net/v1/telemost/mcp",
                   "headers": {"Authorization": "OAuth y0_test"}}


def test_group_is_named_as_group_not_as_author(ch):
    with M.person(ch["p"].cfg.data, "s:demo"):
        r = member_reply.create({"svc": "whatsapp", "chat": "9@g.us", "from": "Пётр"}, "Привет всем")
    assert r["to"] == ["группа: Стройка"]


def test_unknown_result_is_checked_in_chat_before_repeat(ch):
    ch["answer"] = TimeoutError()
    pid = json.loads(tool(ch, "draft", channel="whatsapp", chat="7@s.whatsapp.net", text="x")[1])["id"]
    ok = {"svc": "whatsapp", "id": pid}
    request(ch, "POST", "/api/drafts/yes", ok, cookie_of(ch))
    wait_state(ch, pid, "failed")
    ch["sent_by_me"] = [{"me": True, "text": "x", "ts": time.time()}]            # сообщение на самом деле ушло
    code, r = request(ch, "POST", "/api/drafts/retry", ok, cookie_of(ch))
    assert code == 200 and r["sent"] is True
    wait_state(ch, pid, "done")
    assert len([c for c in ch["calls"] if c[1] == "apply"]) == 1          # второй отправки нет


def test_crm_token_does_not_see_channel_drafts(ch):
    tool(ch, "draft", channel="whatsapp", chat="7@s.whatsapp.net", text="личное-ZX")
    assert "личное-ZX" in json.dumps(call(ch, "/api/drafts")[1], ensure_ascii=False)
    code, r = request(ch, "GET", "/api/v1/drafts", {}, {"Authorization": "Bearer " + ch["tok_mine"]["token"]})
    assert "личное-ZX" not in json.dumps(r, ensure_ascii=False), code


def test_mail_connects_to_checked_ip_only(ch, monkeypatch):
    """Имя при втором разрешении указывает внутрь — соединяемся с проверенным IP; внутренний адрес не набираем."""
    import imaplib

    from gas_pult.connectors import _core
    dialed, answers = [], iter(["93.184.216.34", "127.0.0.1"])
    monkeypatch.setattr(_core.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (next(answers), 0))])

    def dial(addr, *a, **k):
        dialed.append(addr)
        raise OSError("стоп")
    monkeypatch.setattr(_core.socket, "create_connection", dial)
    with M.person(ch["p"].cfg.data, "s:demo"):
        cls = _core.guarded(imaplib.IMAP4_SSL)
        for _ in range(2):
            with pytest.raises(OSError):
                cls("evil.example.org", 993)
    assert dialed == [("93.184.216.34", 993)]
    assert _core.guarded(imaplib.IMAP4_SSL) is imaplib.IMAP4_SSL           # у владельца — как раньше
