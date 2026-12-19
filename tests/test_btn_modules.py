"""Модули без своих «больших» кнопок (отчёт Antigravity 19.12): роли .btn; красная — только удаление."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def src(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_no_module_resizes_btn():
    apt = src("js/apitokens.js")
    assert "min-height: 48px" not in apt and ".sheet.apt button.btn { margin: 0; }" in apt
    bridge = src("js/bridge.js")
    assert "br-big" not in bridge and ".sheet.br .btn {" not in bridge
    assert " wide" not in apt and " wide" not in src("js/projdelete.js")


def test_one_primary_per_screen():
    pd = src("js/projdelete.js")
    assert 'class="btn ghost" type="button" data-pdel="keep"' in pd
    assert 'class="btn danger" type="button" data-pdel="all"' in pd
    pf = src("js/profile.js")
    assert 'class="btn ghost" id="profStart0"' in pf and 'class="btn ghost" id="profStart"' in pf
    assert 'class="btn${fresh ? " ghost" : ""}" type="button" data-make' in src("js/apitokens.js")


def test_exit_and_finish_are_not_red():
    assert 'data-out class="danger"' not in src("js/settings.js")
    assert 'label: "Выйти на этом устройстве", icon: "power", danger' not in src("js/settings.js")
    finish = 'label: "Завершить чат", sub: "Claude выйдет штатно, переписка сохранится", icon: "power", danger'
    assert finish not in src("js/sheets.js")
    assert 'label: "Выйти везде и войти заново", icon: "power", danger' not in src("index.html")


def test_question_options_use_role_size():
    css = src("index.html")
    mark = "border-radius: var(--radius-sm); padding: 10px 12px; margin: 0 0 6px"
    line = next(x for x in css.splitlines() if mark in x)
    assert "min-height: 44px" in line and "font-weight: 500" in line
