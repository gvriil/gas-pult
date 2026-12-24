"""UX-обзор lgd-1.35.0, «Подключения»: шапка на телефоне (T483), причина сбоя и что делать (T485)."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_top_bar_frees_title_on_phone_screens_t483():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert ".top:has(#backBtn:not([hidden])) #navBtn" in html and "body:not(.in-chat) #themeTop" in html


def test_failed_connection_explains_what_to_do_t485():
    js = (WEB / "js" / "connections.js").read_text(encoding="utf-8")
    assert "data-why" in js and "нажмите «Проверить все»" in js and "Нужно войти заново" in js
