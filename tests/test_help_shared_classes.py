"""Справка «Подсказать»: чипы, тур и «Помогло» — общие классы .btn.quiet.sm, .btn.ghost.sm, .icon-btn (аудит 11.3)."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_help_uses_shared_classes():
    core = (WEB / "index.html").read_text()
    sheets = (WEB / "js" / "sheets.js").read_text()
    assert '<button class="btn quiet sm" data-chip=' in core
    assert 'class="icon-btn hfb"' in core
    assert 'class="btn ghost sm htour"' in sheets
    assert "dashed" not in core.split(".sheet.help .htour {", 1)[1].split("}", 1)[0]
