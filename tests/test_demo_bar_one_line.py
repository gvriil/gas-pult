"""Плашка демо на телефоне — одна строка, подробности по нажатию (решение штаба 19.12)."""
from pathlib import Path

CORE = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text()


def test_one_line():
    assert "#demoBar > span { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;" in CORE
    assert '$("demoBar").classList.toggle("open")' in CORE
