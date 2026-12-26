"""Карточка задачи проще: второстепенное — в «Ещё…» (T559)."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "tasks.js").read_text(encoding="utf-8")


def test_more_sheet():
    assert 'label: "Ещё…", icon: "more"' in JS and "const SECOND = /^(Отметить «Срочно»" in JS
    main = JS.split("function taskSheet(t, ret) {", 1)[1].split("const more = () =>", 1)[0]
    assert "KIND_T[t.kind], t.due" not in main       # вид и «поставил» ушли из строки статуса
