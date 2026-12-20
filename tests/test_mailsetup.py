"""Почта за 1–2 шага (#987): автоопределение, раздельная проверка приёма/отправки, ящик 0600, пароль не в ответах."""

import json
import os
import stat

import pytest

from gas_pult import mailsetup as ms


@pytest.fixture(autouse=True)
def keys(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_MAIL_KEY_DIR", str(tmp_path / "keys"))
    return tmp_path / "keys"


def test_known_services_are_detected_without_network():
    cases = (("a@gmail.com", "gmail", 465), ("a@yandex.ru", "yandex", 465), ("a@bk.ru", "mailru", 465),
             ("a@icloud.com", "icloud", 587), ("a@yahoo.com", "yahoo", 465), ("a@outlook.com", "outlook", 587))
    for addr, svc, smtp_port in cases:
        d = ms.detect(addr, probe=False)
        assert d["service"] == svc and d["smtp_port"] == smtp_port and not d["manual"], addr
    assert ms.detect("a@outlook.com", probe=False)["oauth"] is True
    assert ms.detect("a@icloud.com", probe=False)["starttls"] is True
    assert ms.detect("a@gmail.com", probe=False)["pw_url"].startswith("https://")


def test_own_domain_falls_back_to_manual_and_bad_address_rejected():
    d = ms.detect("boss@no-such-host.invalid", probe=False)
    assert d["service"] == "custom" and d["manual"] is True
    with pytest.raises(ValueError):
        ms.detect("не адрес")


def test_connect_checks_receive_and_send_separately_and_saves_0600(monkeypatch, keys):
    monkeypatch.setattr(ms, "check_receive", lambda cfg: {"ok": True, "inbox": 7})
    monkeypatch.setattr(ms, "check_send", lambda cfg: {"ok": False, "why": "SMTP не принял пароль приложения"})
    r = ms.connect("Anna@Gmail.com", "secretpass1234", check=True)
    assert r["state"] == "connected" and r["receive"]["ok"] and not r["send"]["ok"]   # приём и отправка отдельно
    assert "secretpass1234" not in json.dumps(r)
    f = keys / f"mail-{r['box']}.json"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600 and json.loads(f.read_text())["host"] == "imap.gmail.com"
    b = ms.boxes()[0]
    assert b["who"] == "an***@gmail.com" and b["last_sync"] > 0 and b["send"] is False and "app_password" not in b
    assert ms.revoke(r["box"])["ok"] and ms.boxes() == []


def test_failed_login_saves_nothing_and_outlook_needs_oauth(monkeypatch, keys):
    monkeypatch.setattr(ms, "check_receive", lambda cfg: {"ok": False, "why": "вход не удался"})
    monkeypatch.setattr(ms, "check_send", lambda cfg: {"ok": False, "why": "x"})
    assert ms.connect("a@yandex.ru", "pw")["state"] == "error" and not list(keys.glob("mail-*"))
    assert ms.connect("a@outlook.com", "pw")["state"] == "oauth"
    with pytest.raises(ValueError, match="пароль приложения"):
        ms.connect("a@gmail.com", "")


def test_recheck_keeps_last_good_time_on_failure(monkeypatch, keys):
    monkeypatch.setattr(ms, "check_receive", lambda cfg: {"ok": True, "inbox": 1})
    monkeypatch.setattr(ms, "check_send", lambda cfg: {"ok": True})
    box = ms.connect("a@mail.ru", "pw")["box"]
    at = ms.boxes()[0]["last_sync"]
    monkeypatch.setattr(ms, "check_receive", lambda cfg: {"ok": False, "why": "сеть"})
    r = ms.recheck(box)
    assert r["state"] == "error" and ms.boxes()[0]["last_sync"] == at and ms.boxes()[0]["state"] == "error"
