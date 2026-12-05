"""Владелец 06.12: Boita — только на меню (шрифт пробный, риск лицензии принял владелец 06.12). Файлы шрифтов в
публичный репозиторий и в образ не входят: сервер отдаёт их только из <данные>/local-fonts. Нет файла — 204 (стиль)
или 404, и страница остаётся на Golos."""
import urllib.error
import urllib.request

from test_people_login import server  # noqa: F401

from gas_pult import brand  # noqa: F401


def status(base, path):
    try:
        with urllib.request.urlopen(base + path) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, b"", {}


def test_no_files_404_and_no_font_in_repo(server):  # noqa: F811
    _, base = server
    assert status(base, "/local-fonts/brand.css")[0] == 204  # нет файла: Golos
    assert status(base, "/local-fonts/Boita-Regular.woff2")[0] == 404
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    skip = {".git", "node_modules", "venv"}
    fonts = [p for p in root.rglob("*") if p.suffix in {".woff", ".woff2", ".ttf", ".otf"} and not skip & set(p.parts)]
    assert not fonts, fonts                                         # ни одного файла шрифта в репозитории


def test_served_from_data_dir_only(server):  # noqa: F811
    p, base = server
    d = p.cfg.data / "local-fonts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "brand.css").write_text('@font-face{font-family:"Brand Text";src:url(/local-fonts/Boita-Regular.woff2)}')
    (d / "Boita-Regular.woff2").write_bytes(b"wOF2")
    code, body, h = status(base, "/local-fonts/brand.css")
    assert code == 200 and b"Brand Text" in body and h["Content-Type"].startswith("text/css")
    assert status(base, "/local-fonts/Boita-Regular.woff2")[2]["Content-Type"] == "font/woff2"
    for bad in ("/local-fonts/../config.toml", "/local-fonts/%2e%2e/x.css", "/local-fonts/a/b.css",
                "/local-fonts/x.exe"):
        assert status(base, bad)[0] in (404, 400), bad


def test_font_only_on_menu():
    """Boita ставится только на меню: правило .bf-menu — #nav, #rail, .menu; весь интерфейс и заголовки не трогаем."""
    from pathlib import Path
    t = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/look.js").read_text(encoding="utf-8")
    assert 'html.bf-menu :is(#nav, #rail, .menu) { font-family: "Brand Text"' in t
    assert "html.bf-ui" not in t and "html.bf-head" not in t
    assert 'classList.add("bf-menu")' in t
