"""Каналы (Telegram, Signal, WhatsApp) — одна карточка на connectcard по данным сервера (messengers.card)."""
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/messengers.js").read_text(encoding="utf-8")


def test_card_replaces_sheet_chain():
    for gone in ("consentSheet", "loginSheet", "qrSheet", "installSheet", "api_id", "api_hash", "consentOk"):
        assert gone not in SRC, gone
    assert 'part("connectcard")' in SRC and "cc.steps(" in SRC and "cc.agreeRow(" in SRC and "cc.human(" in SRC


def test_states_from_server():
    for st in ("unavailable", "needs_server_keys", '"install"', '"connected"'):
        assert st in SRC, st


def test_flows_use_server_addresses():
    for url in ("/api/messengers/consent", "/api/messengers/tg/login", "/api/messengers/tg/code",
                "/api/messengers/tg/password", "/api/messengers/pair", "/api/messengers/link"):
        assert url in SRC, url
    assert "Открыть в Signal" in SRC and "{ svc, phone" in SRC


def test_consent_inline_with_general_consent():
    assert '.agree({ what: "messenger:" + svc' in SRC and "agreeRow(" in SRC


def test_one_main_button():
    assert SRC.count('class="btn cc-main"') + SRC.count('btn cc-main') >= 4 and "btn danger wide" in SRC


def test_whatsapp_qr_first_code_is_fallback():
    wa = SRC[SRC.index('if (svc === "whatsapp" || svc === "maxweb")'):SRC.index("// Signal:")]
    assert wa.index('main("waQr"') < wa.index('id="waAlt"')                    # QR — главный, код — ниже, свёрнут
    assert "<details" in wa and "r.scanned" in wa and "r.linked" in wa and "msg-qr big" in wa
    assert "c.poll" in wa and "c.qr_ttl" in wa and "Код обновится через" in wa
    assert "/api/messengers/link" in wa and "/api/messengers/pair" in wa


def test_disconnect_keeps_history_and_erase_is_separate():
    assert "Вход сотрётся, переписка останется" in SRC and "Вход и входящие сотрутся" not in SRC
    assert "/api/messengers/history-erase" in SRC and "confirm: true" in SRC
    assert "data-erase" in SRC and "s.messages" in SRC                       # число сообщений — из сервера
    assert 'class="btn danger wide" type="button" data-erase' in SRC
    assert 'class="btn ghost wide" type="button" data-off' in SRC


def test_token_channels_vk_max_card():
    blk = SRC[SRC.index('if ((c.inputs || []).join() === "token")'):SRC.index("// Signal:")]
    assert "/api/messengers/token" in blk and "{ svc, token: tok() }" in blk
    assert "c.url" in blk and "cc.steps(how)" in blk and "cc.agreeRow(" in blk and "await consent()" in blk
    assert 'type="password"' in blk or '"password"' in blk                     # токен не светится на экране


def test_maxweb_personal_qr_same_card_as_whatsapp():
    start = SRC.index('if (svc === "whatsapp" || svc === "maxweb")')
    blk = SRC[start:SRC.index('if ((c.inputs || []).join() === "token")')]
    assert "MAX → Устройства → Привязать устройство" in blk and "r.open" in blk and "r.scanned" in blk
    assert 'if (wa) $("waSend")' in blk and "wa ? `<details" in blk  # код — только у WhatsApp
