"""Тёмная тема: знак «ладья с коньком» и надпись «ЛАГОДА» — БЕЗ светлой подложки (владелец 08.12, GAS-74: «убрать
подложку… всё, что чёрное, сделать белым, в инверсии»; прежнее правило 07.12 — подложка — отменено). Защита:
(1) файлы *-dark.svg — прозрачный фон, нет ни одного прямоугольника во весь рисунок, нет цвета подложки;
(2) всё чёрное вне красной ладьи — надпись, волны, вёсла, уздечка, наружный штрих — белое; красная ладья и тёмные
    детали внутри неё на месте;
(3) каждое правило CSS со светлой картинкой знака или надписи имеет пару для тёмной темы — файл -dark.svg;
(4) в тёмной теме у знака и надписи нет светлого фона (background / background-color #F4F4F2, #fff)."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
NS = "{http://www.w3.org/2000/svg}"
MARKS = ("lagoda-mark", "lagoda-mark-compact", "lagoda-mark-micro", "lagoda-logo-horizontal", "lagoda-logo-vertical")
DARK_FILES = sorted((WEB / "brand").glob("lagoda-*-dark.svg"))
INK = {"#171311", "#141414", "#232326"}                    # чёрные цвета комплекта
PLATE = {"#f4f4f2"}                                          # цвет прежней подложки
# всё это рисуется ВНЕ красной ладьи (на фоне страницы): в тёмной теме обязано быть белым
OUTSIDE = {"outer-ink", "reins", "oars", "water-ornament", "compact-oars", "compact-water"}
# а это — внутри красной ладьи (обрезано контуром корпуса или парусом): остаётся тёмным, как в светлой теме
INSIDE = {"mane-eye-and-bridle", "chest", "hull-ink", "compact-horse"}
BRAND_URL = re.compile(r"url\(\s*/brand/((?:lagoda|ladeya|wordmark)[\w-]*)\.svg[^)]*\)", re.I)
LIGHT_BG = re.compile(r"background(?:-color)?\s*:\s*[^;}]*#(?:f4f4f2|fff(?:fff)?)\b", re.I)
DARK_SEL = 'data-theme="dark"'
SYSTEM_DARK = ':not([data-theme="light"])'                  # тёмная тема по настройке системы
BRAND_CLASS = re.compile(r"\.(gmark|nmark|tmark|lmark|lg-mark|lg-logo|brand-nameplate|wm-ru|wm-en|mt-mark)\b")


def colors(el) -> set[str]:
    return {e.get(a, "").lower() for e in el.iter() for a in ("fill", "stroke")} - {""}


def plates(root) -> list[str]:
    """Прямоугольники во весь рисунок (подложка) и заливки цвета подложки. Пусто — подложки нет."""
    _, _, w, h = (float(v) for v in root.get("viewBox").split())
    found = [f"rect {e.get('width')}x{e.get('height')} fill={e.get('fill')}" for e in root.iter(f"{NS}rect")
             if float(e.get("width", 0)) >= 0.6 * w and float(e.get("height", 0)) >= 0.6 * h]
    found += [f"{e.tag.removeprefix(NS)} fill={e.get('fill')}" for e in root.iter()
              if e.get("fill", "").lower() in PLATE]
    return found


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
        pair = r'data-theme="dark"\][^{}]*\.' + re.escape(key) + r"\b[^{}]*\{[^{}]*-dark\.svg"   # только файл -dark.svg
        if not re.search(pair, css, re.I):
            bad.append(sel.strip())
    return bad


def light_plates_in_dark(css: str) -> list[str]:
    """Правила тёмной темы, которые кладут светлый фон под знак или надпись. Пусто — подложки нет."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [sel.strip() for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
            if (DARK_SEL in sel or SYSTEM_DARK in sel) and BRAND_CLASS.search(sel) and LIGHT_BG.search(body)]


def recolored(light, dark) -> list[tuple[ET.Element, str, str, str]]:
    """Что изменилось между светлым и тёмным файлом: (элемент, атрибут, было, стало) + путь предков (id и viewBox)."""
    parents = {c: p for p in light.iter() for c in p}
    out = []
    for lel, del_ in zip(light.iter(), dark.iter(), strict=True):
        for attr in ("fill", "stroke"):
            if lel.get(attr) != del_.get(attr):
                chain, e = [], lel
                while e is not None:
                    chain += [e.get("id") or "", e.get("viewBox") or ""]
                    e = parents.get(e)
                out.append((lel, attr, (lel.get(attr) or "").lower(), (del_.get(attr) or "").lower(), set(chain)))
    return out


FONT_FILES = {"golosfont.js", "retailfont.js"}   # шрифты base64, CSS-правил нет; шаблон на них квадратичный


def sources() -> list[Path]:
    return [WEB / "index.html", *(f for f in sorted((WEB / "js").glob("*.js")) if f.name not in FONT_FILES)]


def test_dark_svg_set_is_complete():
    names = {f.name for f in DARK_FILES}
    assert {f"{n}-dark.svg" for n in MARKS} <= names and "lagoda-nameplate-dark.svg" in names


@pytest.mark.parametrize("path", DARK_FILES, ids=lambda p: p.name)
def test_dark_svg_has_no_light_plate(path):
    root = ET.parse(path).getroot()
    assert not plates(root), f"{path.name}: светлая подложка: {plates(root)}"
    assert "filter" not in path.read_text(encoding="utf-8"), f"{path.name}: фильтр — знак не инвертируем фильтром"


@pytest.mark.parametrize("name", MARKS)
def test_dark_mark_keeps_red_ship_and_whitens_outside_ink(name):
    dark = ET.parse(WEB / "brand" / f"{name}-dark.svg").getroot()
    assert "#d71920" in colors(dark), "красная ладья не должна меняться"
    groups = [e for e in dark.iter() if e.get("id") in OUTSIDE]
    assert groups, f"{name}: нет внешних групп (волны, вёсла, штрих)"
    for g in groups:                                           # волны, вёсла, уздечка, наружный штрих — белые
        assert not colors(g) & INK, f"{name}: в группе {g.get('id')} осталось чёрное {colors(g) & INK}"
        assert "#ffffff" in colors(g), f"{name}: в группе {g.get('id')} нет белого"
    if name == "lagoda-mark-compact":                           # безымянный контур уздечки compact — тоже белый
        loose = [e for e in dark if e.tag == f"{NS}path" and not e.get("id")]
        assert loose and all(e.get("fill") == "#ffffff" for e in loose), "уздечка compact осталась чёрной"
    for g in (e for e in dark.iter() if e.get("id") in INSIDE):  # узор и грива внутри красного — как в светлой теме
        assert colors(g) & INK, f"{name}: внутри ладьи {g.get('id')} потеряло тёмные детали"


@pytest.mark.parametrize("name", [*MARKS, "lagoda-nameplate"])
def test_dark_differs_from_light_only_by_ink_to_white_outside_the_ship(name):
    """Меняется только чёрное → белое, и только вне красной ладьи: корпус, парус и узор внутри не тронуты."""
    light = ET.parse(WEB / "brand" / f"{name}.svg").getroot()
    dark = ET.parse(WEB / "brand" / f"{name}-dark.svg").getroot()
    changes = recolored(light, dark)
    assert changes, f"{name}: тёмный файл не отличается от светлого"
    for el, attr, was, now, chain in changes:
        assert was in INK and now == "#ffffff", f"{name}: {el.tag.removeprefix(NS)} {attr} {was} → {now}"
        loose = name == "lagoda-mark-compact" and not el.get("id") and el in list(light)   # уздечка compact
        word = name == "lagoda-nameplate" or "8 16 634 292" in chain         # надпись и подпись домена
        allowed = word or chain & OUTSIDE or loose
        assert allowed, f"{name}: перекрашено то, что внутри ладьи или не наружное: {chain}"
        assert not chain & (INSIDE | {"original-silhouette", "sail-ornament", "compact-sail"}), name


@pytest.mark.parametrize("name", ["lagoda-logo-horizontal", "lagoda-logo-vertical"])
def test_dark_logo_lettering_is_white_and_red_triangles_stay(name):
    root = ET.parse(WEB / "brand" / f"{name}-dark.svg").getroot()
    word = next(e for e in root.iter() if e.get("viewBox") == "8 16 634 292")     # надпись + подпись домена
    assert {e.get("fill") for e in word.iter() if e.get("fill")} == {"#ffffff", "#d71920"}


def test_dark_nameplate_is_white_only():
    root = ET.parse(WEB / "brand" / "lagoda-nameplate-dark.svg").getroot()
    assert colors(root) == {"#ffffff"}


def test_every_light_brand_image_has_a_dark_pair():
    for src in sources():
        css = src.read_text(encoding="utf-8")
        assert not bare_brand_rules(css), f"{src.name}: знак без пары для тёмной темы: {bare_brand_rules(css)}"


def test_no_light_plate_behind_brand_in_dark_theme():
    for src in sources():
        css = src.read_text(encoding="utf-8")
        assert not light_plates_in_dark(css), f"{src.name}: светлая подложка в тёмной теме: {light_plates_in_dark(css)}"


def test_detects_a_light_plate_in_a_dark_svg():
    """Красный случай: файл с плашкой и файл с чёрной волной находятся."""
    plate = ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" '
                          'height="100" fill="#F4F4F2"/><g id="water-ornament" fill="#171311"/></svg>')
    assert len(plates(plate)) == 2 and colors(plate) & INK
    clean = ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
                          '<rect x="1" y="1" width="5" height="5" fill="#fff"/><path fill="#fff"/></svg>')
    assert not plates(clean)           # маленький квадрат (узор паруса) — не подложка


def test_detects_a_missing_dark_pair():
    """Красный случай: светлый знак в правиле без пары для тёмной темы должен находиться."""
    css = ".lg-mark { background: url(/brand/lagoda-mark-compact.svg) center / contain no-repeat; }"
    assert bare_brand_rules(css) == [".lg-mark"]
    ok = css + (' :root[data-theme="dark"] .lg-mark '
                '{ background-image: url(/brand/lagoda-mark-compact-dark.svg); }')
    assert bare_brand_rules(ok) == []
    # светлый фон вместо -dark.svg больше не считается парой: это и есть прежняя подложка
    old = ('.nm::before { background: url(/brand/lagoda-nameplate.svg); } '
           ':root[data-theme="dark"] .nm::before { background-color: #F4F4F2; }')
    assert bare_brand_rules(old) == [".nm::before"]


def test_detects_a_light_plate_rule():
    css = ':root[data-theme="dark"] .brand-nameplate[data-script="ru"]::before { background-color: #F4F4F2; }'
    assert light_plates_in_dark(css) == [':root[data-theme="dark"] .brand-nameplate[data-script="ru"]::before']
    assert light_plates_in_dark(':root[data-theme="dark"] .mt-brand .mt-mark { background: #fff; border-radius: 8px; }')
    system = ':root:not([data-theme="light"]) .mt-brand .mt-mark { background: #F4F4F2; padding: 2px; }'
    assert light_plates_in_dark(system), "тёмная тема по настройке системы тоже проверяется"
    ok = ':root[data-theme="dark"] .gmark { background-image: url(/brand/lagoda-mark-dark.svg?v=negative); }'
    assert light_plates_in_dark(ok) == []
