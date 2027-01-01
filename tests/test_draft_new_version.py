"""Новая версия черновика заменяет прежнюю (владелец 01.01: «один раз подтвердил — этого достаточно»): в «Ждут «Да»»
остаётся одна карточка, одинаковые не копятся, уже отправленное второй раз не предлагается. Решает агент параметром
``replaces`` — прежнее сообщение молча не пропадает. Данные вымышленные."""
import json
import os
from pathlib import Path

import pytest
from test_space_channels import ch, tool, wait_state  # noqa: F401
from test_space_isolation import cookie_of, iso, request  # noqa: F401
from test_tenant_testers import call, world  # noqa: F401

from gas_pult import drafts
from gas_pult import messengers as M
from gas_pult.connectors import _core, calendar_mcp, mail_mcp, tgself_mcp
from gas_pult.messengers import mcp_server

SCHEMA = {"type": "object", "properties": {"chat": {"type": "string"}, "text": {"type": "string"}},
          "required": ["chat", "text"]}
SRV = {"name": "t", "instructions": "", "tools": [
    {"name": "t_propose_send", "description": "", "inputSchema": SCHEMA,
     "fn": lambda a: _core.propose("t", "send", dict(a), f"Отправить в Тест «{a['chat']}»: {a['text'][:300]}")},
    {"name": "t_get", "description": "", "inputSchema": SCHEMA, "fn": lambda a: a}]}


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))
    monkeypatch.delenv("TMUX_PANE", raising=False)
    return tmp_path / "confirm" / "t"


def send(text, chat="7", ok=True, **a):
    """Агент создаёт черновик инструментом: словарь черновика или текст ошибки."""
    r = _core.handle(SRV, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "t_propose_send", "arguments": {"chat": chat, "text": text, **a}}})["result"]
    got = r["content"][0]["text"]
    assert r["isError"] is not ok, got
    return json.loads(got) if ok else got


def cards():
    return drafts.listing(None)["drafts"]


def done(pid, **kw):
    """Человек нажал «Да», сервис ответил."""
    rec = _core.take_confirmed("t", pid, need_flag=False, approve=lambda *a: True)
    _core.settle("t", pid, **kw)
    return rec


def test_every_draft_tool_offers_replaces_and_nothing_else_changes():
    for srv in (SRV, tgself_mcp.SERVER, mail_mcp.SERVER, calendar_mcp.SERVER, mcp_server.server("whatsapp")):
        shown = {t["name"]: t for t in _core.handle(srv, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                 ["result"]["tools"]}
        for t in srv["tools"]:
            props, out = t["inputSchema"].get("properties") or {}, shown[t["name"]]
            extra = set(out["inputSchema"].get("properties") or {}) - set(props)
            assert extra == ({"replaces"} if _core._is_draft(t["name"]) else set()), t["name"]
            assert "replaces" not in props and "replaces" not in (out["inputSchema"].get("required") or [])
            assert "fn" in t and "fn" not in out
        assert any(_core._is_draft(n) for n in shown)


def test_tools_that_create_drafts_have_names_the_core_knows():
    """Коннектор зовёт ``_core.propose`` — у него есть инструмент-черновик: без имени по правилу замены не будет."""
    import importlib
    root = Path(_core.__file__).parent
    for f in sorted(root.glob("*_mcp.py")):
        if "_core.propose(" in f.read_text("utf-8"):
            srv = importlib.import_module(f"gas_pult.connectors.{f.stem}").SERVER
            assert [t["name"] for t in srv["tools"] if _core._is_draft(t["name"])], f.name


def test_second_to_same_person_asks_agent_and_creates_nothing(box):
    a = send("Буду в три, возьму договор")
    why = send("Буду в четыре, возьму договор", ok=False)
    assert a["id"] in why and "Буду в три" in why and 'replaces="нет"' in why      # видно, что именно уже ждёт
    assert [c["id"] for c in cards()] == [a["id"]]


def test_new_version_leaves_one_card_with_mark_and_whole_text(box):
    a = send("Буду в три")
    text = "Буду в четыре.\n\nВозьму договор и акт. " + "Подробности ниже. " * 40
    b = send(text, replaces=a["id"])
    (c,) = cards()
    assert c["id"] == b["id"] and c["text"] == text.strip() and c["text_cut"] is False
    assert c["head"] == "Отправить в Тест «7»: [новая версия, прежняя снята]"
    assert (box / f"{a['id']}.withdrawn").exists() and not (box / f"{a['id']}.json").exists()    # след остался
    with pytest.raises(_core.ToolError, match="заменила новая версия"):
        _core.take_confirmed("t", a["id"], need_flag=False, approve=lambda *x: True)
    with pytest.raises(ValueError, match="не найден"):
        drafts.peek(None, "t", a["id"])                                            # «Да» к снятому не подходит
    assert done(b["id"])["params"]["text"] == text
    assert cards() == []


def test_third_version_keeps_one_mark(box):
    a = send("один")
    b = send("два", replaces=a["id"])
    send("три", replaces=b["id"])
    (c,) = cards()
    assert c["text"] == "три" and c["head"].count("новая версия") == 1


def test_separate_message_is_kept(box):
    send("Буду в три")
    send("И ещё: пришлите, пожалуйста, счёт", replaces="нет")
    assert {c["text"] for c in cards()} == {"Буду в три", "И ещё: пришлите, пожалуйста, счёт"}


def test_same_draft_is_not_created_twice(box):
    a = send("Буду в три")
    b = send("Буду в три")
    assert b["id"] == a["id"] and "второй не создан" in b["status"] and len(cards()) == 1


def test_sent_message_is_not_offered_again(box):
    a = send("Буду в три")
    done(a["id"])
    assert "уже выполнено" in send("Буду в три", ok=False) and cards() == []
    assert "уже ушла" in send("Буду в четыре", ok=False, replaces=a["id"]) and cards() == []
    send("Буду в три", replaces="нет")                                             # нужно ещё раз — можно
    send("Буду в пять", chat="8")                                                  # другому человеку — без вопросов
    assert len(cards()) == 2


def test_failed_is_replaced_and_unknown_is_not(box):
    a = send("Буду в три")
    done(a["id"], error="нет связи")
    b = send("Буду в четыре", replaces=a["id"])
    assert (box / f"{a['id']}.withdrawn").exists()                                 # «Повторить» старый уже нельзя
    assert not [x for x in drafts.listing(None)["recent"] if x["id"] == a["id"]]
    done(b["id"], error="итог НЕИЗВЕСТНО", unknown=True)
    assert "проверьте чат" in send("Буду в пять", ok=False, replaces=b["id"])
    assert "итог неизвестен" in send("Буду в четыре", ok=False)
    assert (box / f"{b['id']}.failed").exists()                                    # предупреждение человеку осталось


def test_rejected_then_new_is_plain_draft(box):
    a = send("Буду в три")
    drafts.reject(None, "t", a["id"])
    send("Буду в четыре", replaces=a["id"])
    (c,) = cards()
    assert c["text"] == "Буду в четыре" and "новая версия" not in c["head"]


def test_wrong_id_and_other_recipient(box):
    assert "нет" in send("x", ok=False, replaces="0123456789ab") and cards() == []
    a = send("Смета готова", chat="7")
    send("Смета готова", chat="8", replaces=a["id"])                               # сменили получателя — видно какого
    (c,) = cards()
    assert c["to_id"] == "8" and "прежняя (Отправить в Тест «7») снята" in c["head"]


def test_human_draft_is_never_touched_by_agent(box):
    h = _core.propose("t", "send", {"chat": "7", "text": "Пишу сам"}, "Отправить в Тест «7»: Пишу сам")
    assert "сам человек" in send("Пишу за человека", ok=False, replaces=h["id"])
    a = send("Пишу за человека")                                                   # и не мешает создать свой
    assert {c["id"] for c in cards()} == {h["id"], a["id"]}


def test_other_window_does_not_interfere(box, monkeypatch):
    monkeypatch.setenv("TMUX_PANE", "%1")
    a = send("Из первого окна")
    monkeypatch.setenv("TMUX_PANE", "%2")
    b = send("Из второго окна")
    assert {c["id"] for c in cards()} == {a["id"], b["id"]}
    send("Штаб поправил текст первого", replaces=a["id"])                          # назвали явно — можно
    assert {c["text"] for c in cards()} == {"Из второго окна", "Штаб поправил текст первого"}


def test_human_decided_while_agent_was_writing(box, monkeypatch):
    a = send("Буду в три")
    monkeypatch.setattr(_core, "_withdraw", lambda f: False)                       # «Да» успело раньше
    assert "только что" in send("Буду в четыре", ok=False, replaces=a["id"])
    assert [c["id"] for c in cards()] == [a["id"]]                                 # вторую версию не подсунули


def test_draft_gone_between_yes_and_send_is_not_sent(box):
    a = send("Буду в три")

    def yes(*_):                                                                   # пока спрашивали «Да» — новая версия
        send("Буду в четыре", replaces=a["id"])
        return True
    with pytest.raises(_core.ToolError, match="заменила новая версия"):
        _core.take_confirmed("t", a["id"], need_flag=False, approve=yes)
    assert [c["text"] for c in cards()] == ["Буду в четыре"]


def test_recipient_ignores_names_case_and_order():
    a = {"to": ["Анна <Anna@Example.org>", "b@example.org"]}
    assert _core.recipient(a) == _core.recipient({"to": ["B@example.org", "anna@example.org"]})
    assert _core.recipient({"chat": 7}) == {"7"} and _core.recipient({"chat_id": 7}) == {"7"}
    assert _core.recipient({"deal_id": 5}) == set()


def test_actions_without_recipient_do_not_block_each_other(box):
    for n in (1, 2):
        _core._version.v = ""
        try:
            _core.propose("t", "deal_stage", {"deal_id": n}, f"сделка {n}")
        finally:
            _core._version.v = None
    assert len(cards()) == 2


def test_telegram_and_mail_cards_keep_whom_and_subject(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path / "confirm"))
    monkeypatch.delenv("TMUX_PANE", raising=False)
    keys = tmp_path / "keys"
    keys.mkdir()
    (keys / "mail-main.json").write_text(json.dumps({"host": "imap.example.org", "user": "me@example.org",
                                                     "app_password": "x"}))
    (keys / "mail-main.json").chmod(0o600)
    monkeypatch.setenv("GAS_MAIL_KEY_DIR", str(keys))

    def ask(srv, name, **a):
        r = _core.handle(srv, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": name, "arguments": a}})["result"]
        assert not r["isError"], r
        return json.loads(r["content"][0]["text"])
    a = ask(tgself_mcp.SERVER, "tg_propose_send", chat="1000001", text="Созвон в час")
    ask(tgself_mcp.SERVER, "tg_propose_send", chat="1000001", text="Созвон в два", replaces=a["id"])
    b = ask(mail_mcp.SERVER, "mail_propose_send", to=["ira@example.org"], subject="Смета", body="Добрый день")
    ask(mail_mcp.SERVER, "mail_propose_send", to=["Ира <IRA@example.org>"], subject="Смета, версия 2",
        body="Добрый день! Исправила итог", replaces=b["id"])
    got = {c["svc"]: c for c in cards()}
    assert len(cards()) == 2
    assert got["tgself"]["head"] == "Telegram → 1000001: [новая версия, прежняя снята]"      # имя подставит панель
    assert got["tgself"]["text"] == "Созвон в два"
    assert "Смета, версия 2" in got["mail"]["head"] and got["mail"]["head"].endswith("[новая версия, прежняя снята]")
    assert got["mail"]["text"] == "Добрый день! Исправила итог" and got["mail"]["to_id"]


def test_space_has_the_same_rule(ch):  # noqa: F811
    def mk(text, **a):
        err, out = tool(ch, "draft", channel="whatsapp", chat="7@s.whatsapp.net", text=text, **a)
        return err, out if err else json.loads(out)
    _, a = mk("Буду в три")
    err, why = mk("Буду в четыре")
    assert err and a["id"] in why and "Буду в три" in why
    assert mk("Буду в три")[1]["id"] == a["id"]                                    # такой же — тот же черновик
    err, b = mk("Буду в четыре", replaces=a["id"])
    assert not err
    (c,) = call(ch, "/api/drafts")[1]["drafts"]
    assert c["id"] == b["id"] and c["text"] == "Буду в четыре" and "[новая версия, прежняя снята]" in c["head"]
    code, r = request(ch, "POST", "/api/drafts/yes", {"svc": "whatsapp", "id": a["id"]}, cookie_of(ch))
    assert code == 400 and "новой версией" in json.dumps(r, ensure_ascii=False)
    assert request(ch, "POST", "/api/drafts/yes", {"svc": "whatsapp", "id": b["id"]}, cookie_of(ch))[0] == 200
    wait_state(ch, b["id"], "done")
    assert ch["sent"] == [{"chat": "7@s.whatsapp.net", "text": "Буду в четыре"}]   # ушла одна, последняя версия
    assert "уже выполнено" in mk("Буду в четыре")[1]


def test_space_human_reply_is_apart_from_agent(ch):  # noqa: F811
    from gas_pult import member_reply
    with M.person(ch["p"].cfg.data, "s:demo"):
        h = member_reply.create({"svc": "whatsapp", "chat": "7@s.whatsapp.net"}, "Отвечаю сам")
    err, out = tool(ch, "draft", channel="whatsapp", chat="7@s.whatsapp.net", text="От агента", replaces=h["id"])
    assert err and "сам человек" in out
    err, out = tool(ch, "draft", channel="whatsapp", chat="7@s.whatsapp.net", text="От агента")
    assert not err
    assert {c["text"] for c in call(ch, "/api/drafts")[1]["drafts"]} == {"Отвечаю сам", "От агента"}


def test_tests_never_write_to_real_confirm_list():
    """29.12: тесты Notion клали черновики в настоящий список «Да» владельца — теперь папка всегда временная."""
    d = Path(os.environ["GAS_CONFIRM_DIR"])
    assert d != _core.CONFIRM_DIR and Path.home() / ".local/state" not in d.parents
