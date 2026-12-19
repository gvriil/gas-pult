"""Основная кнопка — чернильная, как «Отправить»; не акцент бренда (решение штаба 19.12)."""
from pathlib import Path

CORE = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text()


def test_btn_is_ink():
    base = CORE.split("  .btn { display: inline-flex;", 1)[1].split("}", 1)[0]
    assert "background: var(--text-primary); color: var(--bg-canvas)" in base and "accent-primary" not in base
