"""У5: у каждого знака — подсказка и расшифровка: title у точек и чисел, «Что значат значки» в помощи, «Обозначения»."""

import json
from pathlib import Path

from webtext import read_page

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = read_page(WEB / "index.html")
SHEETS = (WEB / "js" / "sheets.js").read_text(encoding="utf-8")
SETTINGS = (WEB / "js" / "settings.js").read_text(encoding="utf-8")


def test_dots_and_counters_have_titles():
    assert '<span class="sdot ${st.cls}" title="${esc(st.label)}"></span><span class="ntx">' in INDEX   # точка у чата
    assert 'class="nnew" title="Новый ответ"' in INDEX
    assert 'const TQ_TIP = {' in INDEX and '<b title="${TQ_TIP[c]}">' in INDEX                         # цвета «Задач»


def test_help_opens_legend():
    assert "data-legend-here" in SHEETS and "return legend();" in SHEETS
    for lang in ("ru", "en"):
        assert json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["help.legend"]


def test_legend_explains_new_marks():
    for mark in ("Красная точка у «Обзора»", "Числа у «Задач»", "Значок экрана справа вверху", "«Разделы» со стрелкой"):
        assert mark in SETTINGS, mark
