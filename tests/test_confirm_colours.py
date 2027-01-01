"""Цвет подтверждения: «Остановить» — контур опасности; отключить человека и отвязать почту — обычные."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_confirm_colours():
    assert '{ yes: LT("stop.yes", "Остановить"), danger: true }' in (WEB / "index.html").read_text()
    assert '{ danger: false, yes: "Отключить" }' in (WEB / "js" / "people.js").read_text()
    assert '{ danger: false, yes: "Отвязать" }' in (WEB / "js" / "email.js").read_text()
