"""Тесты PR 1 («Лагода» v2): раздача /css/*, разгрузка index.html, иконки, фикс tty data-tmore и уборка Ладэ."""

import gzip
import re
import urllib.error
import urllib.request
from pathlib import Path

from test_project_chats import server as server

from gas_pult import brand, webapp

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "css" / "components.css").read_text(encoding="utf-8")
TTY = (WEB / "js" / "tty.js").read_text(encoding="utf-8")
LOOK = (WEB / "js" / "look.js").read_text(encoding="utf-8")


def _get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_css_served_with_gzip_and_etag(server):
    _p, base, *_ = server
    st, h, body = _get(base + "/css/components.css")
    assert st == 200 and h["Content-Type"].startswith("text/css") and body == CSS.encode()
    st, h, gz = _get(base + "/css/components.css", {"Accept-Encoding": "gzip"})
    assert h["Content-Encoding"] == "gzip" and gzip.decompress(gz) == CSS.encode()
    assert _get(base + "/css/components.css", {"If-None-Match": h["ETag"]})[0] == 304
    for bad in ("/css/../webapp.py", "/css/nope.css", "/css/Components.css"):
        assert _get(base + bad)[0] == 404, bad


def test_index_has_headroom_and_links_components_css():
    assert '<link rel="stylesheet" href="/css/components.css">' in INDEX
    assert len(INDEX.encode("utf-8")) < 760_000
    assert (WEB / "js" / "scenarios.js").is_file()
    assert 'part("scenarios")' in INDEX


def test_icons_no_duplicate_keys_no_svg_text_and_aliases_alive():
    m = re.search(r"const P = \{(.*?)\n\};", INDEX, re.S)
    assert m, "словарь иконок P не найден"
    body = m.group(1)
    keys = re.findall(r"^\s*([a-z0-9_]+):", body, re.M)
    assert len(keys) == len(set(keys)), f"дубли ключей в P: {[k for k in keys if keys.count(k) > 1]}"
    assert "<text" not in body
    for req in ("wrap", "archive", "grid", "puzzle", "spark", "play", "pause", "burger", "up"):
        assert req in keys, req
    assert "P.lines = P.burger" in INDEX and "P.send = P.up" in INDEX


def test_tty_history_button_not_shadowed_by_tab_menu():
    assert "data-tmore" not in TTY
    assert "data-tab-menu" in TTY and "data-tolder" in TTY
    assert 'ic("wrap")' in TTY


def test_old_ladeya_highlighter_removed():
    assert "Ладэ" not in LOOK and "paintText" not in LOOK
    assert brand.paint_html("<p>Лагода</p>") == "<p>Лагода</p>"
    assert webapp.CSS_PATH.fullmatch("/css/components.css")
