"""Чей чат в окне, когда процесса агента не видно (17.12): метка окна, а не «Claude Code по умолчанию».

Процесс не виден не только после остановки: в окне обновляют Codex (``npm install``), открыли ``less``, под нагрузкой
``ps`` вернул пусто. Раньше такое окно считалось окном Claude Code: у нового чата Codex номера разговора ещё нет, и
пульт брал самый свежий журнал Claude этой папки — чужой чат."""

import json
import shutil
import subprocess
import time
import uuid

import pytest
from test_integration import tmux_socket  # noqa: F401 — свой сервер tmux

from gas_pult import harness, tmux, transcripts

FOREIGN = json.dumps({"type": "user", "message": {"role": "user", "content": "чужой чат"}}) + "\n"


@pytest.mark.parametrize(("w", "name"), [
    ({"harness": "codex", "mark": "codex"}, "codex"),
    ({"harness": "", "mark": "codex"}, "codex"),                       # запускается, обновляется, ``ps`` пуст
    ({"harness": "", "mark": "antigravity"}, "antigravity"),
    ({"harness": "", "mark": "pi", "cmd": "node"}, "pi"),
    ({"harness": "", "mark": "codex", "stopped": True}, "codex"),
    ({"harness": "claude", "mark": "codex"}, "claude"),                # в окне Codex человек сам запустил claude
    ({"harness": "codex", "mark": "openrouter"}, "codex"),             # и наоборот: процесс важнее метки
    ({"harness": "", "mark": "openrouter"}, "claude"),                 # метка поставщика — это Claude Code
    ({"harness": "", "mark": "claude", "stopped": True}, "claude"),
    ({"harness": "", "mark": ""}, "claude"),                           # окна без поля — как раньше
    ({}, "claude"), (None, "claude"),
])
def test_agent_of_window(w, name):
    assert harness.of(w).name == name


def test_unknown_agent_is_not_claude(tmp_path, monkeypatch):
    """Имя агента, которого этот пульт не знает (откат версии, чужая метка): ленты нет, но и чужой журнал не берём."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    work = tmp_path / "work"
    work.mkdir()
    folder = transcripts.project_dir(str(work))
    folder.mkdir(parents=True)
    (folder / f"{uuid.uuid4()}.jsonl").write_text(FOREIGN)
    h = harness.of({"harness": "gemini-next", "path": str(work)})
    assert h.name != "claude"
    assert h.journal(str(work)) is None and h.history(str(work)) == ([], False) and h.preview(str(work)) == ""
    assert h.input_box(["❯ "]) is None                                 # поля ввода не знаем — не вставляем


@pytest.mark.skipif(not shutil.which("tmux"), reason="нет tmux")
@pytest.mark.parametrize("mark", ["codex", "antigravity"])
def test_starting_agent_does_not_take_claude_journal(tmp_path, tmux_socket, monkeypatch, mark):  # noqa: F811
    """Настоящий tmux: агент вышел, и в его окне идёт другая программа — ``npm install`` обновляет Codex, открыт
    ``less``. Окно не «остановлено» (в нём не оболочка), номера разговора нет. Рядом в папке — чат Claude: его журнал
    этому окну не достаётся, и из «Завершённых» он не пропадает."""
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    work = tmp_path / "work"
    work.mkdir()
    folder = transcripts.project_dir(str(work))
    folder.mkdir(parents=True)
    (folder / f"{uuid.uuid4()}.jsonl").write_text(FOREIGN)
    t = tmux.Tmux("main", socket=tmux_socket)
    subprocess.run([*t.tmux, "new-session", "-d", "-s", "main", "-c", str(work)], check=True)
    wid = t.new_window("w", str(work), "true", mark=mark)              # агент вышел — осталась оболочка окна
    time.sleep(0.5)
    t.run("send-keys", "-t", wid, "sleep 60", "Enter")
    for _ in range(50):
        w = t.window(wid)
        if w and w["cmd"] == "sleep":
            break
        time.sleep(0.1)
    assert w["harness"] == "" and not w["stopped"] and not w["sid"]    # процесс агента не виден, но окно не остановлено
    assert harness.of(w).name == mark
    assert harness.of(w).journal(w["path"], sid=w["sid"]) is None
