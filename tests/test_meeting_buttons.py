"""Протокол встречи (js/meeting.js): кнопки на ролях, без своих размеров, рамок и заливок."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
JS = (WEB / "js" / "meeting.js").read_text(encoding="utf-8")


def test_no_local_button_overrides():
    tools = JS.split(".mt-tools .btn", 1)[1].split("}", 1)[0]
    assert "flex: 1 1 0" not in tools and "font-size" not in tools
    assert ".mt-bg .btn:not(.ghost)" not in JS and "button.btn { width: auto; border: 1px solid" not in JS
    player = JS.split(".mt-player .btn", 1)[1].split("}", 1)[0]
    assert "min-height: 40px" not in JS and "min-height" not in player


def test_task_button_is_small_secondary():
    assert 'class="btn ghost sm" type="button" data-task=' in JS
