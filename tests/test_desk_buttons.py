"""«Браузер агентов» и полоса демо: у текстовых кнопок есть стиль, высоты едины, без жирного 600."""

from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js"


def test_desk_text_buttons_have_base_style_and_one_height():
    d = (JS / "desktop.js").read_text(encoding="utf-8")
    text_btn = d.split(".desk-t {", 1)[1].split("}", 1)[0]
    assert ".desk-t { display: inline-flex" in d and "min-height: 36px" in text_btn
    assert ".desk-b { flex: none; min-width: 36px; height: 40px" in d
    assert ".desk-compact .desk-bar .desk-b { height: 40px; }" not in d
    assert ".desk-keys .desk-b { height: 38px; }" not in d
    foot = d.split(".desk-tabs-f .desk-b {", 1)[1].split("}", 1)[0]
    on = d.split(".desk-tabs-f .desk-b.on", 1)[1].split("}", 1)[0]
    assert "font-size: 15px" not in foot and "font-weight: 600" not in on


def test_demo_video_buttons_by_role():
    v = (JS / "demovideo.js").read_text(encoding="utf-8")
    assert "font-weight: 600" not in v and "min-height: 36px" in v
