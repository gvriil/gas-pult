"""Статус карточки сессии — полоса слева, без рамки и заливки (решение штаба 19.12)."""
from pathlib import Path

CORE = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text()


def test_stripe_only():
    assert ".card.s-approval { border-color" not in CORE
    assert ".card.s-approval::before { background: var(--status-approval); }" in CORE
