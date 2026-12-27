"""«Мессенджер» (T592, PR 2): экран грузится по кнопке из отдельного файла, ядро страницы почти не тронуто."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"


def test_screen_is_a_separate_module_loaded_by_button():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert page.count('part("hub")') == 2                                       # две шапки (полный и простой режим)
    assert 'src="js/hub.js"' not in page and "import(" not in page.split('part("hub")')[1][:80]
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    assert "export async function init" in js and "export async function open" in js
    assert 'api("/api/hub?probe=1")' in js and "enabled" in js                  # выключен модуль — кнопки нет


def test_css_classes_do_not_collide_with_the_core_and_no_system_dialogs():
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    assert 'classList.add("pick")' not in js and "prompt(" not in js   # .pick в ядре — отступ 16vh; окон браузера нет
    assert "confirmDanger" in js                                         # «Разъединить» — в одном окне подтверждения


def test_screen_sends_only_by_the_send_button_and_never_through_old_paths():
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    posts = {x for x in ("/api/hub/entity", "/api/hub/channel", "/api/hub/user", "/api/hub/import", "/api/hub/merge",
                         "/api/hub/send", "/api/inbox/reply", "/api/send")
             if x in js}
    assert posts == {"/api/hub/entity", "/api/hub/channel", "/api/hub/import", "/api/hub/merge", "/api/hub/send"}
    assert "confirmed: true" in js   # привязка чата — только нажатием человека


def test_demo_serves_the_screen():
    demo = (WEB / "js/demo.js").read_text(encoding="utf-8")
    assert 'path.startsWith("/api/hub")' in demo


def test_import_and_merge_need_a_human_click_and_show_a_preview():
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    assert js.count("confirmed: true") >= 3                                     # привязка, импорт и объединение
    assert 'act: "preview"' in js and 'act: "undo"' in js                       # предпросмотр и отмена объединения
    assert "disabled" in js and "группа — человеком не станет" in js            # группы не импортируются


def test_send_happens_only_on_the_button_with_the_channel_visible_and_not_for_members():
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    assert js.count('api("/api/hub/send"') == 1 and "data-send" in js           # один вызов, из кнопки
    assert 'meta?.role !== "owner"' in js and 'id="hubVia"' in js     # канал виден до отправки; участнику — нет
    assert "keydown" not in js.split("async function sendMsg")[1][:900] and "Enter" not in js   # Enter не отправляет


def test_send_carries_a_stable_operation_id_the_seen_channel_and_waits_for_the_real_outcome():
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    body = js.split("async function sendMsg")[1].split("\nasync function ")[0]
    assert "op: sendOp.id" in body and "svc: opt.dataset.svc" in body and "chat: opt.dataset.chat" in body
    assert "sendOp.key !== key" in body                                  # тот же текст и адресат — та же операция
    assert "— выберите канал —" in js and "ways.length > 1" in js        # при нескольких каналах первый не выбран
    assert "/api/hub/send/state" in js and "Результат неизвестен" in js  # исход показываем честно, не «отправлено»
    assert "e.archived || e.merged_into" in js                           # из архивной и объединённой — не пишем
