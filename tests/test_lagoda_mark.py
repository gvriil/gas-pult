"""Знак «ладья с коньком» (владелец 06.12, направление №14, комплект Codex): файлы в web/brand/, светлая подложка в
тёмной теме (красный и чёрный не инвертируем), уникальные id внутри файла, значки и экраны запуска нужных размеров."""

import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from gas_pult import brand

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src/gas_pult/web"
BR = WEB / "brand"
SVG = ("lagoda-mark", "lagoda-mark-compact", "lagoda-mark-micro", "lagoda-logo-horizontal", "lagoda-logo-vertical")


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", data[16:24])


@pytest.mark.parametrize("name", [*SVG, "lagoda-wordmark", "favicon"] + [f"{n}-dark" for n in SVG])
def test_svg_valid_and_safe(name):
    text = (BR / f"{name}.svg").read_text(encoding="utf-8")
    root = ET.fromstring(text)                                  # разбирается как XML
    assert root.tag.endswith("svg")
    assert not re.search(r"<script|onload=|<image|<text|href=\"https?:|font-family", text), name   # без текста
    ids = re.findall(r'\bid="([^"]+)"', text)
    assert len(ids) == len(set(ids)), f"{name}: id повторяются: {ids}"       # clipPath уникальны внутри файла


def test_brand_colors_kept():
    t = (BR / "lagoda-mark.svg").read_text(encoding="utf-8").lower()
    assert "#d71920" in t and "#171311" in t                    # красный и чёрный комплекта


def test_dark_is_light_plate_not_inversion():
    for n in SVG:
        t = (BR / f"{n}-dark.svg").read_text(encoding="utf-8")
        assert 'fill="#F4F4F2"' in t and "filter" not in t, n
        assert "#d71920" in t.lower(), n                        # красный на месте, не инвертирован


def test_no_invert_in_interface():
    for p in [WEB / "index.html", *(WEB / "js").glob("*.js")]:
        t = p.read_text(encoding="utf-8")
        assert not re.search(r"(mark|brand|logo)[^;{}]*\{[^}]*invert\(", t), p.name   # знак не инвертируем


def test_icons_sizes_and_ico():
    for f, size in (("favicon-16.png", 16), ("favicon-32.png", 32), ("favicon-48.png", 48),
                    ("apple-touch-180.png", 180), ("icon-192.png", 192), ("icon-512.png", 512),
                    ("icon-maskable-512.png", 512)):
        assert png_size(BR / f) == (size, size), f
    assert png_size(BR / "og-1200x630.png") == (1200, 630)
    ico = (BR / "favicon.ico").read_bytes()
    n = struct.unpack("<H", ico[4:6])[0]
    assert ico[:4] == b"\x00\x00\x01\x00" and n == 3
    assert sorted(ico[6 + 16 * i] for i in range(n)) == [16, 32, 48]


def test_splash_sizes():
    for w, h, s in brand.IPHONES:
        for t in ("light", "dark"):
            assert png_size(BR / f"splash-{w}x{h}-{t}.png") == (w * s, h * s), (w, h, t)


def test_routes_old_and_new():
    for n in SVG:
        for d in ("", "-dark"):
            assert f"/brand/{n}{d}.svg" in brand.ICONS
    for old, new in (("/brand/ladeya-mark.svg", "lagoda-mark.svg"),
                     ("/brand/ladeya-mark-small.svg", "lagoda-mark-compact.svg"),
                     ):
        assert brand.ICONS[old][0] == new                       # старые адреса отдают новый знак
    for f, _ in brand.ICONS.values():
        assert (BR / f).is_file(), f


def test_interface_uses_new_files():
    for p in (WEB / "index.html", WEB / "js/loginlook.js", WEB / "js/meeting.js"):
        t = p.read_text(encoding="utf-8")
        assert "ladeya-mark" not in t, p.name
    assert "lagoda-mark-compact" in (WEB / "js/loginlook.js").read_text(encoding="utf-8")


def test_login_vertical_logo_when_room():
    """README комплекта: на входе — вертикальный логотип, если есть место; низкий экран — компактный знак в строке."""
    t = (WEB / "js/loginlook.js").read_text(encoding="utf-8")
    assert "/brand/lagoda-logo-vertical.svg" in t and "/brand/lagoda-logo-vertical-dark.svg" in t
    assert "@media (min-height: 700px) { .lg-logo { display: block; } .lg-brand { display: none; }" in t


def test_compact_nameplate_keeps_approved_letter_outlines():
    """В тесной шапке только надпись, без подписи домена и без подмены шрифтом."""
    from xml.etree import ElementTree as ET

    approved = ET.parse(BR / "lagoda-wordmark.svg").getroot()
    compact = ET.parse(BR / "lagoda-nameplate.svg").getroot()
    wanted = []
    for path in approved:
        for segment in re.findall(r"M .*? Z", path.attrib["d"]):
            points = list(map(int, re.findall(r"\d+", segment)))
            if max(points[1::2]) < 190:
                wanted.append(segment)
    assert len(compact) == 1 and compact[0].attrib["d"] == " ".join(wanted)
    assert brand.ICONS["/brand/lagoda-nameplate.svg"][0] == "lagoda-nameplate.svg"
