"""Аудит Antigravity, остаток разделов 2, 3, 7: вес 500, кнопки по содержимому, одна главная на экране."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def block(sel: str) -> str:
    return INDEX.split(sel + " {", 1)[1].split("}", 1)[0]


def test_bars_and_cards_by_content():
    assert "font-weight: 700" not in block(".pvbar button") and "min-height: 36px" in block(".pvbar button")
    assert "flex: 1 1 150px" not in block(".costbar .acts .btn") and "flex: 1 1 140px" not in block(".setup .acts .btn")
    assert "min-height: 32px" in block("button.chip") and "font-weight: 600" not in block(".nav-new")


def test_yes_is_brand_main_and_email_has_one_main():
    assert "var(--status-approval)" not in block(".s-yc .scn-opt.yes")
    assert '$("emSend").classList.add("ghost")' in INDEX and '$("emSend").classList.remove("ghost")' in INDEX


def test_connect_service_button_is_role():
    assert 'class="btn ghost" type="button" data-ask="1"' in (WEB / "js" / "sconnect.js").read_text(encoding="utf-8")
