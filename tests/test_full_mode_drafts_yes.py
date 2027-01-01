"""«Да» на черновик коннектора: карточки в полном режиме и уведомление в Telegram (20.12)."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

from gas_pult import drafts as drafts_mod
from gas_pult.botparts import monitor

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

WEB = Path(monitor.__file__).parents[1] / "web"


def test_full_mode_has_block():
    html = (WEB / "index.html").read_text(encoding="utf-8") + _SIMPLE
    assert 'id="fullYes"' in html
    assert "fullYesLoad?.()" in html and "FY.drf.paint(" in html
    js = (WEB / "js" / "drafts.js").read_text(encoding="utf-8")
    assert re.search(r"export function paint\b", js)


def _fake(tmp_path, sent):
    return SimpleNamespace(
        DRAFT_SVC=monitor.MonitorPart.DRAFT_SVC, cfg=SimpleNamespace(data=tmp_path), panel_url=lambda: "https://p.example/",
        broadcast=lambda text, **kw: sent.append((text, kw)))


def test_notify_once_per_draft(tmp_path, monkeypatch):
    items = [{"svc": "whatsapp", "id": "a1", "summary": "Привет,  Костя"}]
    monkeypatch.setattr(drafts_mod, "listing", lambda _=None: {"drafts": items})
    sent: list = []
    me = _fake(tmp_path, sent)
    cls = monitor.MonitorPart
    cls.drafts_notify_tick(me)
    assert len(sent) == 1 and "WhatsApp" in sent[0][0] and "Привет, Костя" in sent[0][0]
    assert sent[0][1]["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"] == "https://p.example/?draft=whatsapp:a1"
    me._dn_at = 0
    cls.drafts_notify_tick(me)                              # тот же черновик — второго сообщения нет
    assert len(sent) == 1
    assert "whatsapp:a1" in json.loads((tmp_path / "drafts_notified.json").read_text())
    items.append({"svc": "notion", "id": "b2", "summary": "x"})
    cls.drafts_notify_tick(me)                              # раньше чем через 20 с — молчим
    assert len(sent) == 1
    me._dn_at = 0
    cls.drafts_notify_tick(me)
    assert len(sent) == 2 and "Notion" in sent[1][0]


def test_block_is_compact_and_in_flow():
    html = (WEB / "index.html").read_text(encoding="utf-8") + _SIMPLE
    css = re.search(r"\.fullyes \{[^}\n]*", html).group(0)
    assert "sticky" not in css and "fixed" not in css and "absolute" not in css      # не поверх ленты (20.12)
    js = (WEB / "js" / "drafts.js").read_text(encoding="utf-8")
    assert 'd.state !== "done"' in js and "data-drs-hide" in js and "uniq(" in js
