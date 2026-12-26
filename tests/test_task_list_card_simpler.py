"""Карточка задачи в списке — без вида, «в работе» и «кто» (T579)."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "tasks.js").read_text(encoding="utf-8")


def test_list_card_meta():
    card = JS.split("function card(t) {", 1)[1].split("return `<div class=\"tsk-c", 1)[0]
    assert "KIND_T" not in card and "t.who" not in card and '"в работе", "in progress"' not in card
    assert 'ждёт вас' in card and "t.overdue" in card
    assert 'tr("ответственный: ", "owner: ") + t.who' in JS
