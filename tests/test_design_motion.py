"""Дизайн-система (DESIGN.md): движение и скругления. Следит, чтобы правила не разъехались при следующих правках."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src/gas_pult/web"
PAGE = (WEB / "index.html").read_text(encoding="utf-8")
CODE = {f.name: f.read_text(encoding="utf-8")
        for f in [WEB / "index.html", WEB / "css/components.css", *sorted((WEB / "js").glob("*.js"))]}


def found(pattern: str) -> list[str]:
    return [f"{name}: {m.group(0)}" for name, text in CODE.items() for m in re.finditer(pattern, text)]


def test_easing_tokens_exist_and_are_described():
    design = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
    for name in ("--ease-out", "--ease-drawer"):
        assert f"{name}: cubic-bezier(" in PAGE and f"var({name})" in design, name


def test_no_banned_motion():
    assert found(r"transition:\s*all\b") == []
    assert found(r"(?:transition|animation)[^;{}\n]*\bease-in\b(?!-)") == []
    assert found(r"scale\(0\)") == []


def test_entrances_use_easing_tokens():
    """Появление и выезд (up, popin, msgin, slidein) — только с кривой из токенов."""
    bad = [u for u in found(r"animation:\s*(?:up|popin|msgin|slidein)\b[^;}\n]*") if "var(--ease-" not in u]
    assert bad == []


# внутри своей подложки или столбик диаграммы
SEGMENTS = (".sseg button", ".seg button", ".ov-cols")
# крупные плитки выбора — это карточки
TILES = (".ask button.opt", ".menu button", ".hgo button", ".ov-sum button", ".cnt button", ".br-seg button")


def test_controls_use_the_8px_radius():
    """Кнопки и поля — var(--radius-sm). Плитки-карточки — var(--radius-md), сегменты — свой внутренний радиус."""
    bad = []
    for name, text in CODE.items():
        for m in re.finditer(r'([^{}\n;`"\']{1,120})\{([^{}]*)\}', text):
            sel, body = m.group(1).strip(), m.group(2)
            r = re.search(r"border-radius:\s*([^;}]+)", body)
            if not r or not re.search(r"\bbutton\b|\binput\b|textarea|select|\.btn|\.tool\b|\.icon", sel):
                continue
            if any(s in sel for s in SEGMENTS):
                continue
            ok = ["var(--radius-sm)", "var(--radius-sm,8px)", "8px", "var(--radius-pill)", "50%", "0"]
            if any(s in sel for s in TILES):
                ok.append("var(--radius-md)")
            if r.group(1).strip() not in ok:
                bad.append(f"{name}: {sel[-60:]} → {r.group(1).strip()}")
    assert bad == []
