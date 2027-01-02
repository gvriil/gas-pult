"""«Мессенджер»: экран стирания человека — только нажатие человека, предпросмотр, копия для отката (GDPR, ст. 17)."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
JS = (WEB / "js/hub.js").read_text(encoding="utf-8")


def test_erase_is_a_button_with_preview_and_a_confirm_window():
    assert 'data-erase="${esc(e.id)}"' in JS                                 # кнопка в карточке человека
    assert '{ act: "erase_preview", id: eid }' in JS                         # сначала предпросмотр: что сотрётся
    assert 'act: "erase", id: eid, confirmed: true' in JS                    # стирание — только с confirmed
    assert "confirmAsk(" in JS[JS.index("async function erasePreview"):JS.index("async function erasedView")]
    assert "prompt(" not in JS and "confirm(" not in JS.replace("confirmAsk(", "").replace("confirmDanger(", "")


def test_copies_are_listed_and_restore_or_purge_need_a_click():
    part = JS[JS.index("async function erasedView"):JS.index("async function importView")]
    assert 'act: "erase_restore", backup: b.dataset.eback, confirmed: true' in part
    assert "act: \"erase_purge\", backup: b.dataset.epurge, confirmed: true" in part
    assert "confirmAsk(" in part                                             # «Стереть копию» — с подтверждением
    assert "setInterval" not in part and "setTimeout" not in part            # ничего по таймеру


def test_demo_and_i18n_know_the_erase_texts():
    import json
    demo = (WEB / "js/demo.js").read_text(encoding="utf-8")
    assert "erase_preview" in demo and "erase_purge" in demo
    ru = json.loads((WEB / "i18n/ru.json").read_text(encoding="utf-8"))
    en = json.loads((WEB / "i18n/en.json").read_text(encoding="utf-8"))
    keys = {k for k in ru if k.startswith(("hub.erase.", "hub.card.erase"))}
    assert len(keys) >= 14 and keys == {k for k in en if k.startswith(("hub.erase.", "hub.card.erase"))}
