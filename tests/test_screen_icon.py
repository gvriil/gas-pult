"""«Экран» — значок в шапке справа с точкой «идёт работа»; вкладок «Переписка / Экран» больше нет."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
TOUR = (WEB / "js" / "tourdata.js").read_text(encoding="utf-8")


def test_no_chat_screen_tabs():
    assert 'id="tabsBar"' not in INDEX and '<button data-tab=' not in INDEX and "Переписка</" not in INDEX
    assert '$("tabs")' not in INDEX
    assert '"target": "tabs"' not in TOUR                                   # шага тура про вкладки нет


def test_screen_button_in_header_for_every_width():
    assert '$("screenBtn").hidden = v !== "session";' in INDEX               # не только на телефоне
    assert 'id="screenBtn"' in INDEX.split('id="chatMoreBtn"', 1)[0]         # в шапке, до «⋯»
    phone = [x for x in INDEX.splitlines() if "@media (max-width" in x and "#screenBtn" in x]
    assert not [x for x in phone if "display: none" in x]                    # и на телефоне (владелец 24.12)


def test_dot_when_work_is_running():
    dot = INDEX.split("#screenBtn.busy::after", 1)[1][:260]
    assert "border-radius: 50%" in dot and "var(--status-running)" in dot
    assert '$("screenBtn").classList.toggle("busy", /\\brun\\b/.test(cls))' in INDEX
