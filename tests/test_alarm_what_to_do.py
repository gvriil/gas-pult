"""У тревожных подписей — что сделать (обзор 19.12, E)."""
import json
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_hints():
    assert 'class="m ov-do"' in (WEB / "js" / "overview.js").read_text()
    for lang in ("ru", "en"):
        d = json.loads((WEB / "i18n" / f"{lang}.json").read_text())
        assert d["ov.do.att"] and d["ov.do.first"]
    assert "Красная точка" in (WEB / "js" / "subs.js").read_text()
