"""«Мессенджер», прямая отправка по кнопке человека (T592, шаг 3): нажатие в панели — единственный путь; агент так
отправить не может. Данные выдуманные, текстов переписки в проверках нет."""

import re
import threading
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


def human(tmp_path, via="browser", uid=None, own_origin=True):
    audits = []

    def same_origin():
        if not own_origin:
            raise ValueError("запрос не со страницы панели")
    s = types.SimpleNamespace(
        panel=types.SimpleNamespace(cfg=types.SimpleNamespace(data=tmp_path, hub=True), approvals=Approvals()),
        person=lambda: uid, via=lambda: via, same_origin=same_origin,
        audit=lambda ev, mid="", **kw: audits.append((ev, mid, kw)))
    s.audits = audits
    return s


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("GAS_MSG_DIR", raising=False)
    monkeypatch.setattr(M, "shared_root", lambda: tmp_path / "msg", raising=False)
    drafted, ran = [], []
    monkeypatch.setattr(inbox, "reply",
                        lambda row, text: drafted.append((row, text)) or {"id": "d" + str(len(drafted))})
    monkeypatch.setattr(drafts, "peek", lambda slug, svc, pid: {"digest": "dg-" + pid, "action": "send"})
    monkeypatch.setattr(inbox, "run_own", lambda svc, pid: ran.append((svc, pid)))
    s = human(tmp_path)
    ent = routes.hub_entity(s, {"kind": "human", "name": "Анна"})
    ch = routes.hub_channel(s, {"act": "add", "id": ent["id"], "svc": "whatsapp", "chat": "1@s.whatsapp.net",
                                "confirmed": True})
    return types.SimpleNamespace(tmp=tmp_path, s=s, ent=ent, ch=ch, drafted=drafted, ran=ran)


def send(e, s=None, **kw):
    body = {"id": e.ent["id"], "cid": e.ch["id"], "text": "Привет", **kw}
    return routes.hub_send(s or e.s, body)


def join_threads():
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon:
            t.join(2)


# ---------- человек нажал кнопку: одно «Да», одно выполнение ----------

def test_click_grants_one_approval_for_exactly_this_draft_and_runs_it_once(env):
    out = send(env)
    join_threads()
    assert out == {"ok": True, "id": "d1", "svc": "whatsapp", "to": "Анна"}
    assert env.s.panel.approvals.granted == [("", "whatsapp", "d1", "dg-d1")]
    assert env.ran == [("whatsapp", "d1")]
    assert env.drafted == [({"svc": "whatsapp", "chat": "1@s.whatsapp.net", "from": "Анна"}, "Привет")]
    assert (env.tmp / "inbox_drafts.json").is_file()                 # выполнит панель: у такого черновика нет агента


def test_journal_and_audit_keep_no_text(env):
    send(env, text="секретный текст сообщения")
    join_threads()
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
    assert users == ["routes/bridge.py", "routes/hub.py", "routes/integrations.py"]
    for f in users:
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
        send(env, cid=mail["id"])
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
