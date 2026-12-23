"""«Входящие» (js/inbox.js): колокольчик со счётчиком в обеих шапках, лента, фильтр, вкладка «Пульт», ответ."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "src/gas_pult/web"
JS = (ROOT / "js/inbox.js").read_text(encoding="utf-8")


def test_bell_in_both_headers_with_badge():
    assert '["inboxBtn", "settingsBtn"], ["inboxBtnS", "sSet"]' in JS and "ic(\"bell\")" in JS and 'class="bdg"' in JS
    assert 'api("/api/inbox?limit=1")).total' in JS and "setInterval(poll, 60000)" in JS


def test_addresses_of_server_contract():
    urls = ("/api/inbox?limit=50", "/api/inbox?tab=pult", "/api/inbox/read", "/api/inbox/reply", "/api/inbox/chat?svc=")
    for url in urls:
        assert url in JS, url
    assert "{ svc: ch } : { all: true }" in JS and "{ ids: [x.id] }" in JS        # «прочитано» — только в пульте


def test_reply_is_a_draft_waiting_for_yes():
    assert "Ответ готов. Нажмите «Да»" in JS and "в самом сервисе отметки нет" in JS
    assert "x.reply && OWN ?" in JS                                                   # нельзя ответить — только прочитать


def test_opened_for_owner_only_in_core():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert 'PERS()) part("inbox")' in html and '["owner", "member", "admin"]' in html


def test_make_task_one_tap_and_task_search_exist():
    """T378: в карточке сообщения «Сделать задачей» → POST /api/inbox/task; T379: в шторке «Задачи» — поиск."""
    assert 'id="ibTask"' in JS and '"/api/inbox/task", { id: x.id }' in JS and "t.dup" in JS
    tasks = (ROOT / "js/tasks.js").read_text(encoding="utf-8")
    assert 'id="tskFind"' in tasks and "tsk-finding" in tasks and "#tskFound" in tasks


def test_errors_are_not_silent_and_health_is_not_green_before_first_check():
    """T380: при сбое мессенджеры — текст и «Повторить», задачи — понятная фраза; T388: «Сбоев нет» после проверки."""
    msg = (ROOT / "js/messengers.js").read_text(encoding="utf-8")
    assert "data-retry" in msg and 'box.innerHTML = ""; return;' not in msg
    assert "Задачи не загрузились" in (ROOT / "js/tasks.js").read_text(encoding="utf-8")
    ch = (ROOT / "js/connhealth.js").read_text(encoding="utf-8")
    assert "Ещё не проверяли" in ch and "verified.length ? \"Сбоев нет\"" in ch
