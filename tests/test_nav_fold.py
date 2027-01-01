"""Нижние пункты боковой панели (Сегодня, Задачи, Штаб…) — одна сворачиваемая группа со стрелкой; выбор помнится."""

import json
from pathlib import Path

from webtext import read_page

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = read_page(WEB / "index.html")


def test_group_header_before_rows_and_folds_them():
    head = INDEX.index('id="navGrp"')
    assert head < INDEX.index('id="navToday"') and 'aria-expanded="true"' in INDEX[head - 80:head + 120]
    assert "body.nav-rows-off .nav .nav-row { display: none !important; }" in INDEX
    assert ".nav:not(:has(.nav-row:not([hidden]))) .nav-grp { display: none; }" in INDEX   # нет пунктов — нет заголовка


def test_state_is_remembered_per_device():
    assert 'store("navRowsOff", off ? "1" : "0")' in INDEX
    assert 'store("navRowsOff") === "1"' in INDEX
    assert 'setAttribute("aria-expanded"' in INDEX            # состояние слышит и экранный диктор


def test_label_in_both_languages():
    for lang in ("ru", "en"):
        assert json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["nav.sections"]
