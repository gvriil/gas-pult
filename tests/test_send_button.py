"""Кнопка «Отправить» — вариант C «чернильная» (владелец 19.12): круг цвета текста, пустое поле — рамка, без акцента."""

import re
from pathlib import Path

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

INDEX = ((Path(__file__).resolve().parents[1] / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
         + _SIMPLE)


def rule(sel: str) -> str:
    m = re.search(re.escape(sel) + r" \{([^}]*)\}", INDEX)
    assert m, sel
    return m.group(1)


def test_send_is_ink_circle_without_accent():
    body = rule(".tool.send")
    assert "border-radius: 50%" in body and "background: var(--text-primary)" in body and "accent" not in body
    assert "width: 44px" in body and "height: 44px" in body


def test_empty_field_makes_send_a_thin_ring():
    ring = rule(".tool.send.is-empty")
    assert "background: transparent" in ring and "box-shadow: inset" in ring
    assert 'classList.toggle("is-empty", !$("sInput").value.trim())' in INDEX     # не «empty»: .empty занят заглушками
