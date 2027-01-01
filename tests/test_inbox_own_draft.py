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


def test_yes_auto_covers_mail_and_all_owner_channels():
    """T696: «Да» на отправку исполняет код панели для почты, Telegram, WhatsApp и MAX — не агент в окне. Так же —
    письмо в «Черновики» и событие календаря; действие на компьютере панель сама не выполняет — только агент."""
    assert all("send" in inbox.AUTO_SVC[s] for s in ("mail", "tgself", "whatsapp", "maxweb"))
    assert "draft" in inbox.AUTO_SVC["mail"] and inbox.AUTO_SVC["cal"] == ("create",)
    assert "mac" not in inbox.AUTO_SVC
    src = (Path(__file__).resolve().parent.parent / "src/gas_pult/routes/integrations.py").read_text(encoding="utf-8")
    assert "act in inbox.AUTO_SVC.get(svc" in src


def test_unreachable_bridge_is_visible_not_silent(tmp_path, monkeypatch):
    """Мост не запущен, черновик не взят: «Не удалось» и «Повторить» (.failed), а не тишина и не потерянное «Да»."""
    from gas_pult import messengers as M
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    pid = _core.propose("whatsapp", "send", {"chat": "1", "text": "x"}, "Отправить")["id"]
    monkeypatch.setattr(M, "call", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("мост не запущен")))
    inbox.run_own("whatsapp", pid)
    rec = json.loads((tmp_path / "whatsapp" / f"{pid}.failed").read_text())
    assert rec["error"] == "мост не запущен" and not rec.get("unknown")
