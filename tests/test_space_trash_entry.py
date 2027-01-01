"""Участник пространства без чатов находит корзину: пункт «Корзина» в меню, в «Проектах и чатах» и в пустом списке."""

import json
from pathlib import Path

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8") + _SIMPLE


def test_empty_list_in_space_offers_trash_link():
    body = INDEX.split("function sRender(", 1)[1].split("return sAct();", 1)[0]
    assert '"ss.none.trash"' in body and 'data-ssclosed="1"' in body and 'T("ss.trash")' in body
    assert "meta?.space" in body                                           # вне пространства строка прежняя


def test_trash_item_is_always_in_menus_and_clickable():
    sheets = (WEB / "js" / "sheets.js").read_text(encoding="utf-8")                  # «Проекты и чаты» — в sheets.js
    assert (INDEX + sheets).count('data-ssclosed="1"') >= 3          # пустой список, лист «Агенты», «Проекты и чаты»
    assert "if (b.dataset.ssclosed) return ssClosed();" in INDEX           # из ленты
    assert "if (b.dataset.ssclosed) { bg.remove(); return ssClosed(); }" in sheets   # из листа «Проекты и чаты»


def test_trash_texts_in_both_languages():
    for lang in ("ru", "en"):
        d = json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        assert d["ss.trash"] and "30" in d["ss.none.trash"]
