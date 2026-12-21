"""Ответ из «Входящих»: после «Да» владельца черновик выполняет панель (без агента и окна) — UX-обзор T312."""
import json
from pathlib import Path

from gas_pult import inbox
from gas_pult.connectors import _core


def test_mark_and_is_own(tmp_path):
    assert not inbox.is_own(tmp_path, "whatsapp", "ab12")
    inbox.mark_own(tmp_path, "whatsapp", "ab12")
    assert inbox.is_own(tmp_path, "whatsapp", "ab12") and not inbox.is_own(tmp_path, "max", "ab12")
    assert oct(Path(tmp_path / "inbox_drafts.json").stat().st_mode)[-3:] == "600"


def test_run_own_failure_is_settled(monkeypatch):
    got = []
    monkeypatch.setattr(_core, "settle", lambda svc, pid, error=None: got.append((svc, pid, error)))
    from gas_pult import messengers as M

    def boom(*a, **k):
        raise RuntimeError("мост не отвечает")
    monkeypatch.setattr(M, "call", boom)
    inbox.run_own("whatsapp", "ab12cd")
    assert got == [("whatsapp", "ab12cd", "мост не отвечает")]


def test_run_own_messenger_calls_bridge_apply(monkeypatch):
    from gas_pult import messengers as M
    seen = []
    monkeypatch.setattr(M, "call", lambda svc, op, **k: seen.append((svc, op, k)) or {"ok": True})
    inbox.run_own("max", "ab12cd")
    assert seen == [("max", "apply", {"timeout": 90, "id": "ab12cd"})]


def test_wiring():
    root = Path(__file__).resolve().parent.parent / "src/gas_pult"
    assert "inbox.mark_own(" in (root / "routes/inbox.py").read_text(encoding="utf-8")
    assert "inbox.run_own" in (root / "routes/integrations.py").read_text(encoding="utf-8")
    js = (root / "web/js/drafts.js").read_text(encoding="utf-8")
    assert "r?.auto" in js
    json.dumps({})
