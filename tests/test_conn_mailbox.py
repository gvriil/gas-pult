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
    assert 'line(tr("Получение"' in SRC and 'line(tr("Отправка"' in SRC
    assert '.agree({ what: "connector:mail"' in SRC and "btn cc-main" in SRC


def test_mail_card_opens_it_for_own_channels_only():
    conn = (ROOT / "connections.js").read_text(encoding="utf-8")
    assert 'id === "mail" && CHAN()' in conn
    assert 'part("mailbox")' in conn


def test_form_is_not_redrawn_while_typing():
    """28.12: при наборе поля появлялись и пропадали, пароль стирался. Свой домен — только по «Далее»; тот же сервис —
    без перерисовки; ответ на прежний адрес отбрасывается."""
    assert 'id="mbNext"' in SRC and "detect(false)" in SRC and "detect(true)" in SRC
    assert "if (det && domOf(mail) === detFor && !service) return;" in SRC and "if (my !== seq" in SRC
    assert '!asked && (got.service === "custom"' in SRC


def test_working_mailbox_is_not_shown_as_broken():
    """Список ящиков отдаёт receive/send как true/false, а экран ждал {ok} — исправный ящик был «не работает»."""
    assert "r === true || r?.ok === true" in SRC and "r != null ?" in SRC
    assert '"name@company.ru", "", "email")' in SRC             # браузер подсказывает свой адрес (шаг 2, T622)


def test_space_catalog_opens_space_form():
    html = (ROOT.parent / "index.html").read_text(encoding="utf-8")
    assert "if (p) return presetOpen(" in html and 'part("spacemcp").then((m) => m.open("", p.id))' in html
