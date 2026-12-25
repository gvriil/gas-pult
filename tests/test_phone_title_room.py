"""Телефон: на внутреннем экране шапка не сжимает заголовок («Подключения» → «Г»), T410."""
from pathlib import Path

CORE = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def test_title_has_room():
    assert ".titles { min-width: 8em; }" in CORE
    assert ".top:has(#backBtn:not([hidden])) :is(#tasksTop, #inboxBtn, #themeTop, #composeBtn)" in CORE
