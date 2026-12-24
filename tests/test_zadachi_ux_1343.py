"""UX-обзор «Задачи и каналы» lgd-1.34.3 (T453, T455, T456, T463): поиск по поручениям, «Задачи» в простом режиме,
свои задачи выше, карточка решения."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
TASKS = (WEB / "js" / "tasks.js").read_text(encoding="utf-8")
DEC = (WEB / "js" / "decision.js").read_text(encoding="utf-8")


def test_search_covers_tracks_t453():
    i = TASKS.index('bg.querySelector("#tskFind").addEventListener')
    body = TASKS[i:i + 1200]
    assert "TRK?.tasks" in body and "trkCard" in body and "Поручения ·" in body


def test_own_tasks_first_and_tracks_collapsed_t463():
    assert TASKS.index('id="trkJump"') < TASKS.index("${body}<div id=\"trkBox\">")      # свои группы — до «Поручений»
    assert "off = red ? !!f.trk : !f.trkopen" in TASKS                                  # без срочных — одна строка
    assert "Поручения требуют внимания" in TASKS


def test_decision_card_t456():
    assert ".dc .dt { padding-right: 124px; }" in DEC                                   # «Подсказать» не наезжает
    assert ".dc .acts.main { position: sticky; bottom: 0;" in DEC and '<div class="acts main">' in DEC


def test_simple_mode_has_tasks_button_t455():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="sTasks"' in html and 'sb.hidden = meta?.role !== "owner" || !SIM.on' in html
    assert 'SIM.on = true; document.body.classList.add("simple-on"); tasksTop();' in html
    for lang in ("ru", "en"):
        assert '"s.tasks"' in (WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8")
