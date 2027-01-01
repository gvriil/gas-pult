"""Аудит Antigravity, раздел 4 «Проекты»: кнопки по содержимому, красная — только удаление."""

from pathlib import Path

from webtext import read_page

_JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js"
MOVED = "".join((_JS / f"{n}.js").read_text(encoding="utf-8")   # вынесено из ядра
                for n in ("spaceviews", "tourrun", "focusviews", "connviews", "voicecards", "accountviews",
                          "setupviews", "projviews"))

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = read_page(WEB / "index.html") + MOVED


def test_no_wide_and_no_inline_full_width_in_projects():
    for m in ("data-prok", "data-ssgo", "data-ssok", "data-ssforce", "data-sfup"):
        line = next(x for x in INDEX.splitlines() if m in x and "<button" in x)
        assert " wide" not in line, m
    assert "width:calc(100% - 32px)" not in (WEB / "js" / "projbind.js").read_text(encoding="utf-8")
    assert "width:calc(100% - 32px)" not in (WEB / "js" / "sheets.js").read_text(encoding="utf-8")


def test_back_to_projects_is_quiet_button_and_trash_rows_not_red():
    assert '<button class="btn quiet sm" data-pback>' in INDEX
    assert "danger: !!x.warn" not in INDEX
    sel = INDEX.split('.np-models button[aria-pressed="true"] {', 1)[1].split("}", 1)[0]
    assert "var(--text-primary)" in sel and "font-weight: 500" in sel
