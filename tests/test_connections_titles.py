"""T719: названия плиток «Подключений» — до двух строк, у полосы разделов — тающий край."""
import pathlib

JS = pathlib.Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "connections.js"


def test_titles_wrap_and_strip_fades():
    s = JS.read_text(encoding="utf-8")
    line = next(x for x in s.splitlines() if x.startswith(".cn-cat .tile .tl-head .tl-title"))
    assert "nowrap" not in line and "-webkit-line-clamp: 2" in line
    jump = next(x for x in s.splitlines() if x.startswith(".cn-jump {"))
    assert "mask-image" in jump
