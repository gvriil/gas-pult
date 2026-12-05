"""GAS-20: значок вкладки — svg и png 32, apple-touch-icon 180; отдаются без входа, ссылки — в панели и страницах.
20.11: знак K3 — файлы в web/brand/ (brand.py), 192/512 — манифест. 06.12: ладья «Лагода» — файлы комплекта владельца
(favicon 16/32/48 и .ico, значки на белой подложке — одни для обеих тем), ссылки панели — с меткой brand.ICON_V."""

import struct
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from gas_pult import webapp
from gas_pult.config import Config

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
BR = WEB / "brand"


def size(png: bytes) -> tuple[int, int]:
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", png[16:24])


def test_files_and_links():
    for s in (16, 32, 48):
        assert size((BR / f"favicon-{s}.png").read_bytes()) == (s, s)
    assert (BR / "favicon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"          # настоящий ICO: 16/32/48
    assert size((BR / "favicon-32-dark.png").read_bytes()) == (32, 32)
    assert size((BR / "apple-touch-180.png").read_bytes()) == (180, 180)
    assert size((BR / "icon-192.png").read_bytes()) == (192, 192)
    assert size((BR / "icon-512.png").read_bytes()) == (512, 512)
    fav = (BR / "favicon.svg").read_text()
    assert "<svg" in fav[:200] and "#D71920" in fav.upper()                      # знак ладьи (файл комплекта как есть)
    for f in ("gavrila-mark.svg", "gavrila-lockup.svg"):
        assert 'fill="currentColor"' in (BR / f).read_text(), f
    from gas_pult import brand
    for page in ("index.html", "offer.html", "terms.html"):
        t = (WEB / page).read_text(encoding="utf-8")
        v = brand.ICON_V if page == "index.html" else ""
        assert f'rel="icon" href="/favicon.svg{v}"' in t, page
        assert f'rel="apple-touch-icon" href="/apple-touch-icon.png{v}"' in t, page


def test_served_without_login(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(webapp.Panel(Config(token="1:T", owners=[1]))))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        for path, ctype in (("/favicon.svg", "image/svg+xml"), ("/favicon-32.png", "image/png"),
                            ("/apple-touch-icon.png", "image/png"), ("/favicon.ico", "image/x-icon"),
                            ("/favicon-16.png", "image/png"), ("/favicon-48.png", "image/png"),
                            ("/brand/lagoda-mark.svg", "image/svg+xml"),
                            ("/brand/lagoda-logo-horizontal.svg", "image/svg+xml"),
                            ("/favicon-32-dark.png", "image/png"), ("/icon-192.png", "image/png"),
                            ("/icon-512.png", "image/png"), ("/brand/gavrila-mark.svg", "image/svg+xml")):
            with urllib.request.urlopen(base + path) as r:
                assert r.status == 200 and r.headers["Content-Type"] == ctype
                assert "max-age" in r.headers["Cache-Control"]
                assert r.read()
    finally:
        srv.shutdown()


def test_mark_in_panel():
    """Ладья (06.12): lagoda-mark.svg, мелко — lagoda-mark-compact.svg; цвета знака по теме не меняются — на тёмном
    белая плашка (README комплекта); без векторов в ядре; три места; на входе — горизонтальный логотип картинкой."""
    t = (WEB / "index.html").read_text(encoding="utf-8")
    assert t.count('<span class="gmark ') == 3 and '<symbol id="gmk' not in t
    assert "url(/brand/lagoda-mark.svg) center / contain no-repeat" in t and "ladeya-mark" not in t
    assert ".nmark, .tmark { background-image: url(/brand/lagoda-mark-compact.svg); }" in t
    assert ':root[data-theme="dark"] .gmark { background-color: #FFFFFF;' in t
    for s in (16, 32, 48):
        assert f'href="/favicon-{s}.png{brand_v()}" sizes="{s}x{s}" type="image/png"' in t
    js = (WEB / "js" / "loginlook.js").read_text(encoding="utf-8")
    assert "url(/brand/lagoda-logo-horizontal.svg)" in js and "ladeya-mark" not in js and "lg-mono" not in js


def brand_v():
    from gas_pult import brand
    return brand.ICON_V


def test_manifest_icons():
    from gas_pult import brand
    src = [i["src"] for i in brand.manifest()["icons"]]
    bare = [u.split("?")[0] for u in src]
    assert "/icon-192.png" in bare and "/icon-512.png" in bare and "/apple-touch-icon.png" in bare
    assert all(u.split("?")[0] in brand.ICONS and u.endswith(brand.ICON_V) for u in src)
