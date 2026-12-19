"""Экран входа: кнопки 44 px и 14/500 (владелец 19.12: «везде»); цвета «Лагода-скина» сохранены; тема — значок."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
JS = (WEB / "js" / "loginlook.js").read_text(encoding="utf-8")


def test_login_buttons_44_and_500():
    btn = JS.split("body.lg-look #login .btn {", 1)[1].split("}", 1)[0]
    assert "min-height: 44px" in btn and "font: 500 14px" in btn and "min-height: 52px" not in btn
    assert "var(--lg-accent)" in btn                                           # цвета «Лагода-скина» на месте


def test_theme_button_is_icon_role():
    assert 'tb.className = "icon-btn lg-theme"' in JS
