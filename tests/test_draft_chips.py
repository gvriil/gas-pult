"""Новый чат на телефоне: бейджики папки, модели и подключений переносятся, а не прячутся за правым краем."""

from pathlib import Path

INDEX = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def test_draft_chips_wrap_on_phone():
    line = next(x for x in INDEX.splitlines() if "max-width: 899px" in x and "#draftBar" in x)
    assert "flex-wrap: wrap" in line and "nowrap" not in line and "overflow-x" not in line
    assert ".dchip { flex: 0 1 auto; min-width: 0; }" in line      # длинное имя папки сжимается с многоточием
