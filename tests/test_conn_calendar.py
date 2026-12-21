"""Google Календарь — карточка на connectcard: два шага со ссылкой, согласие строкой, одна главная кнопка."""
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/calkeys.js").read_text(encoding="utf-8")


def test_card_uses_connectcard():
    assert 'part("connectcard")' in SRC
    assert "c.steps(how)" in SRC and "c.agreeRow(" in SRC and "c.wireAgree(" in SRC and "c.human(" in SRC


# две ссылки: настройки Google и account.apple.com (карточка iCloud, 9e845264)
def test_direct_link_and_two_steps():
    assert "https://calendar.google.com/calendar/u/0/r/settings" in SRC
    assert SRC.count("link:") == 2 and "Секретный адрес в формате iCal" in SRC


def test_consent_inline_not_modal():
    assert "consentOk" not in SRC
    assert '.agree({ what: "calendar:" + kind' in SRC


def test_one_main_button_and_no_red_delete():
    assert 'class="btn cc-main"' in SRC
    assert "btn danger" not in SRC and 'class="btn ghost" type="button" data-ckdel' in SRC
