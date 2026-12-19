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
    assert ".sheet.ask" in css and "btn-danger" not in css and "btn-filled" not in css


def test_ask_uses_button_roles_and_red_only_for_loss():
    js = (WEB / "js" / "ask.js").read_text(encoding="utf-8")
    assert 'class="btn ghost" data-no' in js and 'class="btn" data-yes' in js
    assert 'yes.classList.toggle("danger", bad)' in js and "удал|отзов|отключ|убра|отвяз" in js


def test_ask_is_above_every_screen():
    css = (WEB / "css" / "components.css").read_text(encoding="utf-8")
    ask_js = (WEB / "js" / "ask.js").read_text(encoding="utf-8")
    brief_js = (WEB / "js" / "brief.js").read_text(encoding="utf-8")
    assert ".sheet-bg.ask-bg { z-index: 90; }" in css and "ask-bg" in ask_js
    assert "z-index: 60" in brief_js                                       # «Сегодня» ниже окна подтверждения


def test_ask_alts_and_owner_delete_flows_use_one_dialog():
    """T188: у владельца чат и проект удаляются тем же окном, что в пространствах; «перенести чаты» — ссылка."""
    js = (WEB / "js" / "ask.js").read_text(encoding="utf-8")
    assert "opt.alts" in js and "linkish" in js and "textContent = a.label" in js
    chat = (WEB / "js" / "chatdel.js").read_text(encoding="utf-8")
    proj = (WEB / "js" / "projdelete.js").read_text(encoding="utf-8")
    assert "confirmDanger(" in chat and "Он будет в корзине 30 дней" in chat and "confirmed: true" in chat
    body = proj.split("export async function del", 1)[1].split("function moveStep", 1)[0]
    assert "confirmDanger(" in body and "со всеми чатами" in body and "alts:" in body and "sSheet(" in body
    assert 'data-pdel="keep"' not in proj                                                    # трёх кнопок больше нет
