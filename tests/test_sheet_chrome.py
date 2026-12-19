"""Хром листов (аудит 19.12): «Закрыть», «Назад», «Подсказать», «Отменить» в тостах — без больших размеров."""

import re
from pathlib import Path

INDEX = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def rule(sel: str) -> str:
    return re.search(r"(?m)^\s*" + re.escape(sel) + r" \{([^}]*)\}", INDEX).group(1)


def test_close_back_hint_are_role_sized():
    cancel = rule(".sheet .cancel")
    assert "min-height: 44px" in cancel and "font-weight: 500" in cancel and "14px" in cancel
    assert "min-height: 44px" in rule(".sheet.help .cancel") and "48px" not in rule(".sheet.help .cancel")
    assert "var(--accent-primary)" not in rule(".sheet .sback") and "font-weight: 500" in rule(".sheet .sback")
    assert "font-weight: 500" in rule(".hpill") and "font-weight: 600" not in rule(".hpill")


def test_toast_actions_and_home_bar():
    assert "font-weight: 700" not in rule(".toast-undo") and "font-weight: 700" not in rule(".toast.undo button")
    assert ".homebar:not([hidden]) { display: flex; justify-content: center; }" in INDEX
