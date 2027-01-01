"""P0 (матрица сравнения): «⋯» в списке чатов видна на телефоне, зона нажатия 44 px; не только долгое нажатие."""

import re
from pathlib import Path

from webtext import read_page

INDEX = read_page(Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html")


def test_more_button_shown_on_touch_and_narrow():
    m = re.search(r"@media \(hover: none\), \(max-width: 520px\) \{ \.nrow \.nmore \{([^}]*)\}", INDEX)
    assert m, "правила для телефона нет"
    body = m.group(1)
    assert "display: grid" in body and "width: 44px" in body and "height: 44px" in body


def test_more_button_is_in_every_row_menu_path():
    assert 'data-nmore aria-label="Действия"' in INDEX                       # у всех строк (чаты и проекты) одна кнопка
    assert 'if (e.target.closest("[data-nmore]")) return popMenu(' in INDEX
