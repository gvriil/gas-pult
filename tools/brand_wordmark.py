"""Знак-название «Лагода» / «Lagoda» (владелец 01.12): первая буква красная, остальные графит (на тёмном — светлые).
Временный шрифт — Liberation Serif (SIL OFL, есть кириллица): буквы переводятся в контуры, поэтому файл не зависит от
шрифтов на устройстве. Окончательный знак (антиква владельца) подменяется одним файлом ``web/brand/wordmark-*.svg``.
Запуск: python tools/brand_wordmark.py  (нужен fontTools)."""
from __future__ import annotations

from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

FONT = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
OUT = Path(__file__).resolve().parents[1] / "src/gas_pult/web/brand"
INK = {"": "#232326", "-dark": "#F4F4F2"}
RED = {"": "#E8421C", "-dark": "#FF5A2D"}
TRACK = 0.04                                    # межбуквенный пробел, доля em


def build(text: str, label: str) -> dict[str, str]:
    f = TTFont(FONT)
    gs, cmap, upm = f.getGlyphSet(), f.getBestCmap(), f["head"].unitsPerEm
    x, parts = 0.0, []
    for ch in text:
        name = cmap[ord(ch)]
        parts.append((x, name))
        x += gs[name].width + TRACK * upm
    x -= TRACK * upm
    ys = []
    for _, n in parts:
        bp = BoundsPen(gs)
        gs[n].draw(bp)
        ys += [bp.bounds[1], bp.bounds[3]]
    y0, y1 = min(ys), max(ys)
    out = {}
    for suf in INK:
        paths = []
        for i, (dx, n) in enumerate(parts):
            pen = SVGPathPen(gs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
            gs[n].draw(TransformPen(pen, (1, 0, 0, -1, dx, y1)))          # ось Y вниз; верх букв — 0
            paths.append(f'<path fill="{RED[suf] if i == 0 else INK[suf]}" d="{pen.getCommands()}"/>')
        out[suf] = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {x:.0f} {y1 - y0:.0f}" role="img" '
                    f'aria-label="{label}">' + "".join(paths) + "</svg>")
        out[suf + "#size"] = f"{x:.0f} / {y1 - y0:.0f}"
    return out


if __name__ == "__main__":
    for text, label, tag in (("ЛАГОДА", "Лагода", "ru"), ("LAGODA", "Lagoda", "en")):
        r = build(text, label)
        for suf in INK:
            (OUT / f"wordmark-{tag}{suf}.svg").write_text(r[suf], encoding="utf-8")
        print(tag, "aspect-ratio:", r["#size"])
