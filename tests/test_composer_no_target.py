"""Подпись сессии в поле ввода не показывается (дублирует шапку), кроме фокус-ссылки."""
from pathlib import Path

CORE = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text()


def test_target_hidden_except_focus():
    assert "body:not(.focus) #target { display: none; }" in CORE
