"""Ядро худеет: голос, «Подключения», вход/фокус-ссылка, проверка Claude — в js/-частях (запас ≥ 30 КБ)."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
CORE = (WEB / "index.html").read_text(encoding="utf-8")


def test_core_has_only_stubs():
    for name, part in (("renderVoice", "voicecards"), ("openVoiceSheet", "voicecards"), ("connectorView", "connviews"),
                       ("mcpForm", "connviews"), ("modulesView", "connviews"), ("oidcSheet", "accountviews"),
                       ("focusLink", "accountviews"), ("setupSheet", "setupviews"), ("setupAct", "setupviews")):
        assert f'part("{part}")' in CORE.split(f"function {name}(")[1][:300]
        assert f"function {name}(" in (WEB / "js" / f"{part}.js").read_text(encoding="utf-8")


def test_core_size_has_margin():
    assert len(CORE.encode()) <= 730_000       # потолок 760 000; запас ≥ 30 КБ (21.12: ядро вынесено до 697,7 КБ)
