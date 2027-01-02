"""UX-обзор «Задачи и каналы» lgd-1.34.3 (T453, T455, T456, T463): поиск по поручениям, «Задачи» в простом режиме,
свои задачи выше, карточка решения."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
TASKS = (WEB / "js" / "tasks.js").read_text(encoding="utf-8")
DEC = (WEB / "js" / "decision.js").read_text(encoding="utf-8")


def test_search_covers_tracks_t453():
    i = TASKS.index('bg.querySelector("#tskFind").addEventListener')
    body = TASKS[i:i + 1200]
    assert "TRK?.tasks" in body and "trkCard" in body and "Assignments" in body


def test_own_tasks_first_and_tracks_collapsed_t463():
    assert TASKS.index('id="trkJump"') < TASKS.index("${body}<div id=\"trkBox\">")      # свои группы — до «Поручений»
    assert "off = red ? !!f.trk : !f.trkopen" in TASKS                                  # без срочных — одна строка
    assert "Поручения требуют внимания" in TASKS


def test_decision_card_t456_t476():
    assert ".dc .dt { padding-right: 124px; }" in DEC  # «Подсказать» не наезжает
    assert "position: sticky" not in DEC  # липкая панель закрывала варианты
    assert '<div class="acts main">${answers}</div>' in DEC and '<details class="dmore">' in DEC
    assert "extra.length ? extra.map" in DEC  # есть варианты — без «Да / Нет»


def test_viewport_allows_zoom_t477():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "maximum-scale" not in html.split("</head>")[0] and "user-scalable" not in html.split("</head>")[0]
    assert "@media (pointer: coarse) { input:not([type=checkbox])" in html and "font-size: max(16px, 1em)" in html


def test_inbox_empty_has_next_step_t486():
    inbox = (WEB / "js" / "inbox.js").read_text(encoding="utf-8")
    assert "data-ibconn" in inbox and 'go("go:integrations")' in inbox


def test_simple_mode_has_tasks_button_t455():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="sTasks"' in html and 'sb.hidden = !PERS() || !SIM.on' in html
    assert 'SIM.on = true; document.body.classList.add("simple-on"); tasksTop();' in html
    for lang in ("ru", "en"):
        assert '"s.tasks"' in (WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8")


def test_inbox_to_task_one_tap_t505_t514():
    inbox = (WEB / "js" / "inbox.js").read_text(encoding="utf-8")
    assert 'id="ibOpenTask"' in inbox and "taskSheet(t, toInbox)" in inbox
    assert "sh.remove();\n      } catch" not in inbox
    assert "поручение — ещё и по исполнителю" in TASKS                       # подпись не обещает лишнего


def test_task_card_touch_targets_and_help_gap_t532_t533():
    conn = (WEB / "js" / "connections.js").read_text(encoding="utf-8")
    assert ".sheet .tsk-acts button { width: 44px; height: 44px;" in TASKS
    assert ".tsk-ok .i { width: 14px; height: 14px; opacity: .4; }" in TASKS            # галочка видна без наведения
    assert ".sheet.tsk .tsk-add { margin-top: 20px; }" in TASKS
    assert ".cn-jump button { flex: none; min-height: 44px;" in conn


def test_decision_back_on_top_and_mic_hidden_on_connections_t549_t558():
    voice = (WEB / "js" / "onevoice.js").read_text(encoding="utf-8")
    assert 'class="dc-back" data-a="back"' in DEC and ".dc .dc-back {" in DEC
    assert "body:has(.cn-search) #oneMic" in voice


def test_decision_one_back_accent_first_tile_text_wraps_t581_t583_t584():
    conn = (WEB / "js" / "connections.js").read_text(encoding="utf-8")
    assert DEC.count('data-a="back"') == 1                           # кнопка возврата одна — сверху
    assert '`<button class="btn${i === pick ? "" : " ghost"}" data-o=' in DEC  # акцент — у рекомендованного (T673)
    assert "-webkit-line-clamp: 2" in conn                            # пояснение плитки — до двух строк


def test_search_covers_own_task_assignee_t432():
    i = TASKS.index('bg.querySelector("#tskFind").addEventListener')
    assert '${t.who || ""}' in TASKS[i:i + 800]               # свои задачи — и по ответственному (T432, T582)


def test_inbox_row_has_to_task_button_for_owner_t574():
    inbox = (WEB / "js" / "inbox.js").read_text(encoding="utf-8")
    assert 'data-mk="${esc(x.id)}"' in inbox and 'meta?.role === "owner"' in inbox   # «В задачу» в строке — владельцу
    assert '"/api/inbox/task", { id: mkb.dataset.mk }' in inbox      # то же действие, что в карточке


def test_errors_are_human_and_not_silent_t576():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "function errText(e, what" in html and "Нет связи с сервером. Проверьте интернет" in html
    for name in ("tasks", "sconnect", "connhealth", "connections"):
        js = (WEB / "js" / f"{name}.js").read_text(encoding="utf-8")
        assert "e.message" not in js.replace("e?.message", "") and "err.message" not in js, name   # сырого текста нет
    sconnect = (WEB / "js" / "sconnect.js").read_text(encoding="utf-8")
    assert "Поручения не загрузились" in TASKS and "Мессенджеры не загрузились" in sconnect


def test_space_views_have_no_raw_error_text_t576():
    js = (WEB / "js" / "spaceviews.js").read_text(encoding="utf-8")
    assert ".message" not in js and "errText(" in js


def test_mail_check_errors_are_russian_t576():
    import socket
    import ssl

    from gas_pult import mailsetup
    for e in (TimeoutError("timed out"), socket.gaierror(-2, "Name or service not known"), ConnectionRefusedError(),
              ssl.SSLError("CERTIFICATE_VERIFY_FAILED"), OSError("boom")):
        t = mailsetup._net(e)
        assert any("а" <= c.lower() <= "я" for c in t) and "timed out" not in t and "boom" not in t


def test_find_visible_for_any_nonempty_list_t679():
    assert "const FIND_FROM = 1;" in TASKS and 'TASKS.filter(mine).length < FIND_FROM ? " hidden"' in TASKS
    assert ".tsk-find[hidden] { display: none; }" in TASKS
    assert 'sh.querySelector("#tskNew").focus()' not in TASKS       # T679: курсор сам в «Добавить» не прыгает
    assert 'else { const h = sh.querySelector("h3"); h.tabIndex = -1; h.focus(' in TASKS  # телефон: заголовок
    assert 'if (pc && fd && !fd.hidden) fd.focus(' in TASKS  # T799: ПК — в поиск
    assert "(TRK?.tasks || []).length >= FIND_FROM) fd.hidden = false" in TASKS         # поручения тоже считаются
    assert ".tsk-jump { display: block; width: calc(100% - 32px); min-height: 44px;" in TASKS   # зона нажатия — 44


def test_simple_mode_shows_offline_bar_t576_t512():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    rule = next(x for x in html.splitlines() if "body.simple-on #sideGrip" in x)
    assert "#net" not in rule                         # плашка «Нет связи» в простом режиме видна


def test_assignment_card_looks_like_task_card_t678():
    """T678 (вариант А): поручение — в виде карточки задачи; поручения, группы, подписи и действия прежние."""
    body = TASKS[TASKS.index("function trkCard(t)"):TASKS.index("// Действия владельца на карточке")]
    assert 'class="tsk-c trk-c t-${trkTone(t)}"' in body and 'class="tsk-m"' in body and 'class="tsk-t"' in body
    assert "TRK_T[t.state]" in body and "trkActs(t)" in body and "Подробнее" in body      # ничего не убрано
    assert '"нужно_решение": "ждёт вас"' in TASKS and 'data-fold="trkdone"' in TASKS     # статусы и группы — как были


def test_dates_and_status_text_t676():
    """T676: срок везде через dayName (не ISO), статус текстом рядом с полоской; подписи как в решении"""
    tk = (WEB / "js" / "tasks.js").read_text(encoding="utf-8")
    dc = (WEB / "js" / "decision.js").read_text(encoding="utf-8")
    assert "day: dayName" in tk and "dd(t.due)" in dc and "dd(String(t.answer_at)" in dc
    assert 'tr("срок ", "due ") + dayName(t.due)' in tk
    assert '"Срок: " + t.due' in tk and '"Срок: " + dayName' not in tk      # в чат агенту — с годом
    assert "esc(t.due)" not in dc
    assert '(t.status === "todo" || t.status === "doing") && `<span class="st">${esc(ST_T[t.status])}' in tk
    assert 'todo: tr("новая", "new")' in tk and 'todo: tr("новая", "new")' in dc
    assert 'doing: tr("в работе", "in progress")' in tk and 'doing: tr("в работе", "in progress")' in dc
