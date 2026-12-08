"""Тёмная тема: знак «ладья с коньком» и надпись «ЛАГОДА» — всегда на светлой подложке (владелец 07.12;
README комплекта: красный и чёрный не инвертируем). Две защиты: (1) файлы *-dark.svg начинаются со светлой
подложки; (2) каждое правило CSS, которое ставит светлый знак или надпись картинкой, имеет парное правило
для тёмной темы — файл -dark.svg или светлый фон."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
LIGHT = ("#f4f4f2", "#ffffff", "#fff")
BRAND_URL = re.compile(r"url\(\s*/brand/((?:lagoda|ladeya|wordmark)[\w-]*)\.svg[^)]*\)", re.I)


def bare_brand_rules(css: str) -> list[str]:
    """Правила со светлой картинкой знака/надписи, у которых нет пары для тёмной темы. Пусто — всё в порядке."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    bad = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if 'data-theme="dark"' in sel:
            continue
        m = BRAND_URL.search(body)
        if not m or m.group(1).endswith("-dark"):
            continue
        tokens = re.findall(r"\.([\w-]+)", sel.split(",")[0])
        key = tokens[-1] if tokens else ""
        if not key:
            continue
        pair = r'data-theme="dark"\][^{}]*\.' + re.escape(key) + r"\b[^{}]*\{[^{}]*(?:-dark\.svg|#f4f4f2|#ffffff|#fff)"
        paired = re.search(pair, css, re.I)
        if not paired:
            bad.append(sel.strip())
    return bad


def test_dark_svg_assets_start_with_light_plate():
    files = sorted((WEB / "brand").glob("lagoda-*-dark.svg"))
    assert files, "нет файлов знака для тёмной темы"
    for f in files:
        head = f.read_text(encoding="utf-8")[:700].lower()
        m = re.search(r"<rect[^>]*fill=\"(#[0-9a-f]{3,6})\"", head)
        assert m and m.group(1) in LIGHT, f"{f.name}: нет светлой подложки первым элементом"


def test_every_light_brand_image_has_a_dark_pair():
    sources = [WEB / "index.html", *sorted((WEB / "js").glob("*.js"))]
    for src in sources:
        css = src.read_text(encoding="utf-8")
        assert not bare_brand_rules(css), f"{src.name}: знак без пары для тёмной темы: {bare_brand_rules(css)}"


def test_detects_a_missing_dark_pair():
    """Красный случай: светлый знак в правиле без пары для тёмной темы должен находиться."""
    css = ".lg-mark { background: url(/brand/lagoda-mark-compact.svg) center / contain no-repeat; }"
    assert bare_brand_rules(css) == [".lg-mark"]
    ok = css + (' :root[data-theme="dark"] .lg-mark '
                '{ background-image: url(/brand/lagoda-mark-compact-dark.svg); }')
    assert bare_brand_rules(ok) == []
    plate = ('.nm::before { background: url(/brand/lagoda-nameplate.svg); } '
             ':root[data-theme="dark"] .nm::before { background-color: #F4F4F2; }')
    assert bare_brand_rules(plate) == []
