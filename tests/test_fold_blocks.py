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
    assert "Раньше · " in TASKS and "86400e3" in TASKS         # сутки — сразу, остальное по раскрытию
    body = TASKS[TASKS.index("function trkDoneHtml"):TASKS.index("function trkPaint")]
    assert "удал" not in body.lower()


def test_waiting_yes_block_folds_and_remembers():
    assert "data-fold-yes" in DRAFTS and "localStorage.setItem(FOLD" in DRAFTS \
        and 'v === "1"' in DRAFTS and "getItem(FOLD)" in DRAFTS
    assert 'aria-expanded="${open}"' in DRAFTS and "box.__fold" in DRAFTS   # один обработчик


def test_brief_groups_fold_and_remember():
    brief = (JS / "brief.js").read_text(encoding="utf-8")
    for part in ('const GF = "gp.fold.brief"', "export function gfWire", "h3[data-gf]", "MutationObserver", "gf-off",
                 "gfWire(bg);"):
        assert part in brief, part
    assert ".grp.gf-off > :not(h3) { display: none; }" in brief


def test_banners_close_with_memory_and_can_be_returned():
    html = (JS.parent / "index.html").read_text(encoding="utf-8")
    assert 'id="demoX"' in html and 'store("demoHide", "1")' in html and "demoShowBar" in html     # демо-плашка
    conn = (JS / "connections.js").read_text(encoding="utf-8")
    assert "data-hide-note" in conn and "data-fold-on" in conn and 'NOTE_KEY = "gp.hide.connNote"' in conn
    st = (JS / "settings.js").read_text(encoding="utf-8")
    assert "Вернуть скрытые подсказки" in st and "gp.hide.connNote" in st and 'store("notifyAsked", "")' in st
