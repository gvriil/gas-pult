"""Аудит Antigravity, раздел 9 «Настройки»: красная — только удаление и потеря ключа; кнопки листов по содержимому."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def js(name: str) -> str:
    return (WEB / "js" / name).read_text(encoding="utf-8")


def test_no_red_for_non_deleting_items():
    assert 'data-em="remove" class="danger"' not in js("email.js")
    assert 'label: "Отключить", icon: "power", danger: true' not in js("people.js")
    assert "danger: p.live" not in js("lab.js")
    assert 'label: "Аннулировать", icon: "x", danger: true' not in js("billing.js")


def test_revoking_keys_stays_red():
    links = js("focuslinks.js")
    assert links.count('label: "Отозвать') >= 2 and "danger: true" in links


def test_sheet_buttons_by_content():
    assert " wide" not in js("confirm.js") and "width:calc(100% - 32px)" not in js("confirm.js")
    assert " wide" not in js("invite.js") and " wide" not in js("spacelink.js")
    assert "width: 100%; margin: 6px 0 0" not in js("focusdev.js")
    core = (WEB / "index.html").read_text(encoding="utf-8")
    focus = core.split(".focus-exp button {", 1)[1].split("}", 1)[0]
    assert "min-height: 36px" in focus
