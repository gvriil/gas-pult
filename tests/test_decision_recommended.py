"""T673 (UX-обзор 1.88.5): в карточке решения главная кнопка — вариант, с которого начинается рекомендация агента;
иначе акцента нет (ошибочный акцент хуже, чем никакого)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DEC = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/decision.js").read_text(encoding="utf-8")
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")


def rec_index(options, rec):
    fn = re.search(r"export function recIndex.*?\n}\n", DEC, re.S).group(0).replace("export ", "")
    out = subprocess.run(["node", "-e", fn + f"console.log(recIndex({json.dumps(options)}, {json.dumps(rec)}))"],
                         capture_output=True, text=True, check=True)
    return int(out.stdout)


P = ["50 тысяч ₽", "80 тысяч ₽"]


def test_recommendation_starting_with_the_option_gets_accent():
    assert rec_index(P, "80 тысяч ₽: дешевле через квартал") == 1
    assert rec_index(P, "Рекомендую 80 тысяч ₽ — дешевле") == 1
    assert rec_index(P, "Лучше «80 тысяч ₽»") == 1
    assert rec_index(["Да", "Нет"], "Рекомендую «нет» — рано") == 1


def test_negation_or_mention_inside_text_gives_no_accent():
    assert rec_index(P, "Не берите 50 тысяч ₽: убыток") == -1
    for opts in (P, ["Да", "Нет"]):
        assert rec_index(opts, "Возврат безопасен, рисков нет") == -1
    assert rec_index(["Да", "Нет"], "Позже, пока нет клиента") == -1
    assert rec_index(P, "Решайте сами") == -1 and rec_index(P, "") == -1


def test_longest_option_wins_and_ties_give_none():
    assert rec_index(["Да", "Да, но позже"], "Да, но позже — так спокойнее") == 1
    assert rec_index(["50 тысяч", "150 тысяч"], "150 тысяч") == 1
    assert rec_index(["50 тысяч", "50 тысяч"], "50 тысяч") == -1


def test_yes_no_cards_follow_the_recommendation_too():
    assert "const yn = " in DEC and 'class="btn${yn === 0 ? "" : " ghost"}" data-a="yes"' in DEC
    assert 'class="btn${yn === 1 ? "" : " ghost"}" data-a="no"' in DEC
    assert rec_index(["Да", "Нет", "Yes", "No"], "Позже, пока нет клиента") == -1
    assert rec_index(["Да", "Нет", "Yes", "No"], "Нет, рано") % 2 == 1
