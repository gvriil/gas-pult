"""Поле номера: «+» и код страны подставляются сами, маска и проверка на лету, ошибка под полем."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "src/gas_pult/web/js"
CC = (ROOT / "connectcard.js").read_text(encoding="utf-8")
MSG = (ROOT / "messengers.js").read_text(encoding="utf-8")


def test_helper_has_region_mask_and_inline_error():
    for part in ("export function phoneField", "export function wirePhone", "export function deviceRegion",
                 'role="alert"', "Не хватает цифр", "Лишние цифры", "d.startsWith(\"8\")"):
        assert part in CC, part
    assert "navigator.languages" in CC and "resolvedOptions().timeZone" in CC     # регион устройства
    assert 'inputmode="tel"' in CC and 'autocomplete="tel"' in CC


def test_messengers_use_it_and_send_e164():
    assert 'cc.phoneField("tgPhone")' in MSG and 'cc.phoneField("waPhone")' in MSG
    assert "tel.valid()" in MSG and "phone: tel.get()" in MSG
    assert "7 999 123-45-67" not in MSG                       # старого «примера в подсказке» нет
