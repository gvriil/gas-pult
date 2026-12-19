"""«Копировать» — один значок .icon-btn.sm с подсказкой везде (решение штаба 19.12)."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
CORE = (WEB / "index.html").read_text()


def test_one_copy_icon():
    assert CORE.count('class="icon-btn sm mcopy"') == 2 and 'class="icon-btn sm ccopy"' in CORE
    assert ".icon-btn.sm" in (WEB / "css" / "components.css").read_text()
    assert '<button type="button" data-mcopy="1">' not in CORE
