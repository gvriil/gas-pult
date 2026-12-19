"""«Токены для 1С и CRM»: кнопки — только роли #780, одна главная кнопка на экране."""
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/apitokens.js").read_text(encoding="utf-8")


def test_no_local_button_overrides():
    assert ".sheet.apt button.btn" not in SRC


def test_revoke_is_not_red():
    assert 'class="btn ghost sm" type="button" data-revoke' in SRC
    assert "btn danger" not in SRC


def test_one_main_button():
    # без свежего токена главная — «Выпустить»; после выпуска главная — «Скопировать», «Выпустить» — ghost
    assert 'class="btn${fresh ? " ghost" : ""} wide" type="button" data-make' in SRC
    assert '<button class="btn" type="button" data-copy' in SRC
