"""Ответ участника на письмо из «Входящих» (T466): черновик у него, «Да» его, письмо — только с его ящика."""
import json

import pytest

from gas_pult import member_reply as MR
from gas_pult import messengers as M
from gas_pult.connectors import _core, mail_mcp

ROW = {"id": "mail:a:1", "svc": "mail", "chat": "main:7", "addr": "client@example.org", "from": "Клиент"}


def _mailbox(data, uid, user):
    with M.person(data, uid):
        from gas_pult import mailsetup
        d = mailsetup.key_dir()
        (d / "mail-main.json").write_text(json.dumps({"host": "imap.example.org", "user": user, "app_password": "x"}))
        (d / "mail-main.json").chmod(0o600)


@pytest.fixture
def env(tmp_path, monkeypatch):
    for uid, user in ((11, "ann@example.org"), (22, "bob@example.org")):
        _mailbox(tmp_path, uid, user)
    monkeypatch.setattr(mail_mcp, "get_message",
                        lambda a: {"subject": "Смета", "message_id": "<m1@x>", "from": "Клиент", "text": "…",
                                   "date": ""})
    sent = []
    monkeypatch.setattr(mail_mcp, "_send", lambda box, msg: sent.append((box, msg["From"], msg["To"], msg["Subject"])))
    return tmp_path, sent


def test_draft_is_private_and_goes_only_from_own_box(env):
    data, sent = env
    with M.person(data, 11):
        d = MR.create(ROW, "Принято, пришлю завтра")
        assert d["to"] == ["client@example.org"] and d["subject"] == "Re: Смета" and sent == []
        assert [x["id"] for x in MR.listing()] == [d["id"]]
    with M.person(data, 22):                             # другой участник: чужого черновика нет ни в списке, ни по id
        assert MR.listing() == []
        with pytest.raises(LookupError):
            MR.yes(d["id"])
        with pytest.raises(LookupError):
            MR.no(d["id"])
    with M.person(data, 11):
        assert MR.yes(d["id"])["state"] == "sent"
    assert sent == [("main", "ann@example.org", "client@example.org", "Re: Смета")]


def test_owner_cannot_use_member_path_and_has_no_access_to_drafts(env):
    data, _ = env
    with pytest.raises(ValueError):
        MR.create(ROW, "текст")                          # владелец: person_base() is None
    with M.person(data, 11):
        MR.create(ROW, "секретный текст участника")
    assert "секретный текст" not in json.dumps(M.read_json(data / MR.FILE, {}))      # у владельца такого файла нет
    with pytest.raises(ValueError):
        MR.listing()


def test_foreign_box_is_unreachable(env, tmp_path):
    data, _ = env
    owner_dir = tmp_path / "owner-keys"
    owner_dir.mkdir()
    (owner_dir / "mail-boss.json").write_text(json.dumps({"host": "imap.example.org", "user": "boss@example.org",
                                                          "app_password": "x"}))
    with M.person(data, 11), pytest.raises(ValueError):
        MR.create({**ROW, "chat": "boss:7"}, "текст")


def test_double_yes_sends_once(env):
    data, sent = env
    with M.person(data, 11):
        d = MR.create(ROW, "Текст")
        MR.yes(d["id"])
        r = MR.yes(d["id"])
    assert r["again"] is True and len(sent) == 1


def test_smtp_failure_keeps_text_and_allows_retry(env, monkeypatch):
    data, sent = env

    def boom(box, msg):
        raise _core.ToolError("ящик «main»: письмо не ушло: нет связи с почтовым сервером")
    monkeypatch.setattr(mail_mcp, "_send", boom)
    with M.person(data, 11):
        d = MR.create(ROW, "Важный текст")
        r = MR.yes(d["id"])
        assert r["ok"] is False and "не ушло" in r["error"]
        item = MR.listing()[0]
        assert item["state"] == "failed" and item["text"] == "Важный текст"
        monkeypatch.setattr(mail_mcp, "_send", lambda box, msg: sent.append(box))
        assert MR.yes(d["id"])["state"] == "sent" and len(sent) == 1


def test_text_cannot_change_after_create(env):
    data, sent = env
    with M.person(data, 11):
        d = MR.create(ROW, "Один")
        f = M.person_base() / MR.FILE
        raw = json.loads(f.read_text())
        raw[d["id"]]["params"]["body"] = "Другой"       # подмена на диске
        f.write_text(json.dumps(raw))
        with pytest.raises(ValueError):
            MR.yes(d["id"])
    assert sent == []


def test_rejected_cannot_be_sent_and_messengers_are_refused(env):
    data, sent = env
    with M.person(data, 11):
        d = MR.create(ROW, "Текст")
        MR.no(d["id"])
        with pytest.raises(ValueError):
            MR.yes(d["id"])
        with pytest.raises(ValueError):
            MR.create({**ROW, "svc": "whatsapp"}, "привет")
        with pytest.raises(ValueError):
            MR.create({**ROW, "addr": ""}, "текст")
    assert sent == []


def test_wiring_and_access():
    from pathlib import Path

    from gas_pult import access
    for p in ("/api/inbox/replies", "/api/inbox/reply/yes", "/api/inbox/reply/no"):
        assert p in access.MEMBER_ONLY and p not in access.OWNER_ONLY
    r = (Path(__file__).resolve().parent.parent / "src/gas_pult/routes/inbox.py").read_text(encoding="utf-8")
    assert "member_reply.create(" in r and "self.same_origin()" in r
