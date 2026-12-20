"""Почта — карточка на connectcard по адресам /api/mailbox* (mailsetup.py)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "src/gas_pult/web/js"
SRC = (ROOT / "mailbox.js").read_text(encoding="utf-8")


def test_card_on_connectcard():
    assert 'part("connectcard")' in SRC and "cc.steps(" in SRC and "cc.agreeRow(" in SRC and "cc.human(" in SRC


def test_server_addresses_and_two_steps():
    for url in ("/api/mailbox", "/api/mailbox/detect", "/api/mailbox/connect", "/api/mailbox/recheck",
                "/api/mailbox/revoke"):
        assert url in SRC, url
    assert "pw_url" in SRC and "det.manual" in SRC and "det.oauth" in SRC


def test_receive_and_send_shown_separately_and_consent_inline():
    assert 'line("Получение"' in SRC and 'line("Отправка"' in SRC
    assert '.agree({ what: "connector:mail"' in SRC and "btn cc-main" in SRC


def test_mail_card_opens_it_for_owner_only():
    conn = (ROOT / "connections.js").read_text(encoding="utf-8")
    assert 'id === "mail" && meta?.role === "owner" && !FOCUS && !meta?.space' in conn
    assert 'part("mailbox")' in conn
