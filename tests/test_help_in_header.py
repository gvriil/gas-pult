"""«Подсказать» — справа в шапке в чате; в меню чата его нет."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_help_in_header_not_in_menu():
    core = (WEB / "index.html").read_text()
    assert "in-chat:not(.split):not(.focus) #helpBtn" not in core
    assert "in-chat.split:not(.focus) #helpBtn" not in core
    assert 'label: "Подсказать", icon: "help"' not in (WEB / "js" / "sheets.js").read_text()
