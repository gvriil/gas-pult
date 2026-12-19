"""Настройки: один порядок на ПК и телефоне; заголовок панели — обычный регистр (решение штаба 19.12)."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "settings.js").read_text()


def test_quick_only_in_connections_group():
    assert JS.count("...quick()") == 1
    assert "...quick(),   // «Подключить почту" in JS
    assert ".setwide .setpane > h3:first-of-type" in JS
