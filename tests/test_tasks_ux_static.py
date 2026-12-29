"""Статические проверки интерфейса задач: читают index.html и js/tasks.js, без сервера и браузера (T550, T21.11).
Вынесены из test_tasks_ux.py, чтобы пойти в быстрый набор ``static`` (архитектурный разбор 26.12)."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def test_header_button_in_core():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert len(index.encode()) < 770_000
    top = index[index.index('<header class="top" id="top">'):index.index("</header>")]
    assert top.index('id="tasksTop"') < top.index('id="chatMoreBtn"')          # справа, рядом с ⋯
    assert "function tasksTop()" in index and "b.hidden = !PERS() || SIM.on" in index   # T550: и участнику, админу
    assert '$("tasksTop").onclick = $("sTasks").onclick = openTasks' in index
    assert 'const openTasks = () => part("tasks").then(() => tasksOpen()' in index
    assert "body.focus #tasksTop { display: none !important; }" in index


def test_cards_tone_and_quick_add():
    js = (WEB / "js" / "tasks.js").read_text(encoding="utf-8")
    assert "border: 1px solid var(--border-subtle); border-radius: 12px;" in js        # карточка: рамка 1 px, радиус 12
    assert ".tsk-c.t-over { border-color: var(--tq-red); }" in js                     # просроченные — заметно
    assert "font-size: calc(15px * var(--fz, 1)); font-weight: 600;" in js            # заголовок 15/600
    assert 'const tone = (t) => (t.status === "done" ? "g" : t.overdue ? "over"' in js
    assert 'data-done="${esc(t.id)}"' in js and 'data-more="${esc(t.id)}"' in js       # «Готово» и ⋯
    assert 'tr("из чата", "from chat")} «${esc(ch)}»' in js and 'class="tsk-chat" data-chat=' in js
    assert '<form class="tsk-add"' in js and 'id="tskDue" type="date"' in js           # одна строка + срок по желанию
    assert not [c for c in js if ord(c) >= 0x1F300]                                    # без эмодзи
