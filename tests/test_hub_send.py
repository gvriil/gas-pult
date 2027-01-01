"""«Мессенджер», прямая отправка по кнопке человека (T592, шаг 3): нажатие в панели — единственный путь; агент так
отправить не может. Данные выдуманные, текстов переписки в проверках нет."""

import re
import types
from pathlib import Path

import pytest

from gas_pult import access, drafts, inbox
from gas_pult import messengers as M
from gas_pult.hub import store
from gas_pult.routes import hub as routes

SRC = Path(routes.__file__).resolve().parents[1]


class Approvals:
    def __init__(self):
        self.granted = []

    def grant(self, scope, svc, pid, digest):
        self.granted.append((scope, svc, pid, digest))


HEADERS = {"Origin": "https://pult.example", "Host": "pult.example", "Sec-Fetch-Site": "same-origin"}


def human(tmp_path, via="browser", uid=None, own_origin=True, headers=None):
    audits = []

    def same_origin():
        if not own_origin:
            raise ValueError("запрос не со страницы панели")
    s = types.SimpleNamespace(
        panel=types.SimpleNamespace(cfg=types.SimpleNamespace(data=tmp_path, hub=True, origins=[]),
                                    approvals=Approvals()),
        person=lambda: uid, space=lambda: None, via=lambda: via, same_origin=same_origin,
        headers=dict(HEADERS if headers is None else headers),
        audit=lambda ev, mid="", **kw: audits.append((ev, mid, kw)))
    s.audits = audits
    return s


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("GAS_MSG_DIR", raising=False)
    monkeypatch.setattr(M, "shared_root", lambda: tmp_path / "msg", raising=False)
    drafted, ran, settled = [], [], []
    monkeypatch.setattr(inbox, "reply",
                        lambda row, text: drafted.append((row, text)) or {"id": "d" + str(len(drafted))})
    monkeypatch.setattr(drafts, "peek", lambda slug, svc, pid: {"digest": "dg-" + pid, "action": "send"})
    bridge = types.SimpleNamespace(error=None, reply={"ok": True})   # что ответит мост: ошибка или ответ

    def call(svc, op, timeout=30, **kw):
        ran.append((svc, kw.get("id")))
        if bridge.error:
            raise bridge.error
        return bridge.reply
    monkeypatch.setattr(M, "call", call)
    from gas_pult.connectors import _core
    monkeypatch.setattr(_core, "settle", lambda svc, pid, error=None: settled.append((svc, pid, error)))

    held = []

    class Sync:                                                     # поток отправки — сразу, чтобы проверять итог
        def __init__(self, target, args=(), daemon=None):
            self.t, self.a = target, args

        def start(self):
            held.append((self.t, self.a)) if bridge_hold[0] else self.t(*self.a)
    bridge_hold = [False]
    monkeypatch.setattr(routes, "threading", types.SimpleNamespace(Thread=Sync))   # только в обработчике
    s = human(tmp_path)
    ent = routes.hub_entity(s, {"kind": "human", "name": "Анна"})
    ch = routes.hub_channel(s, {"act": "add", "id": ent["id"], "svc": "whatsapp", "chat": "1@s.whatsapp.net",
                                "confirmed": True})
    return types.SimpleNamespace(tmp=tmp_path, s=s, ent=ent, ch=ch, drafted=drafted, ran=ran, settled=settled,
                                 bridge=bridge, n=[0], hold=bridge_hold, held=held)


def send(e, s=None, **kw):
    """Как кнопка: операция новая, пока не передан тот же ``op``; канал — тот, что человек видел (svc, chat)."""
    e.n[0] += 1
    body = {"id": e.ent["id"], "cid": e.ch["id"], "svc": e.ch["svc"], "chat": e.ch["chat"], "text": "Привет",
            "op": f"op-{e.n[0]:020d}", **kw}
    return routes.hub_send(s or e.s, body)


# ---------- человек нажал кнопку: одно «Да», одно выполнение ----------

def test_click_grants_one_approval_for_exactly_this_draft_and_runs_it_once(env):
    out = send(env)
    assert (out["ok"], out["id"], out["svc"], out["to"], out["state"]) == (True, "d1", "whatsapp", "Анна", "granted")
    assert env.s.panel.approvals.granted == [("", "whatsapp", "d1", "dg-d1")]
    assert env.ran == [("whatsapp", "d1")]
    assert env.drafted == [({"svc": "whatsapp", "chat": "1@s.whatsapp.net", "from": "Анна"}, "Привет")]
    assert (env.tmp / "inbox_drafts.json").is_file()                 # выполнит панель: у такого черновика нет агента


def test_journal_and_audit_keep_no_text(env):
    send(env, text="секретный текст сообщения")
    hist = store.Hub(env.tmp / "msg" / "hub.sqlite3").history(env.ent["id"])
    assert hist[0]["action"] == "sent" and hist[0]["note"] == "whatsapp, 25 зн."
    assert "секретный" not in repr(hist) and "секретный" not in repr(env.s.audits)
    assert env.s.audits[0][0] == "hub_send" and env.s.audits[0][2] == {"svc": "whatsapp", "n": 25}


# ---------- агент и чужой сайт так отправить не могут ----------

@pytest.mark.parametrize("via", ["apitoken", "focus", "slink", "bridge", "", None])
def test_only_a_human_session_can_send_not_a_token_focus_link_or_bridge(env, via):
    s = human(env.tmp, via=via)
    with pytest.raises(PermissionError, match="только человек"):
        send(env, s)
    assert s.panel.approvals.granted == [] and env.drafted == [] and env.ran == []   # ни черновика, ни «Да»


def test_a_page_from_another_site_cannot_send(env):
    s = human(env.tmp, own_origin=False)
    with pytest.raises(ValueError, match="не со страницы панели"):
        send(env, s)
    assert s.panel.approvals.granted == [] and env.drafted == []


def test_member_cannot_send_from_the_messenger_yet(env):
    s = human(env.tmp, uid="777")
    with pytest.raises(ValueError, match="у участника"):
        send(env, s)
    assert s.panel.approvals.granted == [] and env.drafted == []


def test_route_is_only_for_the_panel_not_for_tokens_or_spaces():
    p = "/api/hub/send"
    assert p in access.CONFIRM and p in access.MEMBER_ONLY      # свежая сессия браузера, как у «Да»
    assert p in access.SPACE_CLOSED                             # пространство клиента — закрыто
    tokens = [x for group in (*access.V1_GET.values(), *access.V1_POST.values()) for x in group]
    assert p not in tokens and not any(t.startswith("/api/hub") for t in tokens)   # токену внешней системы — нельзя


def test_nobody_but_the_panel_buttons_can_grant_an_approval():
    """«Да» кладёт только панель: ``approvals.grant`` вызывают три обработчика кнопок со страницы панели (с проверкой
    происхождения): «Да» у черновика, подтверждение устройства и эта кнопка. Агентам доступны мосты, коннекторы и MCP —
    ни в одном из них такого вызова нет; четвёртый вызов появится — тест покажет."""
    users = sorted(str(f.relative_to(SRC)) for f in SRC.rglob("*.py")
                   if re.search(r"approvals\.grant\(", f.read_text(encoding="utf-8")))
    assert users == ["member_reply.py", "routes/bridge.py", "routes/hub.py", "routes/integrations.py"]
    # каналы пространства: ``_send_message`` зовут только «Да» человека (``yes``) и кнопка «Отправить»
    who = sorted(str(f.relative_to(SRC)) for f in SRC.rglob("*.py") if "_send_message(" in f.read_text("utf-8"))
    assert who == ["member_reply.py", "routes/hub.py"]
    assert (SRC / "member_reply.py").read_text("utf-8").count("_send_message(") == 2
    for f in users[1:]:                                         # у member_reply проверка — в маршрутах, что его зовут
        src = (SRC / f).read_text(encoding="utf-8")
        body = src.split("approvals.grant(")[0].rsplit("\ndef ", 1)[1]
        assert "same_origin()" in body, f                       # у каждого — проверка «запрос со страницы панели»


# ---------- что можно отправить ----------

def test_only_own_open_channels_with_a_chat_on_a_bridge_and_a_real_text(env):
    other = routes.hub_entity(env.s, {"kind": "human", "name": "Борис"})
    with pytest.raises(LookupError):
        send(env, id=other["id"])                                                  # канал чужого человека
    hand = routes.hub_channel(env.s, {"act": "add", "id": env.ent["id"], "svc": "telegram", "value": "@anna_k"})
    with pytest.raises(LookupError):
        send(env, cid=hand["id"])                                                  # адрес вручную, чата нет
    mail = routes.hub_channel(env.s, {"act": "add", "id": env.ent["id"], "svc": "mail", "chat": "b:7",
                                      "confirmed": True})
    with pytest.raises(ValueError, match="письмо"):
        send(env, cid=mail["id"], svc="mail", chat="b:7")
    for bad, why in (("  ", "пустое"), ("x" * 4001, "длиннее")):
        with pytest.raises(ValueError, match=why):
            send(env, text=bad)
    routes.hub_channel(env.s, {"act": "unlink", "cid": env.ch["id"]})
    with pytest.raises(LookupError):
        send(env)                                                                  # разъединённый канал — нельзя
    assert env.s.panel.approvals.granted == [] and env.drafted == [] and env.ran == []


def test_switched_off_module_does_not_send(env):
    env.s.panel.cfg.hub = False
    with pytest.raises(ValueError, match="выключен"):
        send(env)
    assert env.drafted == []


# ---------- слепое ревью #1245: повтор, неизвестный исход, неоднозначный канал, Origin ----------

def test_same_operation_twice_sends_once_and_returns_the_first_result(env):
    """Находка 1: потерянный ответ, повторное нажатие, повтор запроса — тот же ``op`` не создаёт второй отправки."""
    first = send(env, op="op-" + "a" * 20)
    again = send(env, op="op-" + "a" * 20)
    assert first["state"] == "granted" and again["dup"] is True and again["id"] == first["id"]
    assert len(env.drafted) == 1 and len(env.ran) == 1 and len(env.s.panel.approvals.granted) == 1


def test_same_text_to_same_channel_from_a_second_tab_is_not_sent_again(env):
    send(env)
    second = send(env)                                  # другая вкладка: свой номер операции, тот же адресат и текст
    assert second["dup"] is True and len(env.drafted) == 1 and len(env.s.panel.approvals.granted) == 1
    other = send(env, text="Другой текст")                      # иной текст — новая отправка
    assert "dup" not in other and len(env.drafted) == 2


def test_parallel_requests_with_one_operation_grant_exactly_once(env):
    import threading as th
    results, barrier = [], th.Barrier(8)
    body = {"id": env.ent["id"], "cid": env.ch["id"], "svc": env.ch["svc"], "chat": env.ch["chat"], "text": "Привет",
            "op": "op-" + "b" * 20}

    def go():
        barrier.wait()
        results.append(routes.hub_send(env.s, dict(body)))
    ts = [th.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert len(results) == 8 and len(env.s.panel.approvals.granted) == 1 and len(env.ran) == 1
    assert sum(1 for r in results if not r.get("dup")) == 1                 # новая — одна, остальные — повторы


def test_operation_id_is_required_and_cannot_be_reused_for_another_text(env):
    with pytest.raises(ValueError, match="номера операции"):
        send(env, op="x")
    send(env, op="op-" + "c" * 20)
    with pytest.raises(ValueError, match="занят другим"):
        send(env, op="op-" + "c" * 20, text="Совсем другое")


def test_journal_failure_after_the_approval_does_not_cause_a_second_send(env, monkeypatch):
    monkeypatch.setattr(store.Hub, "log_send", lambda *a: (_ for _ in ()).throw(OSError("диск")))
    out = send(env, op="op-" + "d" * 20)
    assert out["ok"] and len(env.ran) == 1
    assert send(env, op="op-" + "d" * 20)["dup"] is True and len(env.ran) == 1


def test_draft_failure_before_the_approval_frees_the_operation_for_a_retry(env, monkeypatch):
    monkeypatch.setattr(inbox, "reply", lambda row, text: (_ for _ in ()).throw(ValueError("нет черновика")))
    with pytest.raises(ValueError, match="нет черновика"):
        send(env)
    assert env.s.panel.approvals.granted == [] and env.ran == []
    monkeypatch.setattr(inbox, "reply", lambda row, text: {"id": "dz"})
    assert send(env)["state"] == "granted"                         # до «Да» ничего не ушло — повторить можно


def state_of(env, out):
    s = types.SimpleNamespace(**{**vars(env.s), "via": lambda: "browser"})
    return routes.hub_send_state(s, {"op": out["op"]})["state"]


def test_bridge_timeout_is_unknown_not_failed_and_blocks_a_blind_retry(env):
    """Находка 2: таймаут — исход неизвестен; в «Ждут Да» — текст «проверьте переписку»; повтор — только с force."""
    env.bridge.error = TimeoutError("timed out")
    out = send(env, op="op-" + "e" * 20)
    assert state_of(env, out) == "unknown"
    assert env.settled and "Результат неизвестен" in env.settled[0][2] and "роверьте переписку" in env.settled[0][2]
    with pytest.raises(ValueError, match="Результат неизвестен"):
        send(env)                                                   # новая операция, тот же адресат и текст
    env.bridge.error = None
    forced = send(env, force=True)
    assert forced["state"] == "granted" and len(env.ran) == 2      # человек проверил и подтвердил — тогда можно


def test_bridge_not_answering_is_unknown_but_a_clear_bridge_error_is_failed(env):
    env.bridge.error = M.BridgeError("мост не отвечает: [Errno 111]")
    assert state_of(env, send(env, text="а")) == "unknown"
    env.bridge.error = M.BridgeError("нет такого чата")
    out = send(env, text="б")
    assert state_of(env, out) == "failed" and "нет такого чата" in env.settled[-1][2]
    env.bridge.error = None
    assert send(env, text="б")["state"] == "granted"               # точная ошибка — повтор можно без force


def test_success_is_recorded_as_sent(env):
    assert state_of(env, send(env)) == "sent"


def test_archived_or_merged_card_cannot_send(env):
    other = routes.hub_entity(env.s, {"kind": "human", "name": "Анна дубль"})
    routes.hub_entity(env.s, {"act": "archive", "id": env.ent["id"]})
    with pytest.raises(ValueError, match="архиве"):
        send(env)
    routes.hub_entity(env.s, {"act": "restore", "id": env.ent["id"]})
    hub = store.Hub(env.tmp / "msg" / "hub.sqlite3")
    hub.merge(other["id"], env.ent["id"], confirmed=True)             # Анна объединена в «Анна дубль»
    with pytest.raises(ValueError, match="объединена"):
        send(env)                                                     # из объединённой карточки — нельзя
    out = routes.hub_send(env.s, {"id": other["id"], "cid": env.ch["id"], "svc": env.ch["svc"], "chat": env.ch["chat"],
                                  "text": "Привет", "op": "op-" + "f" * 20})
    assert out["state"] == "granted" and out["to"] == "Анна дубль"    # из главной — можно, канал виден с пометкой
    assert env.drafted[-1][0]["chat"] == env.ch["chat"]


def test_channel_must_be_the_one_the_human_saw(env):
    """Находка 4: после смены привязки отправка по ``cid`` с другим адресом — отказ; разъединённый канал — тоже."""
    with pytest.raises(ValueError, match="привязка канала изменилась"):
        send(env, chat="2@s.whatsapp.net")
    with pytest.raises(ValueError, match="привязка канала изменилась"):
        send(env, svc="max")
    routes.hub_channel(env.s, {"act": "unlink", "cid": env.ch["id"]})
    routes.hub_channel(env.s, {"act": "add", "id": env.ent["id"], "svc": "whatsapp", "chat": "2@s.whatsapp.net",
                               "confirmed": True})
    with pytest.raises(LookupError):
        send(env)                                                     # старый cid уже закрыт
    assert env.s.panel.approvals.granted == [] and env.drafted == []


@pytest.mark.parametrize("headers", [
    {"Host": "pult.example"},                                                                      # нет Origin
    {"Origin": "http://pult.example", "Host": "pult.example"},                                     # не та схема
    {"Origin": "https://evil.example", "Host": "pult.example"},                                    # чужой сайт
    {"Origin": "https://pult.example", "Host": "pult.example", "Sec-Fetch-Site": "cross-site"},    # браузер: чужой
    {"Origin": "https://pult.example:8443", "Host": "pult.example"},                               # другой порт
    {"Host": "pult.example", "Sec-Fetch-Site": "none"}])
def test_origin_must_be_exactly_the_panel_page(env, headers):
    s = human(env.tmp, headers=headers)
    with pytest.raises(ValueError, match="не со страницы панели"):
        send(env, s)
    assert s.panel.approvals.granted == [] and env.drafted == []


def test_origin_accepts_the_page_localhost_and_listed_origins(env):
    for h in ({"Origin": "https://pult.example", "Host": "pult.example"},
              {"Host": "pult.example", "Sec-Fetch-Site": "same-origin"},
              {"Origin": "http://localhost:8765", "Host": "localhost:8765"}):
        assert send(env, human(env.tmp, headers=h), text=h.get("Origin", "x") + "!")["ok"]
    s = human(env.tmp, headers={"Origin": "https://t.lagoda.app", "Host": "pult.example"})
    s.panel.cfg.origins = ["https://t.lagoda.app"]                    # прокси: адрес из настроек — точно
    assert send(env, s, text="прокси")["ok"]


# ---------- повторное ревью #1245 ----------

def test_second_tab_after_61_seconds_cannot_duplicate_a_send_still_in_flight(env, monkeypatch):
    """P0: мост ждёт до 90 с, а защита от двойной отправки жила 60 с — вторая вкладка отправляла дубль."""
    env.hold[0] = True                                              # мост «думает»: итога ещё нет
    send(env)
    assert env.held and env.ran == []
    import time as t
    real = t.time
    monkeypatch.setattr(store.time, "time", lambda: real() + 61)
    second = send(env)
    assert second["dup"] is True and len(env.drafted) == 1 and len(env.s.panel.approvals.granted) == 1
    monkeypatch.setattr(store.time, "time", lambda: real() + 700)  # зависшая «идёт» дольше 10 минут не блокирует вечно
    assert "dup" not in send(env)


@pytest.mark.parametrize("reply", [{}, None, []])
def test_empty_bridge_reply_is_unknown_not_sent(env, reply):
    """P0: пустой ответ моста — не доказательство отправки."""
    env.bridge.reply = reply
    out = send(env)
    assert state_of(env, out) == "unknown" and "Результат неизвестен" in env.settled[0][2]


@pytest.mark.parametrize("text", ["мост ответил непонятно", "мост не отвечает: [Errno 104]", "TimeoutError: apply",
                                  "CancelledError: ",
                                  "Telegram не вернул id сообщения: итог НЕИЗВЕСТНО — проверьте чат"])
def test_ambiguous_bridge_errors_are_unknown_and_clear_ones_failed(env, text):
    env.bridge.error = M.BridgeError(text)
    assert state_of(env, send(env)) == "unknown"
    env.bridge.error = M.BridgeError("Error: chat not found")
    assert state_of(env, send(env, text="другой")) == "failed"


def test_send_anyway_works_for_the_same_operation_and_only_with_force(env):
    """P1: «Отправить всё равно» с прежним номером операции раньше возвращал старый итог."""
    env.bridge.error = TimeoutError("timed out")
    first = send(env, op="op-" + "g" * 20)
    assert state_of(env, first) == "unknown"
    same = send(env, op="op-" + "g" * 20)                           # тот же номер без force — старый итог, отправки нет
    assert same["dup"] is True and same["state"] == "unknown" and len(env.ran) == 1
    env.bridge.error = None
    again = send(env, op="op-" + "g" * 20, force=True)
    assert again["state"] == "granted" and len(env.ran) == 2 and state_of(env, again) == "sent"
    assert len(env.s.panel.approvals.granted) == 2                  # второе «Да» — этим осознанным нажатием


def test_force_is_per_person_channel_and_text_in_the_screen():
    """P0: ``forceNext`` был общим на экран — «всё равно» у Анны применялось к следующей отправке Борису."""
    js = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/hub.js").read_text(encoding="utf-8")
    assert "forceNext" not in js and "forceKey" in js
    body = js.split("async function sendMsg")[1].split("\nasync function ")[0]
    assert "forceKey && forceKey === key" in body
    assert "sel?.id !== entity" in js.split("async function watchSend")[1].split("\nasync function ")[0]
