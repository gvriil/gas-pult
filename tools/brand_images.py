"""Картинки бренда из логотипа ладьи «Лагода» (комплект владельца 06.12, web/brand/lagoda-logo-*.svg): превью ссылки
(og) и экраны запуска iOS. Значки вкладки и экрана «Домой» (favicon-*, icon-*, apple-touch-180, maskable) — готовые
файлы комплекта, здесь не пересобираются: варианты знака для 16–48 px нарисованы вручную (mark-micro, mark-compact).
Рисует браузер (Playwright, как в тестах интерфейса) — без новых зависимостей ядра. Запуск из корня репозитория:
    python tools/brand_images.py            # PW_CHROME=/путь/к/chrome — свой браузер вместо скачанного Playwright
Цвета знака не меняются по теме: на тёмном экране логотип стоит на белой плашке (README комплекта)."""

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gas_pult import brand

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "src/gas_pult/web/brand"
LOGO_H = (ROOT / "src/gas_pult" / brand.LOGO_H).read_text(encoding="utf-8")   # знак + ЛАГОДА + LAGODA.APP, 2040×760
LOGO_V = (ROOT / "src/gas_pult" / brand.LOGO_V).read_text(encoding="utf-8")   # вертикальный, 1240×1430
THEMES = {"light": "#FFFFFF", "dark": "#111214"}   # фон: как theme-color панели (brand.head_tags)
IPHONES = brand.IPHONES
FONT = "'Noto Sans', Inter, -apple-system, 'Segoe UI', Roboto, sans-serif"


def page(w, h, bg, body):
    return (f'<html><body style="margin:0;width:{w}px;height:{h}px;background:{bg};display:flex;align-items:center;'
            f'justify-content:center;font-family:{FONT}">{body}</body></html>')


def logo(svg, width, plate=False):
    """Логотип по ширине; ``plate`` — белая плашка (тёмная тема), чтобы чёрная опись знака не терялась."""
    img = svg.replace("<svg ", f'<svg width="{width}" style="display:block" ', 1)
    pad = round(width * 0.08)
    box = f"background:#FFFFFF;border-radius:{round(width * 0.06)}px;padding:{pad}px" if plate else ""
    return f'<div style="{box}">{img}</div>'


def main():
    out = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("PW_CHROME") or None)

        def shot(name, w, h, html, scale=1, clear=False):
            pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
            pg.set_content(html)
            pg.screenshot(path=str(BRAND / name), omit_background=clear)
            pg.close()
            out.append(name)

        shot("og-1200x630.png", 1200, 630, page(1200, 630, THEMES["light"], logo(LOGO_H, 980)))   # превью ссылки
        for t, bg in THEMES.items():                      # экраны запуска iOS: вертикальный логотип по центру
            for w, h, s in IPHONES:
                shot(f"splash-{w}x{h}-{t}.png", w, h, page(w, h, bg, logo(LOGO_V, round(w * 0.5), t == "dark")), s)
        b.close()
    print("\n".join(out))


if __name__ == "__main__":
    main()
