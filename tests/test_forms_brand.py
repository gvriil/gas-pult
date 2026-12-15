"""Бренд и короткое имя ссылки анкеты (владелец 23.11): анкета клиента Botsmith — без «Гаврилы» и pult; /q/<имя>."""

import json
import urllib.request

import pytest
from test_onboarding import FORM
from test_people_login import call, server  # noqa: F401

from gas_pult import onboarding

RAW = "<!doctype html><html><head><title>Анкета</title></head><body>\n<main></main>\n</body></html>".encode()


def test_brand_check_and_page():
    assert onboarding.check(FORM | {"brand": "botsmith"}) == []
    assert any("brand" in e for e in onboarding.check(FORM | {"brand": "acme"}))
    assert onboarding.page(RAW, FORM) == RAW                                   # gavrila — страница как была
    out = onboarding.page(RAW, FORM | {"title": "Опрос <x>"}, {"brand": "botsmith"}).decode()
    assert "<title>Опрос &lt;x&gt; — Botsmith</title>" in out
    assert 'og:title" content="Опрос &lt;x&gt; — Botsmith"' in out
    assert 'rel="icon" href="data:image/svg+xml' in out and 'class="brandbar"' in out and "botsmith.ru" in out
    low = out.lower()
    assert "гаврил" not in low and "pult" not in low
    assert onboarding.brand_of(FORM | {"brand": "botsmith"}, {"brand": "gavrila"}) == "gavrila"   # ссылка важнее


def test_alias_and_style(tmp_path):
    links = onboarding.Links(tmp_path)
    r = links.new("t", "Клиент")
    other = links.new("t", "Другой")
    links.style(r["id"], alias="med", brand="botsmith")
    assert links.get("med")["id"] == r["id"] and links.get(r["code"])["brand"] == "botsmith"
    for bad, msg in (("Med", "латиница"), ("m", "латиница"), ("new", "панелью")):
        with pytest.raises(ValueError, match=msg):
            links.style(other["id"], alias=bad)
    with pytest.raises(ValueError, match="занято"):
        links.style(other["id"], alias="med")
    with pytest.raises(ValueError, match="бренд"):
        links.style(r["id"], brand="acme")
    assert links.get("nope") is None and links.get("") is None
    links.draft("med", {"q1": "x"})
    assert links.get(r["code"])["draft"] == {"q1": "x"}
    links.style(r["id"], alias="")
    assert links.get("med") is None and links.get(r["code"])


def test_http_alias_brand_page(server, monkeypatch):  # noqa: F811
    panel, base = server
    (panel.cfg.data / "forms").mkdir(exist_ok=True)
    (panel.cfg.data / "forms" / "t.json").write_text(json.dumps(FORM, ensure_ascii=False))
    owner = panel.auth.issue(1)
    rid = call(base, "/api/q/new", {"form": "t", "client": "Клиент"}, owner)[1]["id"]
    onboarding.Links(panel.cfg.data).style(rid, alias="med", brand="botsmith")
    with urllib.request.urlopen(base + "/q/med") as resp:
        body = resp.read().decode()
        assert resp.status == 200 and "— Botsmith</title>" in body and "script-src 'sha256-" in resp.headers[
            "Content-Security-Policy"]
    assert "гаврил" not in body.lower()
    st, d, _ = call(base, "/api/q/med")
    assert st == 200 and d["form"]["title"] == FORM["title"] and not d["sent"]
    assert call(base, "/api/q/med/save", {"answers": {"q2": {"pick": ["офис"]}}})[0] == 200
    assert call(base, "/api/q/zz")[0] == 404


def test_lagoda_brand_tokens_csp_and_fonts(server):  # noqa: F811
    """Анкета по умолчанию — фирменный стиль «Лагоды»: токены без синего, шрифт Golos по строгой CSP, знаки <img>."""
    import colorsys
    import re
    from pathlib import Path

    panel, base = server
    (panel.cfg.data / "forms").mkdir(exist_ok=True)
    (panel.cfg.data / "forms" / "t.json").write_text(json.dumps(FORM, ensure_ascii=False))
    code = panel.forms_links.new("t", "ТЕСТ Лагода")["code"]
    with urllib.request.urlopen(base + f"/q/{code}") as resp:
        csp = resp.headers["Content-Security-Policy"]
        body = resp.read().decode("utf-8")
        assert resp.status == 200
        assert csp.startswith("default-src 'none';")
        assert "font-src 'self';" in csp and "font-src 'self' data:" not in csp
        assert "script-src 'sha256-" in csp and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    assert "/fonts/golos-cyr.woff2" in body and "/fonts/golos-lat.woff2" in body
    assert 'lagoda-mark-compact' in body and 'lagoda-nameplate' in body and 'lagoda-mark' in body
    assert "-dark.svg" in body and "<picture>" in body
    assert "#2f5bd3" not in body.lower() and "#8fb0ff" not in body.lower()

    q_html = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/q.html").read_text(encoding="utf-8")
    style = q_html[q_html.index("<style>"):q_html.index("</style>")]
    for h in re.findall(r"#[0-9A-Fa-f]{6}", style):
        hue, lt, sat = colorsys.rgb_to_hls(*(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        assert not (190 <= hue * 360 <= 260 and sat > .35 and .15 < lt < .9), f"синий цвет в q.html: {h}"

    for font_path in ("/fonts/golos-cyr.woff2", "/fonts/golos-lat.woff2"):
        with urllib.request.urlopen(base + font_path) as r:
            data = r.read()
            assert r.status == 200 and r.headers["Content-Type"] == "font/woff2" and data[:4] == b"wOF2"
