"""Карточка черновика «Да / Изменить / Нет»: видно ВЕСЬ текст, правка без потерь (владелец 26.12: «при исправлении не
весь текст съедается, надо проработать логику подтверждения»)."""
from pathlib import Path

from gas_pult import drafts
from gas_pult.connectors import _core

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "drafts.js").read_text("utf-8")


def test_full_text_and_recipient_reach_the_card(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    text = "Условия договора: " + "оплата в срок, " * 120                       # ≈1800 знаков
    _core.propose("whatsapp", "send", {"chat": "79001234567@s.whatsapp.net", "text": text},
                  "Отправить в WhatsApp «Иван»: " + text[:300])
    d = drafts.listing(None)["drafts"][0]
    assert d["text"] == text and d["to"] == "79001234567@s.whatsapp.net"        # не summary[:300] и не [:600]
    assert len(d["summary"]) < len(text)


def test_text_is_capped_at_4000_like_params(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    _core.propose("whatsapp", "send", {"chat": "1@s.whatsapp.net", "text": "я" * 5000}, "x")
    assert len(drafts.listing(None)["drafts"][0]["text"]) == 4000


def test_card_shows_text_to_and_explicit_cut_note():
    assert "d.text || d.summary" in JS and "Показать полностью" in JS and "Кому:" in JS
    assert "Показаны первые" in JS and "Показано не всё" in JS               # если показано не всё — так и написано


def test_edit_keeps_draft_and_never_overwrites_chat_input():
    i = JS.index("// «Попросить агента переделать»")
    redo = JS[i:]
    assert "inp.value" not in JS and "$(SIM?.on" not in JS                        # поле ввода чата не трогаем
    assert redo.index('api("/api/send"') < redo.index('api("/api/drafts/no"')     # черновик снимаем ПОСЛЕ правки
    assert "Черновик остался как был" in redo                                      # сбой — черновик цел
    assert "[data-drf-cancel]" in JS and "edits.delete(key); after?.(); return;" in JS     # «Отмена» — без сервера
    pick = JS[JS.index("const pick ="):JS.index("const b = e.target.closest(")]
    assert 'api("/api/drafts/no"' not in pick                                      # «Изменить» черновик не снимает
