"""«Компьютеры» (bridge.js) на единых ролях кнопок #780 и в два шага (владелец 19.12; аудит кнопок, п. 7): без своих
крупных кнопок (.br-big, 17 px / 600) и переопределений .btn, Mac/Windows — общий .sseg, шаги: «скопируйте команду» и
«подождите, нажмите «Установить»». Проверка по тексту части (она ходит за DOM и сетью, живой Chrome не нужен)."""
import re
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/bridge.js").read_text(encoding="utf-8")


def test_no_private_button_styles_or_big_buttons():
    assert "br-big" not in JS
    for old in (".sheet.br .btn {", ".sheet.br .btn.ghost {", ".sheet.br .btn svg", ".sheet.br > .br-big"):
        assert old not in JS, old
    assert "br-seg button" not in JS                              # табов-кнопок со своим размером нет


def test_os_switch_is_the_common_segmented_control():
    assert 'class="sseg" role="radiogroup" aria-label="Какой компьютер"' in JS
    assert ".br-seg button" not in JS and "grid-template-columns: 1fr 1fr" not in JS
    assert JS.count('data-os="mac"') == 1 and JS.count('data-os="win"') == 1


def test_pairing_is_two_steps_with_one_main_button():
    steps = re.findall(r'<span class="br-num">(\d)</span>', JS)
    assert steps == ["1", "2"]                                   # было три
    body = JS[JS.index("const body = () =>"):JS.index("const poll = async")]
    assert body.count('<button class="btn"') == 1 and "data-copy" in body    # одна главная кнопка в экране подключения
    assert "Как открыть Терминал" in body and "<details" in body             # картинки — свёрнуты, по желанию


def test_draft_answers_keep_one_main_button_per_row():
    row = JS[JS.index("const wait = (x, i) =>"):JS.index("dialog(`<h3>")]
    assert row.count('<button class="btn ghost"') == 1 and row.count('<button class="btn"') == 1   # «Нет» — вторичная
