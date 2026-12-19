"""Окно Antigravity в пространстве связано со своим разговором (Б3, 19.12): процесс идёт от другого пользователя Linux,
``/proc/<pid>/fd`` пульту закрыт — разговор берём по индексу ``agy`` и времени запуска окна (``harness.bind``)."""

import json
import sqlite3
import time
from pathlib import Path

from test_antigravity import SID, transcript

from gas_pult import agy_journal, harness, tenants

SLUG = "alexey-354"
OTHER = "66666666-6666-4666-8666-666666666666"


def make_space(tmp_path, monkeypatch, rows):
    """Пространство ``alexey-354``: ``config/claude`` + ``config/agy/.gemini/antigravity-cli`` (как на сервере)."""
    cfg = tmp_path / "config"
    claude = cfg / "claude"
    claude.mkdir(parents=True)
    root = cfg / "agy" / ".gemini" / "antigravity-cli"
    root.mkdir(parents=True)
    monkeypatch.setattr(tenants, "paths", lambda slug: {"claude": claude})
    con = sqlite3.connect(root / "conversation_summaries.db")
    con.execute("CREATE TABLE conversation_summaries (conversation_id text, workspace_uris text, "
                "parent_conversation_id text, killed numeric, last_modified_time text, last_user_input_time text)")
    con.executemany("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    return claude, root


def iso(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(at)) + ".123456789+00:00"


def window(work, born, **kw):
    return {"id": f"t:{SLUG}:@22", "space": SLUG, "path": str(work), "harness": "antigravity", "mark": "antigravity",
            "born": born, **kw}


def test_space_window_gets_its_conversation_and_history(tmp_path, monkeypatch):
    work = tmp_path / "home" / "projects" / "Проверка"
    work.mkdir(parents=True)
    now = time.time()
    uri = json.dumps([f"file://{work}"])
    claude, root = make_space(tmp_path, monkeypatch, [
        (SID, uri, "", 0, iso(now - 20), iso(now - 30)),                      # окно открыто 60 с назад — разговор после
        (OTHER, json.dumps([f"file://{tmp_path}/чужая"]), "", 0, iso(now), iso(now))])
    transcript(root, name=SID)
    w = window(work, now - 60)
    assert harness.bind(w, [w]) == SID                                        # раньше: "" — ответы не видны
    items, _ = harness.of(w).history(str(work), 30, None, home=claude, sid=SID)
    assert [x["role"] for x in items][-1] == "assistant"                      # ответ агента виден в переписке


def test_space_window_does_not_take_old_or_foreign_or_taken_conversation(tmp_path, monkeypatch):
    work = tmp_path / "home" / "projects" / "Проверка"
    work.mkdir(parents=True)
    now = time.time()
    uri = json.dumps([f"file://{work}"])
    make_space(tmp_path, monkeypatch, [
        (SID, uri, "", 0, iso(now - 3000), iso(now - 3000)),                  # до запуска окна — не его
        (OTHER, json.dumps(["file:///другая"]), "", 0, iso(now), iso(now))])  # другая папка — не его
    w = window(work, now - 60)
    assert harness.bind(w, [w]) == ""
    mate = window(work, now - 90, id="t:alexey-354:@21", sid=OTHER)
    assert harness.bind(w, [w, mate]) == ""                                    # занят соседним окном


def test_started_survives_index_without_input_time(tmp_path):
    work = tmp_path / "p"
    work.mkdir()
    con = sqlite3.connect(tmp_path / "conversation_summaries.db")
    con.execute("CREATE TABLE conversation_summaries (conversation_id text, workspace_uris text, "
                "parent_conversation_id text, killed numeric, last_modified_time text)")
    con.execute("INSERT INTO conversation_summaries VALUES (?,?,?,?,?)",
                (SID, json.dumps([f"file://{work}"]), "", 0, iso(time.time())))
    con.commit()
    con.close()
    assert [c for c, _ in agy_journal.started(str(work), time.time() - 60, Path(tmp_path))] == [SID]
