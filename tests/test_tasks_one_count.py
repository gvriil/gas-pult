"""Задачи: без «не решено N» и чисел у «Поручений»; «Проверка» — под «Подробнее» (обзор 19.12, C, D)."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "tasks.js").read_text()


def test_tasks_panel():
    assert "не решено" not in JS and "красных" not in JS
    assert "<details class=\"n\"><summary>Подробнее</summary>Проверка:" in JS
