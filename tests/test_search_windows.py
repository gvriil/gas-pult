"""Поиск чатов и окон (GAS-123 У4, владелец 19.12: «gp 354» / «газ пульт 354» окно gas-pult-354 не находилось):
латиница и кириллица — одно и то же, «гп»/«gp» — первые буквы слов, число находит окно, порядок — слово целиком, начало
слова, вхождение. Логика — в index.html между метками FINDER; здесь она выполняется настоящим node."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from webtext import read_page

INDEX = read_page(Path(__file__).parent.parent / "src/gas_pult/web/index.html")
CODE = re.search(r"// FINDER:begin.*?// FINDER:end", INDEX, re.S).group(0)
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="нужен node")

WINDOWS = ["gas-pult-354", "gas-pult-353", "gas-pult", "tgi-1041", "Пульт Лагоды", "papasan-2135", "shtap-354"]


def ranked(query: str, names=WINDOWS) -> list[str]:
    """Имена окон, найденные по запросу, — в порядке выдачи (как сортирует панель: по близости, потом по порядку)."""
    js = (CODE + f"\nconst ns = {json.dumps(names, ensure_ascii=False)}, q = {json.dumps(query, ensure_ascii=False)};\n"
          "console.log(JSON.stringify(ns.map((n, i) => [finderScore(q, sessionFields({ name: n, wname: n })), i, n])"
          ".filter((r) => r[0] < Infinity).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((r) => r[2])));")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.parametrize("q", ["gp 354", "газ пульт 354", "гп 354", "354", "пульт 354", "gas-pult-354",
                               "ГАЗ ПУЛЬТ-354"])
def test_gas_pult_354_found_first(q):
    assert ranked(q)[0] == "gas-pult-354", ranked(q)


def test_word_search_puts_gas_pult_windows_first():
    r = ranked("пульт")
    assert set(r) == {"gas-pult", "gas-pult-354", "gas-pult-353", "Пульт Лагоды"}  # «pult» есть в каждом
    assert ranked("gas pult")[0] == "gas-pult"  # имя целиком — выше всех
    assert "tgi-1041" not in r


def test_number_finds_only_windows_with_it():
    assert ranked("354") == ["gas-pult-354", "shtap-354"]
    assert ranked("353") == ["gas-pult-353"]


def test_initials_need_all_words():
    assert "gas-pult-353" not in ranked("gp 354")                    # число не совпало — окно не подходит
    assert "gas-pult" in ranked("гп") and "tgi-1041" not in ranked("гп")


def test_order_whole_word_then_prefix_then_substring():
    names = ["xcassa", "kassa-2", "kassa", "касс"]
    r = ranked("касса", names)
    assert r[0] == "kassa"                                          # слово целиком
    assert r.index("kassa-2") < r.index("xcassa")                   # слово с таким началом — выше вхождения


def test_unrelated_and_empty():
    assert ranked("zzz") == []
    assert len(ranked("")) == len(WINDOWS)                          # пустой запрос — всё, порядок прежний


def test_ui_uses_finder_in_nav_and_palette():
    nav = INDEX[INDEX.index("function renderNav()"):INDEX.index("function palCmds()")]
    assert "shit(x)" in nav and "byFound" in nav
    pal = Path(__file__).parent.parent / "src/gas_pult/web/js/palette.js"
    assert "finderScore(q," in pal.read_text(encoding="utf-8")
