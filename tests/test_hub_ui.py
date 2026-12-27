"""«Мессенджер» (T592, PR 2): экран грузится по кнопке из отдельного файла, ядро страницы почти не тронуто."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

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


def test_messenger_v2_layout_card_dictation_and_delegate():
    """Новый вид мессенджера: поиск, вкладки, меню «+», огонёк на телефоне, карточка по имени, диктовка, «Поручить»."""
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    assert 'id="hubSearch"' in js and 'data-htab="agents"' in js and 'data-htab="chats"' in js
    assert "data-plus" in js and "data-lights" in js
    assert "data-card=" in js and "function openCard(" in js and "data-unlink=" in js
    assert "data-mmenu=" in js and "delegateMsg(" in js and "/api/inbox/task" in js and "/api/tasks/add" in js
    assert 'id="hubMic"' in js and "HUB_MIC" in js and "micDown(" in js
    assert "listScroll" in js and "feedScroll" in js and "drafts[" in js


def test_hub_i18n_keys_complete_in_ru_and_en():
    ru = json.loads((WEB / "i18n/ru.json").read_text(encoding="utf-8"))
    en = json.loads((WEB / "i18n/en.json").read_text(encoding="utf-8"))
    hub_ru = {k for k in ru if k.startswith("hub.")}
    hub_en = {k for k in en if k.startswith("hub.")}
    assert hub_ru and hub_ru == hub_en
    for st in ("busy", "dialog", "idle", "stopped", "sleep"):
        assert f"hub.st.{st}" in ru and f"hub.st.{st}" in en
        assert ru[f"hub.st.{st}"] not in ("busy", "idle", "dialog", "stopped", "sleep")
        assert en[f"hub.st.{st}"] not in ("busy", "idle", "dialog", "stopped", "sleep")


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_no_chat_is_dropped_and_agent_statuses_localized():
    """Ни один чат из прежнего списка (люди без каналов, с каналами, не привязанные, агенты) не пропадает."""
    hub_url = (WEB / "js/hub.js").as_uri()
    script = f"""
import {{ buildChats, buildAgents, agentStatusLabel }} from {json.dumps(hub_url)};

const state = {{
  people: [
    {{ id: "e-1", kind: "human", name: "Анна (склад)", channels: [{{ id: "c-1", svc: "whatsapp", chat: "1@wa" }}] }},
    {{ id: "e-2", kind: "human", name: "Борис", channels: [] }},
    {{ id: "e-3", kind: "human", name: "анна (склад)", channels: [{{ id: "c-3", svc: "max", chat: "42" }}] }},
  ],
  agents: [
    {{ id: "a-1", kind: "agent", name: "Собственный агент", note: "дежурный" }},
  ],
  unlinked: [
    {{ svc: "max", chat: "42", title: "Анна (склад)", ts: 1700000900, line: "Привезли витрины", channel: "MAX" }},
    {{ svc: "mail", chat: "b:7", title: "Магазин", ts: 1700000200, line: "Счёт", channel: "Почта" }},
  ],
  merge_suggest: [{{ a: {{ id: "e-1" }}, b: {{ id: "e-3" }} }}],
}};
const inbox = [
  {{ id: "w1", svc: "whatsapp", chat: "1@wa", ts: 1700000500, line: "Добрый день", unread: true }},
  {{ id: "w2", svc: "whatsapp", chat: "1@wa", ts: 1700001000, line: "Где ставить?", unread: true }},
];
const sessions = [
  {{ id: "@1", name: "orders", title: "Заказы", status: "busy" }},
  {{ id: "@2", name: "morning", title: "Утро", status: "dialog" }},
  {{ id: "@3", name: "replies", title: "Ответы", status: "idle" }},
  {{ id: "@4", name: "bot", title: "Бот", status: "stopped" }},
];

const chats = buildChats(state, inbox, {{}});
const ids = chats.map((x) => x.id);
const expected = ["e-1", "u:max:42", "u:mail:b:7", "e-3", "e-2"];
if (ids.length !== expected.length || !expected.every((id) => ids.includes(id))) {{
  console.error("missing chats", ids);
  process.exit(2);
}}
if (ids[0] !== "e-1" || ids[1] !== "u:max:42" || ids[2] !== "u:mail:b:7") {{
  console.error("wrong sort order", ids);
  process.exit(3);
}}
if (chats[0].unread !== 2 || chats[0].line !== "Где ставить?") {{
  console.error("wrong unread/line", chats[0]);
  process.exit(4);
}}

const agRu = buildAgents(sessions, state.agents, "ru");
const agEn = buildAgents(sessions, state.agents, "en");
if (agRu.length !== 5 || agEn.length !== 5) {{
  console.error("missing agents", agRu.length);
  process.exit(5);
}}
for (const a of [...agRu, ...agEn]) {{
  if (/\\b(busy|idle|dialog|stopped|sleep)\\b/i.test(a.statusText)) {{
    console.error("raw status leaked", a);
    process.exit(6);
  }}
}}
if (agentStatusLabel("busy", "ru") !== "работает" || agentStatusLabel("idle", "en") !== "ready") {{
  console.error("bad status translation");
  process.exit(7);
}}
console.log("OK");
"""
    r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "OK" in r.stdout

