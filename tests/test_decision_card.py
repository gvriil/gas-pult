"""Карточка решения и словарь терминов (решение владельца 0012, п. 5.2–5.3): поля карточки — в задаче «Решение»,
только добавлением; кнопки Да / Нет / Позже с датой / Доработать; ответ записывается в задачу; термины нажимаются."""
from pathlib import Path

from gas_pult import tasks

JS = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/decision.js").read_text(encoding="utf-8")
TASKS_JS = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/tasks.js").read_text(encoding="utf-8")


def test_card_fields_kept_by_server():
    d = tasks.clean({"title": "Включить Метрику", "why": "видеть визиты", "if_yes": "сольём", "if_no": "ждём",
                     "if_later": "через неделю", "wait": "нет данных", "recommend": "да", "risk": "нет", "undo": "да",
                     "evidence": "PR #429 — https://example.com/429\nCI — https://example.com/ci", "answer": "Да"})
    assert d["evidence"].count("\n") == 1 and d["why"] == "видеть визиты" and d["answer"] == "Да"


def test_buttons_answer_recorded_later_needs_date():
    for s in ('data-a="yes"', 'data-a="no"', 'data-a="later"', 'data-a="rework"', "answer_at", "Доказательства"):
        assert s in JS
    assert "«позже» без даты не записываем" in JS and "prompt(" not in JS.replace("prompt() в Telegram", "")
    assert 'part("decision")' in TASKS_JS


def test_clarify_card_has_no_yes():
    assert tasks.clean({"title": "x", "clarify": "что хотели от площадки"})["clarify"] == "что хотели от площадки"
    yes = 'data-a="yes">${tr("Да", "Yes")}</button>'                   # акцент — по рекомендации (T673)
    assert 'const answers = t.clarify ? "" :' in JS and yes in JS   # T476
    assert "const extra = t.clarify ? [] :" in JS                                # и без вариантов, закрывающих карточку


def test_glossary_terms_and_owner_action():
    for term in ("PR", "ревью", "CI", "ветка", "слить", "деплой", "каркас", "блокер", "backlog"):
        assert f'"{term}": [' in JS
    assert "Что нужно от вас" in JS and 'class="gl"' in JS
