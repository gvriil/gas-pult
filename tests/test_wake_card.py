"""Карточка «Чат не проснулся»: главная «Разбудить снова», вторичная «Сменить модель», причина — по-человечески."""

from pathlib import Path

INDEX = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def card() -> str:
    return INDEX.split("function wakeCard", 1)[1].split("\n}\n", 1)[0]


def test_buttons_are_roles_not_danger():
    c = card()
    assert 'class="btn" data-rewake' in c and "Разбудить снова" in c
    assert 'class="btn ghost" data-askswitch' in c and "danger" not in c
    assert ".ask .ask-acts .btn { width: auto" in INDEX                 # в ряд по содержимому, не во всю ширину


def test_reason_is_human_and_technical_goes_under_details():
    c = card()
    assert "toUpperCase()" in c and "Подробнее" in c and "<pre>${esc(raw)}</pre>" in c
    assert "Чат не проснулся. ${esc(why)}" not in INDEX                 # прежней склейки с маленькой буквы больше нет
