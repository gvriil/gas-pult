"""Одна задача на всех исполнителей (taskruns.py, P0 16.12): взять, отметить, передать, закончить с доказательством."""

import threading

import pytest

from gas_pult import cli, taskruns, tasks

CLAUDE = {"who": "Claude Code · shop-1", "chat": "c1"}
CODEX = {"who": "Codex · shop-2", "chat": "c2"}


class Clock:
    t = 1_797_400_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def box(tmp_path):
    clock = Clock()
    t = tasks.Tasks(tmp_path / "tasks.json", clock)
    x = t.add({"title": "Свести смету", "next": "собрать позиции", "accept": "итог сошёлся с договором"})
    return t, clock, x["id"]


def test_task_is_handed_over_without_doing_it_again(box):
    """Claude начал, отметил и оставил; Codex берёт и видит, что сделано, файлы и критерии."""
    t, clock, tid = box
    t.act(tid, "take", CLAUDE)
    clock.t += 600
    t.act(tid, "point", CLAUDE, text="Позиции собраны, осталась сверка", files=["/p/смета.xlsx", "/p/смета.xlsx"])
    t.act(tid, "drop", CLAUDE, text="кончился лимит")
    x = t.act(tid, "take", CODEX)
    assert x["status"] == "doing" and taskruns.doing(x)["who"] == CODEX["who"] and x["files"] == ["/p/смета.xlsx"]
    text = taskruns.brief(x)
    for part in ("Свести смету", "Готово, когда: итог сошёлся", "Позиции собраны, осталась сверка", "/p/смета.xlsx",
                 "Claude Code · shop-1", "оставил", "кончился лимит", "Сделанное не повторяй"):
        assert part in text, part


def test_two_agents_do_not_do_the_same_work(box):
    t, clock, tid = box
    got, err = [], []

    def take(me):
        try:
            got.append(t.act(tid, "take", me)["tries"][-1]["who"])
        except ValueError as e:
            err.append(str(e))
    ts = [threading.Thread(target=take, args=({"who": f"агент {n}", "chat": f"c{n}"},)) for n in range(8)]
    [x.start() for x in ts]
    [x.join() for x in ts]
    assert len(got) == 1 and len(err) == 7 and all(f"уже делает {got[0]}" in e for e in err)
    clock.t += taskruns.STALE + 1                                          # исполнитель пропал — берут без спроса
    x = t.act(tid, "take", CODEX)
    assert [r.get("end") for r in x["tries"]] == ["handed", None]
    assert t.act(tid, "take", CLAUDE, force=True)["tries"][-2]["note"] == f"забрал {CLAUDE['who']}"


def test_model_switch_is_the_same_performer(box):
    """В чате сменилась модель: задача закреплена за чатом, новой попытки нет, прежний виден."""
    t, _, tid = box
    t.act(tid, "take", CLAUDE)
    x = t.act(tid, "point", {"who": "Claude Code · OpenRouter · kimi · shop-1", "chat": "c1"}, text="дальше сверка")
    assert len(x["tries"]) == 1 and x["tries"][0]["was"] == [CLAUDE["who"]] and "kimi" in x["point"]["who"]


def test_done_needs_a_proof_when_there_are_criteria(box):
    t, _, tid = box
    t.act(tid, "take", CLAUDE)
    with pytest.raises(ValueError, match=r"чем подтверждён результат.*итог сошёлся"):
        t.act(tid, "finish", CLAUDE)
    x = t.act(tid, "finish", CLAUDE, proof="сверка: 120 000 = 120 000, /p/сверка.pdf")
    assert x["status"] == "done" and x["tries"][-1]["end"] == "done" and x["done_at"]
    with pytest.raises(ValueError, match="уже выполнена: сверка"):
        t.act(tid, "take", CODEX)
    back = t.update(tid, {"status": "todo"})                                # человек вернул в работу
    assert "proof" not in back and "Прежний результат: сверка" in back["point"]["text"]


def test_agent_does_not_take_what_waits_for_the_person(box):
    t, _, _ = box
    q = t.add({"title": "Какой банк?", "kind": "decision", "question": "Банк?", "options": ["А", "Б"],
               "status": "waiting", "next": "ответить"})["id"]
    with pytest.raises(ValueError, match="ждёт решения человека"):
        t.act(q, "take", CLAUDE)


def test_stale_edit_does_not_overwrite(box):
    """Панель открыта с утра, задачу за это время поменял агент."""
    t, _, tid = box
    old = t.get(tid).get("rev", 0)
    t.act(tid, "take", CLAUDE)
    with pytest.raises(ValueError, match="уже изменили в другом месте"):
        t.update(tid, {"next": "с чистого листа", "rev": old})
    assert t.update(tid, {"next": "сверить", "rev": t.get(tid)["rev"]})["next"] == "сверить"
    assert t.update(tid, {"status": "done"})["tries"][-1]["note"] == "отметил человек"


def test_command_line_for_any_agent(tmp_path, monkeypatch, capsys):
    """Claude Code, Codex, Pi, Antigravity на сервере: одна команда, одно хранилище."""
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "own_window", lambda: ("@1", "shop-1"))
    monkeypatch.setattr(cli, "_own_chat", lambda: {"chat": "@1", "sid": "s-1"})
    monkeypatch.setattr(cli, "_window", lambda ref: {"id": "@1", "name": "shop-1", "harness": "codex"})
    cli.main(["task", "add", "Свести смету", "--next", "собрать", "--accept", "итог сошёлся", "--chat", "none"])
    tid = tasks.Tasks(tmp_path / "tasks.json").list()[0]["id"]
    capsys.readouterr()
    cli.main(["task", "take", tid])
    assert "Готово, когда: итог сошёлся" in capsys.readouterr().out
    cli.main(["task", "point", tid, "позиции собраны", "--file", "/p/смета.xlsx"])
    with pytest.raises(SystemExit, match="чем подтверждён результат"):
        cli.main(["task", "done", tid])
    cli.main(["task", "done", tid, "--proof", "сверка сошлась"])
    cli.main(["task", "show", tid])
    out = capsys.readouterr().out
    assert "Codex · shop-1" in out and "Подтверждено: сверка сошлась" in out
