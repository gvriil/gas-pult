"""«⋯» у строки чата и проекта на сенсорных экранах (пакет В, §5; Л10): раньше кнопка показывалась только при
наведении мыши, на телефоне оставалось долгое нажатие. Теперь при ``hover: none`` она видна всегда, а нажатие
открывает то же меню, что правая кнопка мыши и долгое нажатие."""

import re
from pathlib import Path

from webtext import read_page

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
CSS = (WEB / "css" / "components.css").read_text(encoding="utf-8")
INDEX = read_page(WEB / "index.html")


def test_more_button_visible_without_hover():
    blocks = re.findall(r"@media \(hover: none\) \{(.*?)\n\}", CSS, re.S)
    assert any(".nrow .nb.nmore" in b and "display: grid" in b for b in blocks)
    assert "display: none; width: 28px" in INDEX                      # на мыши — как раньше: по наведению
    assert "@media (hover: hover) { .nrow:hover .nb" in INDEX


def test_more_button_opens_the_same_menu_for_chat_and_project_rows():
    assert 'data-nmore aria-label="Действия"' in INDEX
    click = 'if (e.target.closest("[data-nmore]")) return popMenu(e.target.closest("[data-nmore]"), navItems(row)'
    assert click in INDEX                                  # дальше — { key, title } для порядка пунктов (#837)
    assert "const navBtns = " in INDEX and INDEX.count("${navBtns(") == 2  # чат и проект
