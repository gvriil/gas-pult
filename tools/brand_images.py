"""Картинки бренда из знака «ладья с коньком» (владелец 06.12: направление №14, комплект Codex «RELEASE»).
Исходные векторы лежат в web/brand/: ``lagoda-mark.svg`` (основной), ``lagoda-mark-compact.svg`` (32–64 px),
``lagoda-mark-micro.svg`` (16 px), ``lagoda-wordmark.svg``, ``lagoda-logo-horizontal.svg``,
``lagoda-logo-vertical.svg``, ``favicon.svg``. Приняты как есть — цвета и пластику не меняем
(красный #D71920, чёрный #171311).

Этот скрипт собирает остальное:
* ``*-dark.svg`` — тёмная тема без подложки (владелец 08.12: «убрать подложку… в инверсии»): всё чёрное вне красной
  ладьи — надпись, волны, вёсла, уздечка и наружный штрих — белое на прозрачном фоне; красная ладья и тёмные детали
  внутри неё (грива, глаз, узор паруса) не меняются;
* PNG: favicon 16/32/48 и ``favicon.ico``, значки «Домой» (180/192/512), maskable, превью ссылки (og),
  экраны запуска iOS.
Рисует браузер (Playwright, как в тестах интерфейса) — без новых зависимостей ядра. Запуск из корня репозитория:
    python tools/brand_images.py          # всё
    python tools/brand_images.py --svg    # только *-dark.svg (без PNG и без браузера)
Пересобирать после смены знака или названия."""

import base64
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gas_pult import brand

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "src/gas_pult/web/brand"
PLATE = "#F4F4F2"                       # фон светлого экрана запуска
SRC = ("lagoda-mark", "lagoda-mark-compact", "lagoda-mark-micro", "lagoda-logo-horizontal", "lagoda-logo-vertical")
# iPhone: CSS-ширина × высота × плотность (портрет) — экраны запуска apple-touch-startup-image
IPHONES = [(440, 956, 3), (430, 932, 3), (428, 926, 3), (402, 874, 3), (393, 852, 3), (390, 844, 3), (375, 812, 3),
           (375, 667, 2)]
FONT = "'Noto Sans', Inter, -apple-system, 'Segoe UI', Roboto, sans-serif"   # картинки рисуются на сервере: Noto есть
SVG_NS = "http://www.w3.org/2000/svg"
OUTER_INK = frozenset({"outer-ink", "reins", "oars", "water-ornament", "compact-oars", "compact-water"})
DARK_SVG = (*SRC, "lagoda-nameplate")


def read(name: str) -> str:
    return (BRAND / f"{name}.svg").read_text(encoding="utf-8")


def dark_svg(svg: str, name: str) -> str:
    """Сменить только цвет надписи и контуров на прозрачном фоне, не менять вектор."""
    root = ET.fromstring(svg)
    ET.register_namespace("", SVG_NS)
    outer = [e for e in root.iter() if e.get("id") in OUTER_INK]
    if name == "lagoda-mark-compact":                          # уздечка compact — безымянный контур вне корпуса
        outer += [e for e in root if e.tag == f"{{{SVG_NS}}}path" and not e.get("id")]
    lettering = [e for e in root.iter(f"{{{SVG_NS}}}svg") if e.get("viewBox") == "8 16 634 292"]
    if name == "lagoda-nameplate":
        lettering.append(root)
    for group in outer + lettering:
        for element in group.iter():
            for attr in ("fill", "stroke"):
                ink = element.get(attr, "").lower()
                if ink in {"#171311", "#141414", "#232326"}:
                    element.set(attr, "#ffffff")
    return ET.tostring(root, encoding="unicode") + "\n"


def page(w, h, bg, body):
    return (f'<html><body style="margin:0;width:{w}px;height:{h}px;background:{bg};display:flex;align-items:center;'
            f'justify-content:center;font-family:{FONT}">{body}</body></html>')


def img(name: str, height: int | None = None, width: int | None = None) -> str:
    style = (f"height:{height}px;" if height else "") + (f"width:{width}px;" if width else "")
    data = base64.b64encode(read(name).encode("utf-8")).decode()
    return f'<img src="data:image/svg+xml;base64,{data}" style="{style}display:block">'


def tile(name: str, size: int, inset: float, bg: str = "#FFFFFF", radius: float = 0.0) -> str:
    """Квадрат ``size`` с подложкой ``bg``; знак внутри с отступом ``inset`` (доля стороны)."""
    inner = round(size * (1 - 2 * inset))
    return (f'<div style="width:{size}px;height:{size}px;background:{bg};border-radius:{round(size * radius)}px;'
            f'display:flex;align-items:center;justify-content:center">{img(name, width=inner)}</div>')


def ico(pngs: list[bytes], sizes: list[int]) -> bytes:
    """ICO из готовых PNG (формат Vista+): без Pillow."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    off, ents = 6 + 16 * len(pngs), b""
    for data, s in zip(pngs, sizes, strict=True):
        ents += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), off)
        off += len(data)
    return head + ents + b"".join(pngs)


def main():
    out = []
    for n in DARK_SVG:
        (BRAND / f"{n}-dark.svg").write_text(dark_svg(read(n), n), encoding="utf-8")
        out.append(f"{n}-dark.svg")
    if "--svg" in sys.argv:                                     # без браузера: Playwright не нужен
        return print("\n".join(out))
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        shots = {}

        def shot(name, w, h, html, scale=1, clear=False):
            pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
            pg.set_content(html)
            pg.wait_for_timeout(150)
            shots[name] = pg.screenshot(path=str(BRAND / name), omit_background=clear)
            pg.close()
            out.append(name)

        # вкладка браузера: 16 — micro, 32 и 48 — compact; подложка белая, как у favicon.svg
        for size, src, inset in ((16, "lagoda-mark-micro", 0.03), (32, "lagoda-mark-compact", 0.04),
                                 (48, "lagoda-mark-compact", 0.04)):
            shot(f"favicon-{size}.png", size, size, page(size, size, "transparent", tile(src, size, inset, radius=0.2)),
                 clear=True)
        fav = [shots[f"favicon-{s}.png"] for s in (16, 32, 48)]
        (BRAND / "favicon.ico").write_bytes(ico(fav, [16, 32, 48]))
        out.append("favicon.ico")
        for name, size in (("icon-512.png", 512), ("icon-192.png", 192)):             # «Домой»: белая подложка
            shot(name, size, size, page(size, size, "#FFFFFF", tile("lagoda-mark", size, 0.07)))
        shot("apple-touch-180.png", 180, 180, page(180, 180, "#FFFFFF", tile("lagoda-mark", 180, 0.07)))
        shot("icon-maskable-512.png", 512, 512, page(512, 512, "#FFFFFF", tile("lagoda-mark", 512, 0.2)))  # зона 80 %
        shot("og-1200x630.png", 1200, 630, page(1200, 630, "#FFFFFF",
             '<div style="text-align:center">' + img("lagoda-logo-horizontal", width=860) +
             '<div style="font-size:34px;font-weight:500;color:#5C5B55;margin-top:22px;letter-spacing:.02em">'
             f'{brand.BY}</div></div>'))
        for t, bg, logo in (("light", PLATE, "lagoda-logo-vertical"), ("dark", "#0C0C0B", "lagoda-logo-vertical-dark")):
            for w, h, s in IPHONES:                                 # экраны запуска iOS: логотип по центру
                shot(f"splash-{w}x{h}-{t}.png", w, h, page(w, h, bg, img(logo, width=min(w * 0.6, 280))), s)
        b.close()
    print("\n".join(out))


if __name__ == "__main__":
    main()
