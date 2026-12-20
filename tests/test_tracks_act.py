"""Действия владельца над поручением (tracks.act): ТОЛЬКО команда track, tracks.json пульт не пишет, «удалить» нет."""
import json
import subprocess

import pytest

from gas_pult import access, tracks

DB = {"next": 3, "tasks": [
    {"id": "T001", "what": "Отчёт по кассе", "to": "окно gas-pult-pr", "state": "готово", "window": "gas-pult-pr",
     "created": "2026-12-20 10:00", "updated": "2026-12-20 12:00",
     "log": [{"at": "x", "state": "готово", "note": "ок"}]},
    {"id": "T002", "what": "Другое", "to": "штаб", "state": "в_работе", "created": "2026-12-20 10:00",
     "updated": "2026-12-20 12:00", "log": []}]}


@pytest.fixture
def db(tmp_path):
    f = tmp_path / "tracks.json"
    f.write_text(json.dumps(DB, ensure_ascii=False), encoding="utf-8")
    return f


class Run:
    def __init__(self, code=0, err=""):
        self.calls, self.code, self.err = [], code, err

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, self.code, "", self.err)


def test_done_closes_with_note_only_through_track(db):
    run = Run()
    r = tracks.act("t001", "done", "Принял, спасибо", f=db, run=run)
    cmd, kw = run.calls[0]
    assert cmd[1:] == ["state", "T001", "закрыта", "Принято владельцем: Принял, спасибо"]
    assert kw["env"]["TRACK_BY"] == tracks.BY and r["say"] == "" and r["task"]["window"] == "gas-pult-pr"
    assert json.loads(db.read_text())["tasks"][0]["state"] == "готово"            # сам файл пульт не меняет


def test_reopen_needs_comment_and_tells_executor(db):
    run = Run()
    with pytest.raises(ValueError, match="комментарий"):
        tracks.act("T001", "reopen", "", f=db, run=run)
    assert not run.calls
    r = tracks.act("T001", "reopen", "цифры не сходятся", f=db, run=run)
    assert run.calls[0][0][1:] == ["state", "T001", "в_работе", "Возвращено владельцем: цифры не сходятся"]
    assert "T001" in r["say"] and "цифры не сходятся" in r["say"]


def test_change_keeps_state_and_logs_due(db):
    run = Run()
    r = tracks.act("T002", "change", "сделать к пятнице", "2026-12-25", f=db, run=run)
    note = "Изменено владельцем: сделать к пятнице; срок 2026-12-25"
    assert run.calls[0][0][1:] == ["state", "T002", "в_работе", note]
    assert "срок 2026-12-25" in r["say"]


@pytest.mark.parametrize("args", [("T999", "done"), ("../x", "done"), ("T001", "delete"), ("T001", "change", ""),
                                  ("T001", "change", "текст", "завтра"), ("", "done")])
def test_bad_input_refused_before_any_command(db, args):
    run = Run()
    with pytest.raises(ValueError):
        tracks.act(*args, f=db, run=run)
    assert not run.calls


def test_track_failure_is_reported_not_swallowed(db):
    with pytest.raises(ValueError, match="track не приняла"):
        tracks.act("T001", "done", f=db, run=Run(1, "нет задачи T001"))


def test_arguments_are_a_list_never_a_shell_string(db):
    run = Run()
    tracks.act("T001", "reopen", '"; rm -rf ~ #', f=db, run=run)
    cmd, kw = run.calls[0]
    assert isinstance(cmd, list) and "shell" not in kw and cmd[4].endswith('"; rm -rf ~ #')


def test_route_is_owner_only_and_not_for_space():
    assert "/api/tracks/act" in access.OWNER_ONLY
    assert "/api/tracks/act" not in access.SPACE_OK


def test_listing_exposes_window_for_open_chat_button(db):
    t = {x["id"]: x for x in tracks.listing(db)["tasks"]}
    assert t["T001"]["window"] == "gas-pult-pr" and t["T002"]["window"] == ""


def test_card_buttons_in_ui():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "src/gas_pult/web/js/tasks.js").read_text(encoding="utf-8")
    for part in ("Открыть окно", "Подтвердить", "Вернуть в работу", "Изменить", "/api/tracks/act", 'part("winlink")',
                 "Ничего не удаляется"):
        assert part in js, part
    body = js[js.index("function trkActs"):js.index("const TRK_FORM")]
    assert "удал" not in body.lower()                                        # кнопки «удалить» нет
