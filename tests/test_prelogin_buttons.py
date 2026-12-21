"""Экраны до входа: кнопки по содержимому; смысл согласия не менялся."""

import re
from pathlib import Path

_JS = Path(__file__).resolve().parents[1] / "src/gas_pult/web/js"
MOVED = "".join((_JS / f"{n}.js").read_text(encoding="utf-8")   # вынесено из ядра
                for n in ("spaceviews", "tourrun", "focusviews", "connviews", "voicecards", "accountviews",
                          "setupviews"))

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8") + MOVED


def rule(sel: str) -> str:
    return re.search(r"(?m)^\s*" + re.escape(sel) + r" \{([^}]*)\}", INDEX).group(1)


def test_terms_and_persona_buttons_in_a_row_by_content():
    assert '<div class="btn-row"><button class="btn" id="termsOk">' in INDEX and "termsOut" in INDEX
    assert '<div class="btn-row"><button class="btn ghost" id="personaBack">' in INDEX
    assert "display: flex; flex-wrap: wrap" in rule(".btn-row")


def test_privacy_and_country_not_full_width():
    pv = (WEB / "js" / "privacy.js").read_text(encoding="utf-8")
    assert "width: 100%" not in pv.split(".pv-box .btn {", 1)[1].split("}", 1)[0]
    assert 'id="ccGo" style=' not in (WEB / "js" / "country.js").read_text(encoding="utf-8")


def test_privacy_consent_still_required():
    js = (WEB / "js" / "privacy.js").read_text(encoding="utf-8")
    assert 'id="pvGo" disabled>Продолжить' in js                     # «Продолжить» неактивна, пока нет согласия


def test_login_links_quiet_and_by_content():
    link, alt = rule(".linkbtn"), rule("#login .inv-alt")
    assert "var(--accent-primary)" not in link and "font-weight: 500" in link
    assert "width: auto" in alt and "width: 100%" not in alt and "font-weight: 500" in alt
