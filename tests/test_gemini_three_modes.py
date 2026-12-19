"""Gemini 21.11, топ-15 №7: подписи «Быстро / Обычно / Глубоко» в чате и в новом чате (словарь MODES). Выбор — один лист
модели и усилия для всех (19.12): отдельный лист режимов убран."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"


def test_one_sheet_for_everyone():
    """19.12: «должно быть унифицировано у всех» — отдельного листа режимов нет, модель и усилие — один лист."""
    js = (WEB / "js/picker.js").read_text(encoding="utf-8")
    assert "openModes" not in js and "Точнее…" not in js
    assert js.count("choiceSheet(") >= 3
    assert 'export const MODES = [["low", "Быстро",' in js                                # MODES — для подписей чата


def test_labels_in_new_chat_and_chat_row():
    nc = (WEB / "js/newchat.js").read_text(encoding="utf-8")
    assert 'const MODE_T = { low: "Быстро", medium: "Обычно", high: "Глубоко" }' in nc
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert '["Быстро", "Обычно", "Глубоко"][k]' in page
    assert 'mode = !dev() && (s?.harness || "claude") === "claude"' in page
