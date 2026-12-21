"""Телефон: «Настройки» и «Пользователи» — в «⋯» чата (отзыв 21.12: «с телефона нет настроек и пользователей»)."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "sheets.js").read_text(encoding="utf-8")


def test_menu_has_settings_and_users_on_phone():
    assert 'label: "Настройки", icon: "settings"' in JS and "!FOCUS && !split()" in JS
    line = next(x for x in JS.splitlines() if 'label: "Пользователи"' in x)
    assert "isBoss()" in line and "peopleSheet()" in line
