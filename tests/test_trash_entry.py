"""«Корзина чатов» — в «⋯» чата и в палитре; ключевые слова; подсказка ведёт на существующий пункт."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_trash_entry():
    core = (WEB / "index.html").read_text()
    assert 'label: "Корзина чатов", icon: "trash", kw: "корзина удалённые' in core
    assert 'label: "Корзина чатов", icon: "trash", sub: "удалённые чаты' in (WEB / "js" / "sheets.js").read_text()
    assert "«⋯» → «Корзина чатов»" in (WEB / "js" / "chatdel.js").read_text()
