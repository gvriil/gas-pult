"""T673 (UX-обзор 1.88.5): в карточке решения главная кнопка — вариант из рекомендации агента, а не всегда первый."""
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


def test_recommended_option_gets_accent():
    assert rec_index(["50 тысяч ₽", "80 тысяч ₽"], "Берите 80 тысяч ₽: дешевле через квартал") == 1
    assert rec_index(["Да", "Нет"], "Рекомендую «нет» — рано") == 1


def test_no_clear_recommendation_means_all_equal():
    assert rec_index(["50 тысяч ₽", "80 тысяч ₽"], "") == -1
    assert rec_index(["50 тысяч ₽", "80 тысяч ₽"], "Решайте сами") == -1
    assert rec_index(["50 тысяч ₽", "80 тысяч ₽"], "50 тысяч ₽ или 80 тысяч ₽ — оба подходят") == -1


def test_short_option_inside_longer_one_is_not_counted():
    assert rec_index(["Да", "Да, но позже"], "Лучше: да, но позже") == 1
    assert rec_index(["50 тысяч", "150 тысяч"], "Берите 150 тысяч") == 1
