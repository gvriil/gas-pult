"""Карточка задачи: нет матрицы Эйзенхауэра, одна отметка «Срочно» (T511)."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "tasks.js").read_text(encoding="utf-8")


def test_toggle_instead_of_matrix():
    assert "Срочность и важность" not in JS and "function taskQ(" not in JS and "Q_SHORT" not in JS
    assert "Отметить «Срочно»" in JS and "{ urgent: true }" in JS and "{ urgent: false }" in JS
