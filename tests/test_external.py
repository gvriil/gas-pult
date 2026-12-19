"""Что агент сделал вовне в последнем ходе (external.py; GAS-122 PR3c): безопасное, правки файлов, внешнее и
неизвестное; неизвестное — внешнее. Журнал — настоящего вида Claude Code (jsonl); маршрут открыт всем ролям."""

import json

import pytest

from gas_pult import access, external, routes


@pytest.mark.parametrize("name,arg,want", [
    ("Read", {"file_path": "/x"}, "read"), ("Grep", {"pattern": "a"}, "read"), ("WebSearch", {"query": "q"}, "read"),
    ("Write", {"file_path": "/x"}, "files"), ("Edit", {"file_path": "/x"}, "files"),
    ("Bash", {"command": "ls"}, "read"), ("Bash", {"command": "git status"}, "read"),
    ("Bash", {"command": "git push origin main"}, "external"),
    ("Bash", {"command": "curl -X POST http://x -d a"}, "external"),
    ("Bash", {"command": "rm -rf build"}, "external"), ("Bash", {"command": ""}, "external"),
    ("mcp__linear__get_issue", {}, "read"), ("mcp__github__list_issues", {}, "read"),
    ("mcp__mail__mail_propose_send", {}, "external"), ("mcp__tg-owner__tg_apply", {}, "external"),
    ("mcp__linear__save_issue", {}, "external"), ("mcp__x__delete_file", {}, "external"),
    ("mcp__x__Unknown", {}, "external"), ("Task", {"description": "d"}, "external"),
    ("СтранныйИнструмент", {}, "external"),
])
def test_kind_table(tmp_path, name, arg, want):
    assert external.kind(name, arg, str(tmp_path)) == want


def line(**e):
    return json.dumps(e, ensure_ascii=False)


def use(i, name, inp, ts="2026-12-20T10:00:0%dZ"):
    block = {"type": "tool_use", "id": f"t{i}", "name": name, "input": inp}
    return line(type="assistant", timestamp=ts % i, message={"content": [block]})


def journal(tmp_path, *entries):
    f = tmp_path / "c.jsonl"
    f.write_text("\n".join(entries) + "\n", encoding="utf-8")
    return f


def prompt(text, ts="2026-12-20T10:00:00Z"):
    return line(type="user", timestamp=ts, message={"role": "user", "content": text})


def test_last_turn_lists_external_and_files_without_repeats(tmp_path):
    f = journal(tmp_path, prompt("Старое"), use(1, "mcp__mail__mail_propose_send", {"to": "a@b.c"}),
                prompt("Разошли отчёт и поправь файл", "2026-12-20T11:00:00Z"),
                use(1, "Read", {"file_path": "/p/a.md"}), use(2, "Edit", {"file_path": "/p/a.md"}),
                use(3, "mcp__tg-owner__tg_apply", {"id": "1"}), use(4, "mcp__tg-owner__tg_apply", {"id": "1"}),
                use(5, "Bash", {"command": "git push"}))
    d = external.last_turn(f, str(tmp_path))
    assert d["prompt"].startswith("Разошли отчёт")
    assert len(d["external"]) == 2 and any("git push" in x for x in d["external"])   # дубль схлопнут
    assert d["files"] == ["Правит файл a.md"]
    assert not any("mail" in x.lower() for x in d["external"])  # письмо прошлого хода — не в счёт


def test_read_only_turn_and_no_journal_are_empty(tmp_path):
    f = journal(tmp_path, prompt("Что в папке?"), use(1, "Bash", {"command": "ls"}), use(2, "Grep", {"pattern": "x"}))
    d = external.last_turn(f, str(tmp_path))
    assert d["external"] == [] and d["files"] == [] and d["prompt"] == "Что в папке?"
    assert external.last_turn(None, str(tmp_path)) == {"prompt": "", "external": [], "files": []}


def test_secret_in_command_is_masked_in_the_description(tmp_path):
    cmd = "curl -H 'Authorization: Bearer sk-ant-api03-" + "a" * 40 + "' -X POST http://x"
    f = journal(tmp_path, prompt("Выложи"), use(1, "Bash", {"command": cmd}))
    d = external.last_turn(f, str(tmp_path))
    assert d["external"] and "sk-ant-api03" not in json.dumps(d, ensure_ascii=False)


def test_route_is_declared_and_open_to_everyone():
    assert "/api/retry/check" in routes.GET_W and "/api/retry/check" in access.SPACE_OK
    assert "/api/retry/check" not in access.OWNER_ONLY
