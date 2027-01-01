"""Итог подтверждённого действия (пилот, Н2–Н4): черновик не теряется, если сервис отказал.

``.done`` — только после успешного вызова сервиса; ошибка — ``.failed`` с кратким текстом (ключ скрыт); «Повторить»
возвращает черновик в ожидание «Да»; «Да» истекло или потеряно после перезапуска панели — панель объясняет.
"""

import json
from pathlib import Path

import pytest

from gas_pult import approvals, drafts
from gas_pult.connectors import _core

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

KEY = "test" + "-key-" + "fedcba9876543210"                 # заведомо не настоящий


def server(fn):
    """MCP-сервер с одним инструментом apply: ``take_confirmed`` и дальше ``fn(rec)`` — как у коннекторов."""
    ap = approvals.Approvals()

    def apply(a):
        rec = _core.take_confirmed("svc", a["id"], need_flag=False, approve=lambda s, i, d: ap.take("", s, i, d))
        return fn(rec)

    return ap, {"name": "t", "instructions": "", "keys": lambda: [KEY],
                "tools": [{"name": "apply", "description": "", "inputSchema": {}, "fn": apply}]}


def call(srv, pid):
    return _core.handle(srv, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "apply", "arguments": {"id": pid}}})["result"]


def yes(ap, d, pid):
    rec = json.loads((d / "svc" / f"{pid}.json").read_text())
    ap.grant("", "svc", pid, rec["digest"])


@pytest.fixture
def cdir(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    return tmp_path


def test_service_error_keeps_draft_as_failed(cdir):
    def boom(rec):
        raise _core.ToolError(f"почта ответила 535: неверный пароль {KEY}")
    ap, srv = server(boom)
    pid = _core.propose("svc", "send", {"to": "a@b"}, "Письмо Ромашке")["id"]
    yes(ap, cdir, pid)
    out = call(srv, pid)
    assert out["isError"] and KEY not in out["content"][0]["text"]
    f = cdir / "svc" / f"{pid}.failed"
    assert f.is_file() and not (cdir / "svc" / f"{pid}.done").exists() and not (cdir / "svc" / f"{pid}.run").exists()
    rec = json.loads(f.read_text())
    assert "535" in rec["error"] and KEY not in rec["error"] and rec["summary"] == "Письмо Ромашке"
    assert oct(f.stat().st_mode & 0o777) == "0o600"
    # в панели — «не удалось» с причиной; в ожидании «Да» его нет
    got = drafts.listing(None)
    assert got["drafts"] == [] and [(x["id"], x["state"]) for x in got["recent"]] == [(pid, "failed")]
    assert "535" in got["recent"][0]["error"] and "params" not in got["recent"][0]


def test_unexpected_exception_also_failed(cdir):
    def crash(rec):
        raise RuntimeError("сокет закрыт")
    ap, srv = server(crash)
    pid = _core.propose("svc", "send", {}, "Сбой")["id"]
    yes(ap, cdir, pid)
    with pytest.raises(RuntimeError):
        call(srv, pid)
    assert json.loads((cdir / "svc" / f"{pid}.failed").read_text())["error"] == "RuntimeError"


def test_success_marks_done_after_call(cdir):
    seen = []

    def ok(rec):
        seen.append(sorted(p.suffix for p in (cdir / "svc").iterdir()))   # во время вызова — ещё не .done
        return {"done": rec["summary"]}
    ap, srv = server(ok)
    pid = _core.propose("svc", "send", {"to": "a@b"}, "Письмо")["id"]
    yes(ap, cdir, pid)
    assert not call(srv, pid)["isError"]
    assert seen == [[".run"]]
    assert (cdir / "svc" / f"{pid}.done").is_file() and not (cdir / "svc" / f"{pid}.run").exists()
    assert [x["state"] for x in drafts.listing(None)["recent"]] == ["done"]
    out = call(srv, pid)                                            # один раз: второй вызов — «не найден»
    assert out["isError"] and "не найден" in out["content"][0]["text"]
    assert (cdir / "svc" / f"{pid}.done").is_file()


def test_no_yes_leaves_draft_waiting(cdir):
    _ap, srv = server(lambda rec: {"done": 1})
    pid = _core.propose("svc", "send", {}, "Без «Да»")["id"]
    assert call(srv, pid)["isError"]
    assert (cdir / "svc" / f"{pid}.json").is_file() and drafts.listing(None)["recent"] == []


def test_retry_returns_to_waiting_for_yes(cdir):
    def boom(rec):
        raise _core.ToolError("сервис недоступен")
    ap, srv = server(boom)
    pid = _core.propose("svc", "send", {"x": 1}, "Повторим")["id"]
    yes(ap, cdir, pid)
    call(srv, pid)
    assert drafts.retry(None, "svc", pid) == {"ok": True}
    rec = json.loads((cdir / "svc" / f"{pid}.json").read_text())
    assert "error" not in rec and rec["digest"] == _core._digest("send", {"x": 1})
    got = drafts.listing(None)
    assert [x["id"] for x in got["drafts"]] == [pid] and got["recent"] == []
    out = call(srv, pid)                                 # без нового «Да» — не выполнится
    assert out["isError"] and "нет подтверждения" in out["content"][0]["text"]
    with pytest.raises(ValueError):                      # повторять уже нечего
        drafts.retry(None, "svc", pid)
    with pytest.raises(ValueError):
        drafts.retry(None, "svc", "../../etc")


def test_expired_yes_explained(tmp_path):
    t = [0.0]
    seen = tmp_path / "seen.json"
    pid = "a" * 12
    ap = approvals.Approvals(ttl=60, now=lambda: t[0], seen=seen)
    ap.grant("", "mail", pid, "D")
    assert ap.pending("", "mail", pid) and not ap.expired("", "mail", pid)
    t[0] = 61                                            # срок «Да» прошёл
    assert not ap.pending("", "mail", pid) and ap.expired("", "mail", pid)
    assert not ap.take("", "mail", pid, "D")             # след на диске прав не даёт
    ap2 = approvals.Approvals(seen=seen)                 # перезапуск панели: «Да» в памяти потеряно
    assert ap2.expired("", "mail", pid) and not ap2.take("", "mail", pid, "D")
    ap2.grant("", "mail", pid, "D")
    assert ap2.take("", "mail", pid, "D") and not ap2.expired("", "mail", pid)
    ap2.grant("sp", "mail", "b" * 12, "D")
    ap2.forget("sp", "mail", "b" * 12)
    assert not ap2.pending("sp", "mail", "b" * 12) and not ap2.expired("sp", "mail", "b" * 12)
    assert oct(seen.stat().st_mode & 0o777) == "0o600"


def test_listing_marks_expired_and_approved(cdir):
    a = _core.propose("svc", "send", {"n": 1}, "Истекло")["id"]
    b = _core.propose("svc", "send", {"n": 2}, "Ждёт агента")["id"]
    got = drafts.listing(None, approved=lambda s, i: i == b, expired=lambda s, i: i == a)
    assert [(x["id"], x.get("expired")) for x in got["drafts"]] == [(a, True)]
    assert [(x["id"], x["state"]) for x in got["recent"]] == [(b, "approved")]
    assert len(drafts.pending(None)) == 2


def test_bridge_reply_to_outcome():
    from gas_pult import bridge
    assert bridge.rpc_error({"result": {"content": []}}) is None
    assert bridge.rpc_error({"error": {"message": "мост не ответил"}}) == "мост не ответил"
    bad = {"result": {"isError": True, "content": [{"type": "text", "text": "нет окна"}]}}
    assert bridge.rpc_error(bad) == "нет окна"


def test_panel_status_cards_wired():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
    js, page = (web / "js/drafts.js").read_text(), (web / "index.html").read_text() + _SIMPLE
    assert 'api("/api/drafts/retry"' in js and "Подтверждение истекло — нажмите «Да» ещё раз" in js
    assert "Подтверждено — ждёт агента" in js and "Не удалось" in js and "Выполнено" in js
    assert "SIM.drf?.status?.()" in page
