"""Лист «Чем работать» — на ролях кнопок: одна главная, остальное вторичное; выбранный — рамка акцента."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
JS = (WEB / "js" / "executors.js").read_text(encoding="utf-8")


def test_selected_row_is_calm_not_red_text():
    on = next(x for x in JS.splitlines() if x.startswith(".xpick .xp-it.on, .xpick .xp-auto.on"))
    assert "color: var(--text-primary)" in on and "box-shadow: inset 0 0 0 1px var(--accent-primary)" in on


def test_one_primary_button_others_secondary():
    assert ".xpick .xp-foot .btn { width: 100%; margin: 0; }" in JS          # размеры и цвет — из роли .btn
    assert "radius-pill" not in JS and "min-height: 48px" not in JS          # своих форм у кнопок листа нет
    assert 'class="btn sm"' not in JS                                         # «Войти…» в карточке — вторичная


def test_section_labels_not_uppercase_and_dots_have_titles():
    assert "text-transform: uppercase" not in JS
    dot = '<i class="xp-dot" title="${esc(stLabel(x.status))}"'
    assert dot in JS
