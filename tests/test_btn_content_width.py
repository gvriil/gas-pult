"""Кнопки — по содержимому, не во всю ширину; «гигантской» .btn.wide 48 px / 600 и старой системы классов нет."""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "css" / "components.css").read_text(encoding="utf-8")


def test_base_btn_is_by_content():
    base = re.search(r"(?m)^\s*\.btn \{([^}]*)\}", INDEX).group(1)
    assert "display: inline-flex" in base and "width: auto" in base and not re.search(r"(?<!max-)width: 100%", base)


def test_no_giant_wide_and_no_old_system():
    assert ".btn.wide { width: 100%" not in INDEX and "min-height: 48px; margin: 6px 0 4px" not in INDEX
    for old in (".btn-filled", ".btn-outlined", ".btn-tonal", ".btn-text", ".btn-danger"):
        assert old not in CSS, old
    row2 = re.search(r"\.sheet \.row2 \.btn \{([^}]*)\}", INDEX).group(1)
    assert "flex: 0 0 auto" in row2 and "min-height: 0" not in row2 and "font-size" not in row2
