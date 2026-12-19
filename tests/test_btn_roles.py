"""Прежняя .btn — единые роли DESIGN.md: радиус 8 px, высота 44 (.sm — 36), вторичная нейтральная, не акцентная."""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "css" / "components.css").read_text(encoding="utf-8")


def block(sel: str, text: str = INDEX) -> str:
    m = re.search(r"(?m)^\s*" + re.escape(sel) + r" \{([^}]*)\}", text)
    assert m, sel
    return m.group(1)


def test_btn_size_radius_and_weight():
    base = block(".btn")
    assert "var(--radius-sm)" in base and "min-height: 44px" in base and "font-weight: 500" in base
    assert "min-height: 36px" in block(".btn.sm")


def test_secondary_is_neutral_and_states_defined():
    assert "var(--text-primary)" in block(".btn.ghost") and "accent" not in block(".btn.ghost")
    assert ".btn:active:not(:disabled)" in CSS and ".btn:disabled" in CSS and ".btn:focus-visible" in CSS
