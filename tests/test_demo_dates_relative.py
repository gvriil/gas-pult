"""Демо: даты сообщений — от сегодня, без жёстких дат (обзор 19.12)."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "demo.js").read_text()


def test_no_fixed_message_dates():
    assert "const dts = (s, base" in JS
    assert 'ts: "20' not in JS
