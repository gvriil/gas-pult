"""Диктовка, плеер озвучки и терминал — общие классы кнопок (аудит 5.13, 5.16, 6.1, 6.3)."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
CORE = (WEB / "index.html").read_text()


def test_recbar_classes():
    assert 'class="icon-btn no"' in CORE and 'class="btn sm ok"' in CORE and 'class="btn quiet sm txt"' in CORE
    bug = (WEB / "js" / "bugreport.js").read_text()
    assert 'class="icon-btn no"' in bug and 'class="btn quiet sm txt"' in bug
    assert "border-radius" not in CORE.split("  .recbar button {", 1)[1].split("}", 1)[0]


def test_voice_and_terminal_classes():
    assert 'class="icon-btn vb"' in CORE and 'class="btn quiet sm vb rate"' in CORE
    assert 'class="btn ghost sm more"' in CORE
    assert 'class="btn ghost sm"' in (WEB / "js" / "tty.js").read_text()
