"""Н2 аудита 06.12: «Да» на черновик — это ещё не «выполнено». Черновик получает ``.done`` только после успеха
вызова сервиса; при ошибке он возвращается карточкой «Не выполнено» с причиной, и человек может нажать «Да» ещё раз."""

import json

import pytest

from gas_pult import approvals
from gas_pult.connectors import _core


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    monkeypatch.setenv("GAS_SVC_WRITE", "1")
    ap = approvals.Approvals()
    yes = lambda svc, pid, dg: ap.take("", svc, pid, dg)                      # noqa: E731 — «Да» из памяти панели

    def draft():
        d = _core.propose("svc", "send", {"to": "a@example.org"}, "письмо клиенту")
        ap.grant("", "svc", d["id"], _core._digest("send", {"to": "a@example.org"}))
        return d["id"]

    def server(fn):
        return {"name": "svc", "instructions": "", "tools": [{"name": "apply", "description": "", "inputSchema": {},
                                                               "fn": fn}]}

    def call(srv, pid):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "apply", "arguments": {"id": pid}}}
        return _core.handle(srv, msg)["result"]

    return tmp_path, draft, server, call, yes


def test_failed_service_call_keeps_draft_visible_with_reason(env):
    d, draft, server, call, yes = env
    pid = draft()

    def apply(a):
        _core.take_confirmed("svc", a["id"], approve=yes)
        raise _core.ToolError("почта недоступна: неверный пароль")

    res = call(server(apply), pid)
    assert res["isError"] is True
    assert not (d / "svc" / f"{pid}.done").exists()                  # не «выполнено»
    assert not (d / "svc" / f"{pid}.running").exists()               # и не завис «в работе»
    rec = json.loads((d / "svc" / f"{pid}.json").read_text())        # вернулся карточкой в «Ждут вашего «Да»»
    assert "неверный пароль" in rec["failed"]["error"] and rec["failed"]["at"]


def test_success_marks_done_only_after_service_answer(env):
    d, draft, server, call, yes = env
    pid = draft()
    seen = {}

    def apply(a):
        rec = _core.take_confirmed("svc", a["id"], approve=yes)
        seen["during"] = sorted(p.suffix for p in (d / "svc").glob(f"{pid}.*"))       # пока сервис не ответил
        return {"sent": rec["params"]["to"]}

    res = call(server(apply), pid)
    assert res["isError"] is False
    assert seen["during"] == [".running"]                                # «выполняется», но ещё не «выполнено»
    assert (d / "svc" / f"{pid}.done").exists() and not (d / "svc" / f"{pid}.json").exists()


def test_retry_after_failure_needs_new_yes_and_runs_once(env):
    d, draft, server, call, yes = env
    pid = draft()
    calls = []

    def apply(a):
        _core.take_confirmed("svc", a["id"], approve=yes)
        calls.append(1)
        if len(calls) == 1:
            raise _core.ToolError("таймаут")
        return {"ok": True}

    srv = server(apply)
    assert call(srv, pid)["isError"] is True
    assert call(srv, pid)["isError"] is True                             # без нового «Да» — не выполняется
    assert len(calls) == 1
    ap = approvals.Approvals()
    yes2 = lambda svc, p, dg: ap.take("", svc, p, dg)                    # noqa: E731
    ap.grant("", "svc", pid, json.loads((d / "svc" / f"{pid}.json").read_text())["digest"])

    def apply2(a):
        _core.take_confirmed("svc", a["id"], approve=yes2)
        calls.append(1)
        return {"ok": True}

    assert call(server(apply2), pid)["isError"] is False
    assert len(calls) == 2 and (d / "svc" / f"{pid}.done").exists()


def test_unexpected_exception_does_not_lose_draft(env):
    d, draft, server, call, yes = env
    pid = draft()

    def apply(a):
        _core.take_confirmed("svc", a["id"], approve=yes)
        raise RuntimeError("сбой")

    with pytest.raises(RuntimeError):
        call(server(apply), pid)
    assert (d / "svc" / f"{pid}.json").exists() and not (d / "svc" / f"{pid}.done").exists()
