"""Плитки выбора и заголовок листа: одна компактная высота, выбранная — рамка акцента, заголовок — не капслок."""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "css" / "components.css").read_text(encoding="utf-8")


def test_compact_tiles_share_one_height():
    for sel in (".s-secs .scn-opt", ".s-yc .scn-opt", ".s-langsw .scn-opt", ".sheet.s-sheet .scn-opt"):
        m = re.search(re.escape(sel) + r" \{[^}]*min-height: (\d+)px", INDEX)
        assert m and m.group(1) == "36", sel


def test_selected_tile_is_calm():
    on = re.search(r"\.scn-opt\.on, \.sheet\.s-sheet \.scn-opt\.on \{([^}]*)\}", CSS).group(1)
    assert "color: var(--text-primary)" in on and "box-shadow: inset 0 0 0 1px var(--accent-primary)" in on
    assert ".sheet.s-sheet .scn-opt.on {" not in INDEX          # второго, акцентного цвета текста больше нет


def test_sheet_title_is_not_uppercase():
    m = re.search(r"\.sheet > h3:first-of-type \{([^}]*)\}", INDEX).group(1)
    assert "text-transform: none" in m and "var(--text-primary)" in m and "padding: 0" in m
