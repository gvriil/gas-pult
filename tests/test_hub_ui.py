"""«Мессенджер» (T592, PR 2): экран грузится по кнопке из отдельного файла, ядро страницы почти не тронуто."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"


def test_screen_is_a_separate_module_loaded_by_button():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert page.count('part("hub")') == 3                     # две шапки (полный и простой режим) и узкая полоса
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
    assert "/api/hub/mark" in js and "/api/hub/folder" in js                    # отметки: ничего не отправляют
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
    assert 'if (!canSend()) return "";' in js and 'id="hubVia"' in js     # канал виден до отправки; участнику — нет
    assert "keydown" not in js.split("async function sendMsg")[1][:900] and "Enter" not in js   # Enter не отправляет


def test_send_carries_a_stable_operation_id_the_seen_channel_and_waits_for_the_real_outcome():
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    body = js.split("async function sendMsg")[1].split("\nasync function ")[0]
    assert "op: sendOp.id" in body and "svc: opt.dataset.svc" in body and "chat: opt.dataset.chat" in body
    assert "sendOp.key !== key" in body                                  # тот же текст и адресат — та же операция
    assert "— выберите канал —" in js and "ways.length > 1" in js        # при нескольких каналах первый не выбран
    assert "/api/hub/send/state" in js and "Результат неизвестен" in js  # исход показываем честно, не «отправлено»
    assert "e.archived || e.merged_into" in js                           # из архивной и объединённой — не пишем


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


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_default_reply_channel_duplicate_channels_and_offline_warning():
    """Канал ответа по умолчанию — последний входящий (в том числе при двух одинаковых каналах), при нескольких
    каналах без входящих канал не выбран (явный выбор), ручной выбор живёт до ухода из диалога, а при канале не на
    связи предупреждаем до отправки."""
    hub_url = (WEB / "js/hub.js").as_uri()
    script = f"""
import {{ pickDefaultChannel, wayLabel, channelStatusWarning }} from {json.dumps(hub_url)};

const ways = [
  {{ id: "c-wa-1", svc: "whatsapp", chat: "111@s.whatsapp.net" }},
  {{ id: "c-wa-2", svc: "whatsapp", chat: "222@s.whatsapp.net", from: "Анна (рабочий)" }},
  {{ id: "c-max", svc: "max", chat: "max:42" }},
];

// 1) Последнее входящее — из MAX, даже если после него было наше исходящее в WhatsApp
const msgs1 = [
  {{ cid: "c-wa-1", svc: "whatsapp", mine: false }},
  {{ cid: "c-max", svc: "max", mine: false }},
  {{ cid: "c-wa-1", svc: "whatsapp", mine: true }},
];
if (pickDefaultChannel(ways, msgs1, "") !== "c-max") process.exit(2);

// 2) Два одинаковых канала (два WhatsApp): выбор по точному cid последнего входящего, а не первого попавшегося
const msgsDupCid = [
  {{ cid: "c-wa-1", svc: "whatsapp", chat: "111@s.whatsapp.net", mine: false }},
  {{ cid: "c-wa-2", svc: "whatsapp", chat: "222@s.whatsapp.net", mine: false }},
];
if (pickDefaultChannel(ways, msgsDupCid, "") !== "c-wa-2") process.exit(3);

// 3) Два одинаковых канала без cid: различаем по (svc, chat)
const msgsDupChat = [
  {{ svc: "whatsapp", chat: "222@s.whatsapp.net", mine: false }},
];
if (pickDefaultChannel(ways, msgsDupChat, "") !== "c-wa-2") process.exit(4);

// 4) Несколько каналов без входящих — пусто («— выберите канал —»); один канал — сразу выбран
if (pickDefaultChannel(ways, [], "") !== "") process.exit(10);
if (pickDefaultChannel([ways[0]], [], "") !== "c-wa-1") process.exit(11);

// 5) Подписи двух одинаковых каналов в селекте различимы
const l1 = wayLabel(ways[0], ways), l2 = wayLabel(ways[1], ways);
if (l1 === l2 || !l1.includes("111") || !l2.includes("Анна (рабочий)")) process.exit(5);

// 6) Ручной выбор человека перекрывает автовыбор до ухода из диалога
if (pickDefaultChannel(ways, msgs1, "c-wa-1") !== "c-wa-1") process.exit(6);

// 7) Предупреждение до отправки, если канал не на связи (wait / login), и пусто для ok
const lights = [
  {{ svc: "whatsapp", title: "WhatsApp", state: "ok" }},
  {{ svc: "max", title: "MAX", state: "wait" }},
  {{ svc: "telegram", title: "Telegram", state: "login" }},
];
if (channelStatusWarning("whatsapp", lights, "ru") !== null) process.exit(7);
const wRu = channelStatusWarning("max", lights, "ru");
const lEn = channelStatusWarning("telegram", lights, "en");
if (!wRu || wRu.state !== "wait" || !wRu.text.includes("MAX")) process.exit(8);
if (!lEn || lEn.state !== "login" || !lEn.text.includes("Telegram")) process.exit(9);

console.log("OK");
"""
    r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "OK" in r.stdout


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_request_race_guard_drops_stale_responses():
    """Гонка запросов: устаревший ответ (A1 медленнее B или повторного A2, либо после ухода назад) отбрасывается."""
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    assert "const g = ++gen;" in js and "g !== gen" in js and "manualVia = null;" in js
    hub_url = (WEB / "js/hub.js").as_uri()
    script = f"""
import {{ createSeqGuard }} from {json.dumps(hub_url)};

const g = createSeqGuard();
const applied = [];
const fetchSim = (name, ms, token) => new Promise((res) => setTimeout(() => {{
  if (g.isCurrent(token)) applied.push(name);
  res();
}}, ms));

// Сценарий: открыли A (медленный 40 мс) -> переключили на B (10 мс) -> вернулись в A (15 мс)
const tA1 = g.next();
const pA1 = fetchSim("A1-stale", 40, tA1);
const tB = g.next();
const pB = fetchSim("B-mid", 10, tB);
const tA2 = g.next();
const pA2 = fetchSim("A2-fresh", 15, tA2);
await Promise.all([pA1, pB, pA2]);
if (JSON.stringify(applied) !== JSON.stringify(["A2-fresh"])) {{
  console.error("race leaked", applied);
  process.exit(2);
}}

// Уход назад (invalidate) отменяет незавершённый запрос
const tC = g.next();
const pC = fetchSim("C-after-back", 10, tC);
g.invalidate();
await pC;
if (applied.length !== 1) {{
  console.error("invalidate failed", applied);
  process.exit(3);
}}
console.log("OK");
"""
    r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "OK" in r.stdout


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_soobshcheniya_rename_tabs_back_media_groups_and_status_bar():
    """T620: «Сообщения», вкладки «Чаты / Почта / Агенты», пошаговый «Назад», вложения, группы, каналы, статус."""
    ru = json.loads((WEB / "i18n/ru.json").read_text(encoding="utf-8"))
    en = json.loads((WEB / "i18n/en.json").read_text(encoding="utf-8"))
    assert ru["hub.title"] == "Сообщения" and en["hub.title"] == "Messages"
    assert ru["hub.tab.mail"] == "Почта" and en["hub.tab.mail"] == "Mail"
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'LL("hub.title", "Сообщения")' in page
    js = (WEB / "js/hub.js").read_text(encoding="utf-8")
    match_js = (WEB / "js/hubmatch.js").read_text(encoding="utf-8")
    assert 'data-htab="mail"' in js and "hubStatusBar" in js and "data-login=" in js
    assert "popstate" in js and "BackButton" in js and "hub-back-card" in js and "hm-back" in match_js
    assert "hub-ro" in js and "hub-msg-author" in js and "/api/hub/send-file" in js and "/api/hub/media" in js

    hub_url = (WEB / "js/hub.js").as_uri()
    script = f"""
import {{
  buildChats, annotate, inTab, stepBackAction, canSendFile, mediaUrl, fmtSize, fmtDur,
}} from {json.dumps(hub_url)};

const S = {{
  people: [
    {{ id: "e-1", name: "Анна", channels: [{{ id: "c-1", svc: "max", chat: "42" }}] }},
    {{
      id: "e-2", name: "Иван",
      channels: [{{ id: "c-2", svc: "whatsapp", chat: "1@wa" }}, {{ id: "c-3", svc: "mail", chat: "b:9" }}],
    }},
  ],
  unlinked: [
    {{ svc: "mail", chat: "b:7", title: "Магазин" }},
    {{ svc: "whatsapp", chat: "77@g.us", kind: "group", title: "Смена" }},
    {{ svc: "telegram", chat: "-1009", kind: "channel", title: "Новости" }},
  ],
}};
const rows = annotate(buildChats(S, []), S);
const inChats = rows.filter((r) => inTab(r, "chats")).map((r) => r.id);
const inMail = rows.filter((r) => inTab(r, "mail")).map((r) => r.id);
const union = new Set([...inChats, ...inMail]);
if (union.size !== rows.length) process.exit(2);
if (inChats.includes("u:mail:b:7") || !inMail.includes("u:mail:b:7")) process.exit(3);
if (!inChats.includes("e-2") || !inMail.includes("e-2")) process.exit(4);

// Пошаговый «Назад»: приоритет слоёв
const steps = [
  [{{ ask: true, viewer: true }}, "ignore"],
  [{{ pop: true, viewer: true }}, "pop"],
  [{{ viewer: true, card: true }}, "viewer"],
  [{{ hubmatch: true, card: true }}, "hubmatch"],
  [{{ mergePreview: true, card: true }}, "merge-preview"],
  [{{ card: true, subview: true }}, "card"],
  [{{ subview: true }}, "list"],
  [{{}}, "close"],
];
for (const [st, exp] of steps) {{
  if (stepBackAction(st) !== exp) {{
    console.error("stepBack mismatch", st, stepBackAction(st), exp);
    process.exit(5);
  }}
}}

// Скрепка только при готовности бэкенда
if (canSendFile({{}}) || canSendFile({{ send_file: false }})) process.exit(6);
if (!canSendFile({{ send_file: true }}) || !canSendFile({{ capabilities: {{ send_file: true }} }})) process.exit(7);

// Адрес медиа, размер и длительность
const u = mediaUrl({{ id: "m1", svc: "telegram", chat: "42", has_media: true }});
if (u !== "/api/hub/media?svc=telegram&chat=42&id=m1") process.exit(8);
if (mediaUrl({{ id: "m1", svc: "telegram", chat: "42", has_media: false }}) !== "") process.exit(9);
if (fmtSize(1540000, "ru") !== "1.5 МБ" || fmtSize(28400, "en") !== "28 KB") process.exit(10);
if (fmtDur(14) !== "0:14" || fmtDur(75) !== "1:15") process.exit(11);
console.log("OK");
"""
    r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "OK" in r.stdout
