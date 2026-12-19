"""Кнопка темы — .icon-btn, «Прослушать» — .btn.quiet.sm без своего размера (решение штаба 19.12)."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_roles():
    assert 'b.className = "icon-btn"' in (WEB / "js" / "themebtn.js").read_text()
    core = (WEB / "index.html").read_text()
    assert "min-height: 32px; padding: 0 10px; gap: 4px; font-weight: 500;" not in core
    assert '<button class="btn quiet sm" data-say=' in core
