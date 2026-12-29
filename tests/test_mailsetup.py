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


# ---------- свой домен: выбор поставщика (28.12) ----------
@pytest.mark.parametrize("mx,want", [("aspmx.l.google.com", "gmail"), ("mx.yandex.net", "yandex"),
                                     ("emx.mail.ru", "mailru"),
                                     ("firma-ru.mail.protection.outlook.com", "outlook"), ("mx1.beget.com", "beget"),
                                     ("mx.evil-google.com.example.org", ""), ("notmail.ru", "")])
def test_own_domain_asks_provider_and_marks_it_by_mx(monkeypatch, mx, want):
    monkeypatch.setattr(ms, "mx_hosts", lambda dom, timeout=3.0: [mx])
    d = ms.detect("boss@firma.example")
    assert d["ask"] is True and d["guess"] == want and "yandex" in [c["id"] for c in d["choices"]]


def test_picked_provider_needs_no_servers():
    d = ms.detect("boss@firma.example", service="yandex")
    assert (d["imap"], d["smtp"], d["manual"]) == ("imap.yandex.ru", "smtp.yandex.ru", False) and d["pw_url"]
    assert ms.detect("boss@firma.example", service="outlook")["oauth"] is True
    assert ms.detect("boss@firma.example", service="beget")["plain"] is True
    assert ms.detect("a@gmail.com", service="yandex")["service"] == "gmail"        # известный адрес важнее отметки


def test_connect_uses_picked_provider(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(ms, "check_receive", lambda c: seen.append(c) or {"ok": True, "inbox": 1})
    monkeypatch.setattr(ms, "check_send", lambda c: {"ok": True})
    r = ms.connect("boss@firma.example", "pw", kdir=tmp_path, service="mailru")
    assert r["state"] == "connected" and seen[0]["imap"] == "imap.mail.ru" and seen[0]["user"] == "boss@firma.example"


def test_other_still_finds_servers_or_asks_for_them(monkeypatch):
    monkeypatch.setattr(ms, "_open", lambda h, p: False)
    assert ms.detect("boss@firma.example", service="other")["manual"] is True


def test_mx_answer_is_parsed(monkeypatch):
    class S:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def settimeout(self, t): pass
        def connect(self, a): pass
        def send(self, b): self.q = b
        def recv(self, n):
            q = self.q

            def rec(pref, name):
                size = (len(name) + 2).to_bytes(2)
                return b"\xc0\x0c\0\x0f\0\1\0\0\0\1" + size + pref.to_bytes(2) + name
            return (q[:2] + b"\x81\x80\0\1\0\2\0\0\0\0" + q[12:] + rec(20, b"\3mx2\xc0\x0c")
                    + rec(10, b"\2mx\6yandex\3net\0"))
    monkeypatch.setattr(ms.socket, "socket", S)
    assert ms.mx_hosts("firma.example") == ["mx.yandex.net", "mx2.firma.example"]
