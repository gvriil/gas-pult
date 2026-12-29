"""Задачи, карточка решения, пользователи — общие классы кнопок (аудит 10.2, 10.3, 10.7)."""
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js"


def test_shared_classes():
    assert 'class="btn quiet sm tsk-due"' in (JS / "tasks.js").read_text()
    dec = (JS / "decision.js").read_text()
    assert 'class="btn${yn === 0 ? "" : " ghost"}" data-a="yes"' in dec and ".dc .acts .yes" not in dec
    us = (JS / "users.js").read_text()
    css = us.split(".us-ed {", 1)[1].split("}", 1)[0]
    assert '<button class="icon-btn us-ed"' in us and "border: 0" not in css
