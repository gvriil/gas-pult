"""Codex в пульте (владелец 30.11, «да»): четвёртый агент — лента, статус и ответы из его журнала; только владельцу
(подписка личная); модели убираются флагом; файл входа пульт не открывает."""

import json
from pathlib import Path

import pytest

from gas_pult import access, codex_journal, harness

SID = "01a22df1-d992-7a92-a7eb-e976f11e06de"
WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult"


def row(ts, kind, **payload):
    return {"timestamp": f"2026-11-30T19:33:{ts}Z", "type": kind, "payload": payload}


def msg(ts, role, text):
    kind = "output_text" if role == "assistant" else "input_text"
    return row(ts, "response_item", type="message", role=role, content=[{"type": kind, "text": text}])


def journal(tmp_path, cwd, done=True):
    d = tmp_path / "sessions" / "2026" / "11" / "30"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"rollout-2026-11-30T20-32-34-{SID}.jsonl"
    rows = [row("43", "session_meta", id=SID, cwd=str(cwd)), row("44", "turn_context", model="gpt-6.2-sol"),
            msg("44", "developer", "<permissions …"), msg("44", "user", "# AGENTS.md instructions"),
            row("45", "event_msg", type="task_started"), msg("45", "user", "Проверь тесты"),
            row("46", "response_item", type="function_call", name="shell", call_id="c1")]
    if done:
        rows += [row("50", "response_item", type="function_call_output", call_id="c1"),
                 msg("51", "assistant", "Тесты прошли"),
                 row("52", "event_msg", type="task_complete", last_agent_message="Тесты прошли")]
    f.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return f


def test_journal_by_folder_and_sid(tmp_path):
    f = journal(tmp_path, tmp_path / "proj")
    base = tmp_path / "sessions"
    assert codex_journal.current(str(tmp_path / "proj"), base) == f
    assert codex_journal.current("", base, sid=SID) == f
    assert codex_journal.current(str(tmp_path / "другая"), base) is None


def test_feed_skips_service_and_keeps_model(tmp_path):
    items, model = codex_journal.parse(journal(tmp_path, tmp_path))
    assert [(x["role"], x["text"]) for x in items] == [("user", "Проверь тесты"), ("assistant", "Тесты прошли")]
    assert model == "gpt-6.2-sol"                                       # AGENTS.md и роль developer — не лента


def test_status_and_answers(tmp_path):
    busy = codex_journal.status(journal(tmp_path, tmp_path, done=False))
    assert busy["phase"] == "working" and busy["tool"] == "shell"
    f = journal(tmp_path, tmp_path)
    assert codex_journal.status(f)["phase"] == "done"
    assert [t for _, t in codex_journal.answers_at(f)] == ["Тесты прошли"]


def test_harness_registered_owner_only():
    h = harness.HARNESSES["codex"]
    assert "codex" in harness.JOURNAL_ONLY and h.OWNER_ONLY
    assert h.resume_args(SID) == f" resume {SID}" and h.resume_args("x") == ""   # без id — не «--last»
    assert h.matches(["/home/u/.local/bin/codex"]) and not h.matches(["claude"])


def test_owner_only_everywhere():
    assert {"/api/codex", "/api/codex/model"} <= access.OWNER_ONLY
    people = (WEB / "routes" / "people.py").read_text(encoding="utf-8")
    assert 'if "agents" in m and (role != "owner" or kind == "focus"):' in people
    assert 'not a.get("owner_only")' in people
    web = (WEB / "webapp.py").read_text(encoding="utf-8")
    assert 'raise focus.Denied("этот агент — только у владельца пульта")' in web
    proj = (WEB / "panel" / "projects.py").read_text(encoding="utf-8")
    assert 'if guest and getattr(harness.HARNESSES.get(profile), "OWNER_ONLY", False):' in proj   # агент проекта
    ses = (WEB / "panel" / "sessions.py").read_text(encoding="utf-8")
    assert 'if getattr(h, "OWNER_ONLY", False) and person is not None:' in ses


def test_login_state_never_reads_auth(tmp_path):
    class R:
        returncode, stdout, stderr = 0, "Logged in using ChatGPT\n", ""
    seen = []
    got = codex_journal.login_state("/bin/codex", run=lambda a, **k: seen.append(a) or R())
    assert got == "Logged in using ChatGPT"
    assert seen == [["/bin/codex", "login", "status"]]                  # только статус, файл входа не открываем
    assert codex_journal.login_state("") == ""
    src = (WEB / "codex_journal.py").read_text(encoding="utf-8")
    assert "auth.json\"" not in src and "open(" not in src.split("def login_state")[1]


@pytest.mark.parametrize("name", ["gpt-6.2-sol"])
def test_models_from_cache(tmp_path, name):
    (tmp_path / "models_cache.json").write_text(json.dumps({"models": [{"slug": name}, {"id": "gpt-reserve"}]}))
    assert codex_journal.models(tmp_path) == [name, "gpt-reserve"]
