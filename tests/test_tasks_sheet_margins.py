"""Листы задач: поиск и плашка с боковыми полями, «Подсказать» не наезжает на поле (T532)."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "tasks.js").read_text(encoding="utf-8")


def test_margins():
    assert ".tsk-find { width: calc(100% - 32px)" in JS and ".tsk-jump { display: block; width: calc(100% - 32px)" in JS
    assert ".sheet.tsk > h3 { min-height: 44px; padding-right: 130px;" in JS
