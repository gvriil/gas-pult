"""Сворачивание блоков (владелец 20.12): «Поручения» — сделанное внизу свёрнуто; «Ждут вашего Да» — по заголовку."""
from pathlib import Path

JS = Path(__file__).resolve().parent.parent / "src/gas_pult/web/js"
TASKS = (JS / "tasks.js").read_text(encoding="utf-8")
DRAFTS = (JS / "drafts.js").read_text(encoding="utf-8")


def test_done_tracks_go_to_collapsed_group_at_bottom():
    assert 'const trkDone = (t) => t.state === "готово" || t.state === "закрыта"' in TASKS
    assert "t.open && !trkDone(t)" in TASKS                                        # сверху — только действующие
    assert 'const off = !f.trkdone' in TASKS                                       # «сделано» свёрнуто по умолчанию
    assert TASKS.index('<div id="trkBox">') < TASKS.index('${body}') < TASKS.index('<div id="trkDone">')   # внизу окна
    assert "Раньше · " in TASKS and "86400e3" in TASKS                    # последние сутки — сразу, остальное по раскрытию
    body = TASKS[TASKS.index("function trkDoneHtml"):TASKS.index("function trkPaint")]
    assert "удал" not in body.lower()


def test_waiting_yes_block_folds_and_remembers():
    assert "data-fold-yes" in DRAFTS and "localStorage.setItem(FOLD" in DRAFTS and 'getItem(FOLD) === "1"' in DRAFTS
    assert 'aria-expanded="${!off}"' in DRAFTS and "box.__fold" in DRAFTS      # один обработчик; перерисовка не раскрывает
