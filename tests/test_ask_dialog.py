"""Окно подтверждения — одно на все «Удалить / Отозвать / Отключить»: своё, а не системное confirm()."""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def test_confirm_danger_uses_own_sheet():
    body = INDEX.split("function confirmDanger", 1)[1].split("\n}", 1)[0]
    assert 'part("ask")' in body
    assert "confirm(" not in body and "showConfirm" not in body


def test_no_native_dialogs_left():
    for p in [WEB / "index.html", *(WEB / "js").glob("*.js")]:
        code = "\n".join(x for x in p.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("//"))
        assert not re.search(r"(?<![\w.$])(confirm|alert)\(", code), p.name


def test_ask_part_and_styles():
    js = (WEB / "js" / "ask.js").read_text(encoding="utf-8")
    assert "export function open" in js and "no.focus()" in js and "textContent" in js   # без innerHTML от текста
    css = (WEB / "css" / "components.css").read_text(encoding="utf-8")
    assert ".sheet.ask" in css and ".btn-danger" in css


def test_ask_is_above_every_screen():
    css = (WEB / "css" / "components.css").read_text(encoding="utf-8")
    ask_js = (WEB / "js" / "ask.js").read_text(encoding="utf-8")
    brief_js = (WEB / "js" / "brief.js").read_text(encoding="utf-8")
    assert ".sheet-bg.ask-bg { z-index: 90; }" in css and "ask-bg" in ask_js
    assert "z-index: 60" in brief_js                                       # «Сегодня» ниже окна подтверждения
