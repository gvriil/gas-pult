"""Подсказка следующего сообщения — одна для всех агентов (владелец 24.12)."""

import time
from types import SimpleNamespace

import pytest

from gas_pult import harness, hints
from gas_pult.panel import projects as pp


@pytest.mark.parametrize("answer, want", [
    ("Готово. Начинать выкладку?", "Да"), ("Done. Shall I deploy?", "Yes"), ("Готово, всё выложено.", ""),
    ("Слить или подождать?", ""), ("Готово. Какой вариант берём?", ""), ("", "")])
def test_without_model_only_a_plain_yes(answer, want):
    assert hints.simple(answer) == want


@pytest.mark.parametrize("raw, want", [("«Да, начинай с голоса»", "Да, начинай с голоса"), ("", ""), ("а\nб", ""),
                                       ("<b>x</b>", ""), ("я" * 500, ""), ("/clear", "")])
def test_model_answer_is_checked(raw, want):
    assert hints.clean(raw) == want


def wait(h, answer, run):
    for _ in range(100):
        if got := h.get(answer, run):
            return got
        time.sleep(0.01)
    return ""


def test_model_is_asked_once_per_answer_and_failure_is_quiet():
    h, calls = hints.Hints(), []
    run = lambda q: calls.append(q) or "Да, начинай"  # noqa: E731
    assert h.get("Начинать?", run) == "" and wait(h, "Начинать?", run) == "Да, начинай"
    assert h.get("Начинать?", run) == "Да, начинай" and len(calls) == 1
    assert calls[0].startswith("<answer>")

    def bad(q):
        raise RuntimeError("нет модели")
    assert wait(h, "Готово. Продолжать?", bad) == "Да"


def test_same_function_for_every_agent(monkeypatch, tmp_path):
    panel = SimpleNamespace(tmux=SimpleNamespace(hint=lambda wid: "из строки Claude" if wid == "@1" else ""),
                            pult=SimpleNamespace(home_of=lambda w: None),
                            cfg=SimpleNamespace(owners=[1], data=tmp_path))
    monkeypatch.setattr(pp, "HINTS", hints.Hints())
    monkeypatch.setattr(pp.shutil, "which", lambda *a, **k: None)          # модели нет
    ask = pp.ProjectsPart.next_hint
    assert ask(panel, {"id": "@1", "path": "/p", "harness": "claude"}) == "из строки Claude"
    for name in harness.JOURNAL_ONLY:
        monkeypatch.setattr(type(harness.HARNESSES[name]), "last_answer", lambda self, *a, **k: "Готово. Продолжать?")
        assert ask(panel, {"id": "@2", "path": "/p", "harness": name}) == "Да", name
