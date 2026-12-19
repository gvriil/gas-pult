"""Аудит Antigravity, раздел 11 «Модули и помощник»: кнопки по содержимому, вес 500, радиус 8, ссылки нейтральные."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def src(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_module_card_and_scenarios():
    assert 'class="btn ghost" data-mopen=' in src("js/sheets.js")
    css = src("css/components.css")
    assert "var(--accent-primary)" not in css.split(".scn-link {", 1)[1].split("}", 1)[0]
    assert ".scn-nav .btn { flex: 0 0 auto; margin: 0; }" in css


def test_help_tour_clipdiag():
    core = src("index.html")
    assert "radius-md" not in core.split(".sheet.help .hgo button {", 1)[1].split("}", 1)[0]
    assert "border-radius: 50%" not in core.split(".sheet.help .hfb {", 1)[1].split("}", 1)[0]
    assert ".tour-offer .acts .btn { flex: 0 0 auto;" in core
    assert "padding: 0 18px" not in src("js/ladtour.js").split(".lt-card .btn {", 1)[1].split("}", 1)[0]
    clip = src("js/clipdiag.js").split("button.main{", 1)[1].split("}", 1)[0]
    assert "width:100%" not in clip and "font-weight:600" not in clip
