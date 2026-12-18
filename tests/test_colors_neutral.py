"""Владелец 18.12: выделение текста не теряется в тёмной теме; выбранное и фон — без «поросячьего» розового,
серым и гармонично.
Пульт сам переключает тему (``data-theme``), поэтому браузеру тоже говорим, какая тема: иначе в тёмной теме при светлой
системе он рисует светлое выделение под светлым текстом."""

import colorsys
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
LOOK = (WEB / "js/look.js").read_text(encoding="utf-8")


def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    a, b = lum(a), lum(b)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def pinkish(h):
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    return (hue * 360 >= 330 or hue * 360 <= 20) and sat > .35 and light > .72


def test_selection_readable_in_both_themes():
    assert ":root { color-scheme: light; --sel-bg: #D9D6CF; --sel-fg: #111111; }" in INDEX
    assert ':root[data-theme="dark"] { color-scheme: dark; --sel-bg: #4A4843; --sel-fg: #F4F4F2; }' in INDEX
    assert "::selection { background: var(--sel-bg); color: var(--sel-fg); }" in INDEX
    assert ratio("#111111", "#D9D6CF") >= 7 and ratio("#F4F4F2", "#4A4843") >= 7


def test_no_pink_fills():
    """Заливки — выбранное (``--accent-soft``), значки проектов (``--pj*-bg``), фон-арфа — без розового. Красный
    текст срочного (``--tq-red``) — знак, а не заливка: его не трогаем."""
    fills = re.findall(r"--(?:accent-soft|pj\d-bg|bb-red|bb-mono|sel-bg): (#[0-9A-Fa-f]{6})", INDEX + LOOK)
    assert len(fills) >= 20
    assert not [h for h in fills if pinkish(h)], [h for h in fills if pinkish(h)]


def test_selected_state_keeps_accent_readable():
    light, dark = re.findall(r"--accent-soft: (#[0-9A-F]{6})", INDEX)[:2]
    soft = {"light": light, "dark": dark}
    assert ratio("#C2361A", soft["light"]) >= 4.3 and ratio("#FF5A2D", soft["dark"]) >= 4.5   # не хуже прежнего
    assert ratio("#111111", soft["light"]) >= 7 and ratio("#F4F4F2", soft["dark"]) >= 7
