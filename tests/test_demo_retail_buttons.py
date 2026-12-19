"""Демо ритейла и бизнес-демо: кнопки на ролях — 44 px, 14/500; не во всю ширину в ритейле."""

from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js"


def test_retail_buttons_by_content():
    rt = (JS / "retail.js").read_text(encoding="utf-8")
    base = rt.split("#rt button.rt-b {", 1)[1].split("}", 1)[0]
    assert "width: auto" in base and "font-weight: 500" in base and "font-size: 14px" in base
    assert "min-height: 52px" not in rt and "min-height: 48px" not in rt.split("#rt button.rt-sec-b", 1)[1][:60]


def test_biz_demo_answer_buttons_44():
    demo = (JS / "demo.js").read_text(encoding="utf-8")
    assert "min-height: 52px; border: 0" not in demo and "min-height: 48px; border-radius: 8px" not in demo
    opt = demo.split("body.biz-demo #simple .s-ask .scn-opt {", 1)[1].split("}", 1)[0]
    assert "min-height: 44px" in opt and "font-weight: 500" in opt and "font-size: 14px" in opt
