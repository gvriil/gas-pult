"""Напоминание пространства не пропадает молча (GAS-122 PR3b, находка штаба 20.12): панель — канал всегда
(``notices.py``), а если ни Telegram, ни телефон не донесли — в ``napomni`` статус «не доставлено», а не «отправлено».
Режимы хранения: ``GAS_PULT_TEST_STORAGE=json|dual|sqlite``."""

import subprocess
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from gas_pult import access, notices, routes, space_remind
from gas_pult.botparts.monitor import MonitorPart

MSK = ZoneInfo("Europe/Moscow")


def bot(tmp_path, channels, send_ok=True, push_n=0):
    sent, pushed = [], []

    def send(uid, text):
        if not send_ok:
            raise RuntimeError("sendMessage: Bad Request: chat not found")
        sent.append(uid)

    def push(uid, text):
        pushed.append(uid)
        return push_n
    ppl = SimpleNamespace(list=lambda: [{"id": 11, "tenant": "alex", "role": "member"}])
    return SimpleNamespace(people=ppl, channels=lambda uid, kind: channels, send=send, push_one=push,
                           cfg=SimpleNamespace(data=tmp_path),
                           panel_notice=lambda uid, text, ok: notices.add(tmp_path, uid, text, ok)), sent, pushed


@pytest.fixture
def space(monkeypatch):
    monkeypatch.setattr("gas_pult.botparts.monitor.tenants.enabled", lambda *a, **k: True)
    monkeypatch.setattr(space_remind, "collect", lambda slug: [{"id": "a1b2c3", "text": "Напоминание: смета"}])
    marked = []
    monkeypatch.setattr(space_remind, "mark_undelivered", lambda slug, ids: marked.append((slug, ids)) or True)
    return marked


def test_no_channels_at_all_still_shows_in_panel_and_status_is_honest(tmp_path, space):
    b, sent, pushed = bot(tmp_path, set())
    assert MonitorPart.space_remind_tick(b, datetime.now(MSK)) == 1
    assert sent == [] and pushed == []
    items = notices.listing(tmp_path, 11)
    assert len(items) == 1 and items[0]["text"] == "Напоминание: смета" and items[0]["external"] is False
    assert space == [("alex", ["a1b2c3"])]                                  # «не доставлено», а не «отправлено»


def test_telegram_chat_not_found_and_no_devices_is_undelivered(tmp_path, space):
    b, *_ = bot(tmp_path, {"telegram", "push"}, send_ok=False, push_n=0)
    MonitorPart.space_remind_tick(b, datetime.now(MSK))
    assert notices.listing(tmp_path, 11)[0]["external"] is False and space == [("alex", ["a1b2c3"])]


@pytest.mark.parametrize("channels,send_ok,push_n", [({"telegram"}, True, 0), ({"push"}, True, 2),
                                                     ({"telegram", "push"}, False, 1)])
def test_any_external_channel_that_delivers_keeps_sent_status(tmp_path, space, channels, send_ok, push_n):
    b, *_ = bot(tmp_path, channels, send_ok=send_ok, push_n=push_n)
    MonitorPart.space_remind_tick(b, datetime.now(MSK))
    assert notices.listing(tmp_path, 11)[0]["external"] is True and space == []   # панель видит всегда


def test_notices_are_private_seen_and_limited(tmp_path, monkeypatch):
    notices.add(tmp_path, 1, "для первого", False)
    notices.add(tmp_path, 2, "для второго", True)
    assert [x["text"] for x in notices.listing(tmp_path, 2)] == ["для второго"]
    first = notices.listing(tmp_path, 1, unseen=True)
    assert len(first) == 1 and notices.seen(tmp_path, 2, first[0]["id"]) == 0      # чужое не отметить
    assert notices.seen(tmp_path, 1, first[0]["id"]) == 1 and notices.listing(tmp_path, 1, unseen=True) == []
    assert len(notices.listing(tmp_path, 1)) == 1                                  # прочитанное остаётся
    monkeypatch.setattr(notices, "KEEP", 3)
    for i in range(5):
        notices.add(tmp_path, 3, f"n{i}", True)
    assert [x["text"] for x in notices.listing(tmp_path, 3)] == ["n2", "n3", "n4"]
    assert notices.seen(tmp_path, 3) == 3


def test_routes_open_to_everyone_with_an_account():
    assert "/api/notices" in routes.GET and "/api/notices/seen" in routes.POST
    assert {"/api/notices", "/api/notices/seen"} <= access.SPACE_OK
    assert not ({"/api/notices", "/api/notices/seen"} & access.OWNER_ONLY)


def run_napomni(home, *args):
    src = space_remind.source()
    f = home / "napomni.py"
    f.write_text(src, encoding="utf-8")
    return subprocess.run([sys.executable, "-I", str(f), *args], capture_output=True, text=True, timeout=30,
                          env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TZ": "Europe/Moscow"})


def test_napomni_shows_not_delivered_instead_of_sent(tmp_path):
    soon = (datetime.now(MSK) + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    r = run_napomni(tmp_path, "Позвонить", "--at", soon, "--tz", "Europe/Moscow")
    assert r.returncode == 0, r.stderr
    tid = r.stdout.rsplit("id ", 1)[1].strip()
    version = run_napomni(tmp_path, "version").stdout
    assert space_remind.VERSION >= 2 and f'"v": {space_remind.VERSION}' in version
    assert "не доставлено" not in run_napomni(tmp_path, "list").stdout
    out = run_napomni(tmp_path, "undelivered", tid)
    assert out.returncode == 0 and '"ok": true' in out.stdout
    assert "не доставлено" in run_napomni(tmp_path, "list").stdout
