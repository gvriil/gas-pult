"""Аудит, разделы 6 «Терминал» и 10 «Разделы»: 36 px, вес 500, красного нет там, где ничего не удаляется."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def src(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_sections_buttons_36():
    assert "min-height: 36px" in src("js/board.js").split(".bd .acts button {", 1)[1].split("}", 1)[0]
    assert "min-height: 36px" in src("js/system.js").split(".sys .go {", 1)[1].split("}", 1)[0]
    assert "font-weight: 600" not in src("js/spend.js").split(".spend .sseg button.on {", 1)[1].split("}", 1)[0]


def test_terminal_keys_and_bar_neutral():
    css = src("css/components.css")
    assert "font-weight: 600" not in css.split(".keys button {", 1)[1].split("}", 1)[0]
    assert "status-danger" not in css.split(".keys .ctrlc {", 1)[1].split("}", 1)[0]
    bar = src("index.html").split(".termbar button {", 1)[1].split("}", 1)[0]
    assert "min-height: 36px" in bar and "radius-pill" not in bar and "font-weight: 500" in bar


def test_closing_terminal_not_red():
    assert 'label: "Завершить эту вкладку", icon: "x", danger' not in src("js/tty.js")
    assert 'class="btn ghost danger" id="twKill"' not in src("js/term.js")
    assert 'label: "Снять отладчик", icon: "power", danger' not in src("js/debugterm.js")
