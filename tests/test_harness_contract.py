"""Обязательный контракт любого агента пульта (спецификация «На автопилоте», п. 2.5): новый адаптер в ``HARNESSES``
без этих свойств не проходит. Здесь — пункты, нужные, чтобы не терять сообщения и не путать чаты; остальные
(``timeline``, ``detect_pause``, «Завершённые», память) добавляются сюда же на следующих этапах."""

from pathlib import Path

import pytest

from gas_pult import harness

SCREENS = Path(__file__).parent / "fixtures" / "ready_screens"
NAMES = sorted(harness.HARNESSES)
SID = "11111111-1111-4111-8111-111111111111"


def lines(name: str) -> list[str]:
    """Экран, как его отдаёт ``tmux.screen`` — без пустых строк."""
    return [x.rstrip() for x in (SCREENS / f"{name}.txt").read_text(encoding="utf-8").splitlines() if x.strip()]


@pytest.mark.parametrize("name", NAMES)
def test_ready_only_with_input_box(name):
    """1. Не принимает вставку, пока не готов к вводу."""
    h = harness.HARNESSES[name]
    assert h.input_box(lines(f"{name}_ready")) == "" and h.is_ready(lines(f"{name}_ready"))
    assert not h.is_ready([]) and h.READY_WAIT >= 40
    for f in SCREENS.glob(f"{name}_*.txt"):
        if f.stem.rsplit("_", 1)[1] in ("starting", "dialog", "login", "approval"):
            assert not h.is_ready(lines(f.stem)), f.stem


def test_ready_box_keeps_draft():
    rule = "─" * 40
    agy = harness.HARNESSES["antigravity"]
    draft = agy.input_box([rule, "> мой текст", "  вторая строка", rule, "? for shortcuts"])
    assert draft == "мой текст\n  вторая строка"
    assert agy.input_box(lines("antigravity_busy")) == ""                   # занят — ввод принимает (в очередь)
    codex = harness.HARNESSES["codex"]
    assert codex.input_box(["› Сделай отчёт", "  GPT · ~/p"]) == "Сделай отчёт"
    foot = ["  GPT · ~/p", "  ← for agents · ? for shortcuts        ⚠ 4 warnings · f2 to view"]
    assert codex.input_box(["• Готово", "› Сделай отчёт", "  за ноябрь", "  и декабрь", *foot]) == \
        "Сделай отчёт\nза ноябрь\nи декабрь"                                # черновик — целиком (17.12)
    assert codex.input_box(["› /mod", "  /model  choose what model to use", *foot]) == "/mod"
    assert codex.input_box(["› прошлый вопрос", "• ответ", "› Ask Codex to do anything", *foot]) == ""
    assert harness.HARNESSES["pi"].input_box([rule, "черновик", rule, "~/p", "0.0%/1.0M (auto)"]) == "черновик"


@pytest.mark.parametrize("name", NAMES)
def test_new_window_never_reads_foreign_journal(name, tmp_path, monkeypatch):
    """2. Новый пустой чат не подхватывает чужой журнал."""
    h = harness.HARNESSES[name]
    if name == "claude":
        return                                              # у Claude Code свой id с рождения (--session-id)
    monkeypatch.setattr(type(h), "latest", lambda *a, **kw: pytest.fail("journal() не берёт «свежий в папке»"))
    assert h.journal(str(tmp_path)) is None
    assert h.journal(str(tmp_path), sid="") is None
    assert h.history(str(tmp_path)) == ([], False) and h.preview(str(tmp_path)) == ""
    assert h.last_answer(str(tmp_path)) == "" and h.revision(str(tmp_path)) == ""
    assert h.status(None)["phase"] == "idle"
    assert h.resume_args("") == ""                          # «Продолжить» без id — новый разговор
