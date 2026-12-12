"""PR 6: единый логотип (без дубля и с уменьшенным размером),
переработанное «Состояние подключений» и единый стиль подменю."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "css" / "components.css").read_text(encoding="utf-8")
CONNHEALTH = (WEB / "js" / "connhealth.js").read_text(encoding="utf-8")
MESSENGERS = (WEB / "js" / "messengers.js").read_text(encoding="utf-8")
CALKEYS = (WEB / "js" / "calkeys.js").read_text(encoding="utf-8")
AGY = (WEB / "js" / "agy.js").read_text(encoding="utf-8")


def test_logo_single_instance_and_refined_size():
    assert 'const isSub = v !== "sessions" || inProj' in INDEX
    assert 'integrations: "Подключения"' in INDEX
    assert '.brand-nameplate[data-script="ru"] {\n  width: clamp(54px, 3.65em, 78px);' in CSS
    assert ".nav-h .brand-text::after" in CSS


def test_connhealth_redesigned_with_logos_grouping_and_native_reconnect():
    assert 'part("logos")' in CONNHEALTH
    assert "Требуют внимания" in CONNHEALTH
    assert "Проверены и работают" in CONNHEALTH
    assert "Ожидают первого вызова" in CONNHEALTH
    assert "openNativeReconnect" in CONNHEALTH
    assert "ch-more" in CONNHEALTH and ".ch-more" in CSS
    assert ".ch-grid" in CSS and ".ch-row.ch-attn" in CSS


def test_nested_submenus_unified_with_logos_and_tl_head():
    assert '<div class="tl-head">' in MESSENGERS
    assert '<details class="xp-cli">' in MESSENGERS
    assert '<div class="tl-head">' in CALKEYS and '"gcal"' in CALKEYS
    assert "ensureLogos()" in AGY
