"""T327: личные каналы у каждого человека свои — участник A не видит B и владельца, владелец не видит чужого;
наблюдатель, пространство — закрыто. Папки: <данные>/people/<uid>/{messengers,mailbox} (0700)."""

import stat

from test_tenant_testers import MEMBER, OWNER, TESTER, call, world  # noqa: F401

from gas_pult import mailsetup
from gas_pult import messengers as M

B, VIEWER = 7110, 7111


def _people(w):
    p = w["p"]
    p.people.add(B, "member", "Борис")
    p.people.add(VIEWER, "viewer", "Наблюдатель")
    for uid in (B, VIEWER):
        p.people.accept(uid)
        p.people.set_country(uid, chosen="NL")
        w["tok"][uid] = p.auth.issue(uid)


def _mailbox(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_MAIL_KEY_DIR", str(tmp_path / "owner-mail"))                # ящики владельца — не боевые
    monkeypatch.setattr(mailsetup, "check_receive", lambda cfg: {"ok": True, "inbox": 1})
    monkeypatch.setattr(mailsetup, "check_send", lambda cfg: {"ok": True})


def test_member_mailbox_is_his_own_folder_and_hidden_from_others(world, monkeypatch, tmp_path):  # noqa: F811
    _people(world)
    _mailbox(monkeypatch, tmp_path)
    w, data = world, world["p"].cfg.data
    assert call(w, "/api/consent", {"what": "connector:mail", "accepted": True}, MEMBER)[0] == 200
    code, r = call(w, "/api/mailbox/connect", {"email": "anna@gmail.com", "password": "p" * 16}, MEMBER)
    assert code == 200 and r["state"] == "connected", r
    box = data / "people" / str(MEMBER) / "mailbox"
    assert stat.S_IMODE(box.stat().st_mode) == 0o700 and list(box.glob("mail-*.json"))
    assert call(w, "/api/mailbox", None, MEMBER)[1]["boxes"][0]["who"] == "an***@gmail.com"
    assert call(w, "/api/mailbox", None, B)[1]["boxes"] == []                       # другой участник — пусто
    assert call(w, "/api/mailbox", None, OWNER)[1]["boxes"] == []                   # владелец чужой ящик не видит
    name = call(w, "/api/mailbox", None, MEMBER)[1]["boxes"][0]["box"]
    assert call(w, "/api/mailbox/revoke", {"box": name}, B)[0] in (200, 400, 404)  # чужой revoke ничего не стёрет
    assert list(box.glob("mail-*.json"))
    assert not list((data / "people" / str(B) / "mailbox").glob("mail-*.json"))


def test_member_messengers_state_is_per_person(world):  # noqa: F811
    _people(world)
    w, data = world, world["p"].cfg.data
    assert call(w, "/api/consent", {"what": "messenger:whatsapp", "accepted": True}, MEMBER)[0] == 200
    assert call(w, "/api/messengers/consent", {"svc": "whatsapp", "accepted": True}, MEMBER)[1]["consented"] is True
    own = data / "people" / str(MEMBER) / "messengers" / "whatsapp" / "consent.json"
    assert own.is_file() and stat.S_IMODE(own.stat().st_mode) == 0o600

    def consented(who):
        sv = call(w, "/api/messengers", None, who)[1]["services"]
        return next(s for s in sv if s["id"] == "whatsapp")["consented"]
    assert consented(MEMBER) is True and consented(B) is False and consented(OWNER) is False
    assert not (data / "messengers" / "whatsapp" / "consent.json").exists()         # папка владельца не тронута


def test_inbox_reads_only_own_folder_and_member_reply_is_deferred(world, monkeypatch):  # noqa: F811
    _people(world)
    w, data = world, world["p"].cfg.data
    mine = data / "people" / str(MEMBER) / "messengers" / "whatsapp"
    mine.mkdir(parents=True, mode=0o700)
    line = '{"id":"A","chat":"1@s.whatsapp.net","from":"Анна","ts":1800000000,"text":"тайна А"}\n'
    M.write_private(mine / "inbox.jsonl", line)
    assert call(w, "/api/inbox", None, MEMBER)[0] == 200
    mem = call(w, "/api/inbox", None, MEMBER)[1]
    assert mem is not None and "тайна А" not in str(call(w, "/api/inbox", None, B)[1])     # B и владелец — без чужого
    assert "тайна А" not in str(call(w, "/api/inbox", None, OWNER)[1])
    code, _ = call(w, "/api/inbox/reply", {"id": "whatsapp:x:y", "text": "привет"}, MEMBER)
    assert code in (400, 404)                                                       # ответ у участника — позже


def test_viewer_space_and_focus_are_closed(world):  # noqa: F811
    _people(world)
    w = world
    for path in ("/api/messengers", "/api/mailbox", "/api/inbox"):
        assert call(w, path, None, VIEWER)[0] == 403, path                           # наблюдатель
        assert call(w, path, None, TESTER)[0] == 403, path                           # тестировщик пространства
