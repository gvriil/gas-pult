"""На ПК с боковой панелью кнопка «Настройки» в шапке скрыта — остаётся одна (обзор 19.12)."""
from pathlib import Path

CORE = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text()


def test_header_settings_hidden_with_nav():
    assert "body.split.has-nav:not(.focus) #settingsBtn { display: none; }" in CORE
