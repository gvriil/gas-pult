"""Ссылка на окно по имени: «/?win=gas-pult-354» (владелец 19.12). Имя окна tmux переживает перезапуск tmux
(в отличие от @184); окно пространства — «t:<слаг>:<имя>». Поиск — только среди сессий, которые сервер отдал человеку
(/api/sessions — тот же список, что у «?session=»): чужое окно и его имя до страницы не доходят; не нашли — «Окно не
найдено» и похожие из того же списка. Логика — js/winlink.js (проверяем в node на списке «синтетического tmux»)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "src/gas_pult/web/js/winlink.js"
HTML = (ROOT / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
NODE = shutil.which("node")


def run(expr: str):
    code = f"""
const m = await import({json.dumps(JS.as_uri())});
const L = [
  {{ id: "@184", name: "gas-pult-354", status: "idle" }},
  {{ id: "@9", name: "gas-pult-354", status: "stopped" }},          // тёзка после перезапуска: живое — впереди
  {{ id: "@11", name: "gas-pult-matrica", status: "idle" }},
  {{ id: "@12", name: "gas-pult-chaty", status: "idle" }},
  {{ id: "@20", name: "shop-1", status: "idle" }},
  {{ id: "@30", name: "gas-pult-354", space: "demo", status: "idle" }},   // то же имя в пространстве
  {{ id: "@31", name: "ivan-1", space: "demo", status: "idle" }},
];
console.log(JSON.stringify({expr}));
"""
    r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


needs_node = pytest.mark.skipif(not NODE, reason="нужен node")


@needs_node
def test_parse_plain_and_space_names():
    assert run('[m.parse("gas-pult-354"), m.parse("t:demo:ivan-1"), m.parse("t:demo:a:b"), m.parse("  x ")]') == [
        {"space": "", "name": "gas-pult-354"}, {"space": "demo", "name": "ivan-1"},
        {"space": "demo", "name": "a:b"}, {"space": "", "name": "x"}]


@needs_node
def test_find_by_name_survives_tmux_restart_and_keeps_spaces_apart():
    got = run('["gas-pult-354", "t:demo:gas-pult-354", "t:demo:ivan-1", "t:other:ivan-1", "нет-такого", ""]'
              '.map((w) => m.find(L, w)?.id ?? null)')
    # живое окно — впереди остановленного тёзки; в пространстве — своё; чужое пространство и пустое имя — ничего
    assert got == ["@184", "@30", "@31", None, None, None]


@needs_node
def test_similar_comes_only_from_the_given_list():
    got = run('[m.similar(L, "gas-pult-35").map((s) => s.id), m.similar(L, "gas-pult").map((s) => s.id).sort(),'
              ' m.similar(L, "zzz"), m.similar([], "gas-pult-354"), m.similar(L, "t:demo:ivan").map((s) => s.id)]')
    assert got[0][0] in ("@184", "@9", "@30") and "@11" not in got[0][:1]          # ближе всех — gas-pult-354
    assert got[1] == ["@11", "@12", "@184", "@9"]                                  # без окон пространства demo
    assert got[2] == [] and got[3] == [] and got[4] == ["@31"]                     # чужого списка нет — похожих нет


def test_page_wires_win_param_without_opening_a_new_chat():
    assert 'params.get("win")' in HTML and 'part("winlink").then((m) => m.open(win))' in HTML
    win = HTML.index('part("winlink")')
    new_chat = HTML.index("newChat(); }, 300)", win)
    assert HTML.index("else if (win &&", win - 200) < new_chat                    # ветка ?win= — раньше «пустого чата»


def test_not_found_sheet_text():
    js = JS.read_text(encoding="utf-8")
    assert '"Окно не найдено"' in js and "Возможно, вы искали" in js
