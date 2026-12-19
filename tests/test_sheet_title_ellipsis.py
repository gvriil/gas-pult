"""Длинный заголовок листа — одна строка с многоточием."""
from pathlib import Path

CORE = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text()


def test_ellipsis():
    rule = CORE.split(".sheet.hp > h3:first-of-type, .sheet.hp > .sback + h3 {", 1)[1].split("}", 1)[0]
    assert "text-overflow: ellipsis" in rule and "white-space: nowrap" in rule
