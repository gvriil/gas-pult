"""«Мессенджер» в пространстве (владелец 28.12): люди, группы, отправка кнопкой; подпись модели после смены; код
подтверждения гостю без Telegram."""
import time
from types import SimpleNamespace

import pytest
from test_space_channels import ch  # noqa: F401
from test_space_isolation import cookie_of, iso, request  # noqa: F401
from test_tenant_testers import OWNER, TESTER, call, world  # noqa: F401

from gas_pult import messengers as M
from gas_pult import webauth
from gas_pult.hub import feed
from gas_pult.panel.sessions import SessionsPart

GROUP = {"svc": "whatsapp", "chat": "9@g.us"}


@pytest.fixture
def hub(ch, monkeypatch):  # noqa: F811
    feed._chats.clear()
    monkeypatch.setattr(M, "running", lambda svc: svc == "whatsapp")
    return ch


def send(w, op="op-" + "a" * 20, **b):
    return request(w, "POST", "/api/hub/send", {"text": "Всем привет", "op": op, **GROUP, **b}, cookie_of(w))


def state(w, op="op-" + "a" * 20, want="sent"):
    for _ in range(60):
        r = call(w, "/api/hub/send/state?op=" + op)[1]
        if r["state"] == want:
            return r
        time.sleep(0.05)
    raise AssertionError(r)


def test_space_sees_people_and_groups_by_name(hub):
    code, d = request(hub, "GET", "/api/hub", {}, cookie_of(hub))
    assert code == 200, d
    got = {c["chat"]: (c["kind"], c["title"]) for c in d["unlinked"]}
    assert got["9@g.us"] == ("group", "Стройка") and got["7@s.whatsapp.net"] == ("user", "Анна")
    assert (hub["p"].cfg.data / "space-channels/demo/messengers/hub.sqlite3").is_file()      # своя база


def test_write_to_group_by_button_once(hub):
    code, r = send(hub)
    assert code == 200 and r["to"] == "группа: Стройка", r
    state(hub)
    assert send(hub)[1]["dup"] is True                                     # двойное нажатие — без второй отправки
    time.sleep(0.2)
    assert hub["sent"] == [{"chat": "9@g.us", "text": "Всем привет"}]


def test_unknown_chat_and_agent_cannot_send(hub):
    assert send(hub, chat="111@g.us")[0] == 404 and not hub.get("sent")
    from test_space_channels import TOK
    code, _ = request(hub, "POST", "/api/hub/send", {"text": "x", "op": "op-" + "b" * 20, **GROUP},
                      {"X-GP-Space-Token": TOK})
    assert code == 401 and not hub.get("sent")
    code, _ = request(hub, "POST", "/api/hub/send", {"text": "x", "op": "op-" + "c" * 20, **GROUP},
                      {"Authorization": "Bearer " + hub["tok_mine"]["token"]})
    assert code in (401, 403, 404) and not hub.get("sent")


def test_closed_space_has_no_messenger(iso):  # noqa: F811
    for p in ("/api/hub", "/api/hub/matches", "/api/hub/feed"):
        assert request(iso, "GET", p, {}, cookie_of(iso))[0] == 403, p
    assert request(iso, "POST", "/api/hub/send", {"text": "x", **GROUP}, cookie_of(iso))[0] == 403


def test_pult_people_are_not_linkable_from_space(hub):
    assert request(hub, "POST", "/api/hub/user", {"act": "link", "id": "e-1", "uid": str(OWNER)},
                   cookie_of(hub))[0] == 403


# ---------- подпись модели после смены ----------
def shown(answered, snap=None, screen="", asked="haiku"):
    part = SimpleNamespace(model_of=lambda *a: "Sonnet 5.6")
    w = {"path": "/p", "harness": "claude", "profile": "claude", "asked": asked, "born": 1000}
    return SessionsPart.shown_model(part, w, {}, snap, screen, "r", None, "s", answered)


def test_switched_model_is_shown_before_first_answer():
    assert shown(900) == "Haiku"                                           # последний ответ — до перезапуска окна
    assert shown(900, asked="claude-opus-5-6") == "Opus 5.6"
    assert shown(900, {"model": "Sonnet 5.6", "at": 950}) == "Haiku"       # снимок строки статуса тоже старый
    assert shown(1100) == "Sonnet 5.6"                                     # уже ответила — верим журналу
    assert shown(900, {"model": "Opus 5.6", "at": 1100}) == "Opus 5.6"     # свежий снимок важнее
    assert shown(900, asked="") == "Sonnet 5.6"


# ---------- код подтверждения: гость без Telegram ----------
def test_guest_code_goes_to_owner_who_confirms_with_one_tap(world, monkeypatch):  # noqa: F811
    p, sent = world["p"], []
    guest = -1539800000000001
    p.people.add(guest, "member", "Гость Пробный", tenant="demo")
    monkeypatch.setattr(p.pult, "api", lambda m, **k: sent.append((m, k)) or {"message_id": 5})
    tok = p.auth.issue(guest)
    assert p.auth.needs_confirm(tok)
    r = p.confirm_start(tok, guest, "1.2.3.4", "Mozilla")
    assert r["via"] == "owner" and "bot" not in r and "chat" not in r
    msgs = [k for m, k in sent if m == "sendMessage"]
    assert [k["chat_id"] for k in msgs] == [OWNER] and "Гость Пробный" in msgs[0]["text"]
    assert not p.tg_confirm.approve(r["id"], TESTER, [OWNER]) and p.auth.needs_confirm(tok)      # чужой — нет
    r = p.confirm_start(tok, guest, "1.2.3.4", "Mozilla")
    assert p.tg_confirm.approve(r["id"], OWNER, [OWNER]) and not p.auth.needs_confirm(tok)


def test_person_with_telegram_is_still_confirmed_only_by_himself(tmp_path):
    a = webauth.Auth(tmp_path / "s.json")
    t, tok = webauth.TgConfirm(a), a.issue(77)
    t.offer("r1", tok, 77)
    assert not t.approve("r1", 1, [1])


def test_space_person_reaches_confirm_routes(world):  # noqa: F811
    code, d = call(world, "/api/confirm/check", {})
    assert code == 200 and "ok" in d
