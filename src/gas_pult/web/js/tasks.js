// Задачи владельца (#203) — часть интерфейса по требованию (#191): ядро держит только кнопку «Задачи (N)» наверху,
// этот код грузится при первом нажатии (и заранее, в простое после первого показа).
// Владелец 14.11: «чтобы я понимал, какие задачи не решены и какие решены … сразу нажать, провалиться туда и
// продолжить работу». Нажал задачу — открывается её чат и карточка с действием: команда — «Выполнить» (тот же путь,
// что ▶ у ответа: код подтверждения для нового входа), позвонить — tel:, написать — черновик и Telegram (отправляет
// сам владелец), встреча — черновик события, решение — варианты: ответ уходит в чат задачи дословно.

const tr = (ru, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : ru);   // английский режим (T517); словарь i18n ради нескольких строк не заводим
const KIND_T = { command: tr("Выполнить команду", "Run a command"), call: tr("Позвонить", "Call"), write: tr("Написать", "Write"),
  meeting: tr("Встреча", "Meeting"), decision: tr("Решение", "Decision"), check: tr("Проверить", "Check"), other: tr("Другое", "Other") };
const KIND_IC = { command: "term", call: "phone", write: "mail", meeting: "cal", decision: "help", check: "eye", other: "tasks" };
// Статусы — одни слова везде (T578): Новая · В работе · Ждёт вас · Готово (сервер: tasks.STATUS_TITLES, taskcore, карточка решения)
const ST_T = { todo: tr("новая", "new"), doing: tr("в работе", "in progress"), waiting: tr("ждёт вас", "waiting for you"), done: tr("готово", "done") };
let TASKS = [];
// Остаёмся на месте (владелец 19.11: «если я там нажал что-то — они не должны закрываться, главное — вернуться туда же,
// где я был»): прокрутка списка запоминается, после действия список открывается на той же позиции, задача — с
// подсветкой, 5 секунд можно «Отменить».
let Y = 0, JUST = "";

async function tasksLoad() {
  TASKS = (await api("/api/tasks")).tasks || [];
  return TASKS;
}

// Название чата задачи — по смыслу (как в панели), не служебное имя окна tmux («tgi-0904»): сервер отдаёт имя окна
const chatName = (t) => { const s = sessions.find((x) => x.id === t.chat_now); return (s && (s.title || s.name)) || t.chat_title || t.chat_name || ""; };
async function tasksOpen() {
  try { await tasksLoad(); } catch (e) { return tasksFail(e); }
  tasksSheet();
}
// Сбой загрузки (T790): окно «Задачи» открывается всё равно — причина и «Повторить» остаются на экране, не пропадают через 7 с.
function tasksFail(e) {
  styles();
  document.querySelector(".sheet-bg [data-tasks-fail]")?.closest(".sheet-bg")?.remove();
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.tasks");
  bg.innerHTML = `<div class="sheet tsk" role="dialog" aria-label="${tr("Задачи", "Tasks")}" data-tasks-fail="1"><h3>${tr("Задачи", "Tasks")}</h3>
    <div class="result bad">${ic("warn")}<span>${esc(errText(e, tr("Задачи не загрузились", "Tasks did not load")))}</span></div>
    <button type="button" class="btn" id="tskRetry" style="margin-top:10px">${tr("Повторить", "Retry")}</button>
    <button class="cancel" data-close>${tr("Закрыть", "Close")}</button></div>`;
  bg.addEventListener("click", (ev) => { if (ev.target === bg || ev.target.closest("[data-close]")) bg.remove(); });
  document.body.append(bg);
  bg.querySelector("#tskRetry").onclick = (ev) => busy(ev.currentTarget, "…", async () => {
    try { await tasksLoad(); } catch (err) { return tasksFail(err); }
    bg.remove(); tasksSheet();
  });
}

// Группы (владелец 21.11, ориентир — Things, Todoist, Linear): «Срочно», «Сегодня», «Позже», «Сделано» (свёрнуто).
// Группу считает сервер (tasks.group, поле group); здесь — то же правило на случай старого ответа и для демо.
const FIND_FROM = 1;                       // T679 (намеренно отменяет T560 от 25.12, «поиск от 7 задач»): поиск виден при любом непустом списке (завершённые свёрнуты — без поиска их не найти)
const GROUPS = [["urgent", tr("Срочно", "Urgent")], ["today", tr("Сегодня", "Today")], ["later", tr("Позже", "Later")], ["done", tr("Сделано", "Done")]];
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
function taskGroup(t) {
  if (t.group) return t.group;
  if (t.status === "done") return "done";
  if (t.overdue || t.urgent === true || t.status === "waiting") return "urgent";
  return t.due === today() || t.status === "doing" ? "today" : "later";
}
// Тон карточки — полоса слева: просрочено и срочно — красный, ждёт вас — оранжевый, в работе — жёлтый, сделано — зелёный
const tone = (t) => (t.status === "done" ? "g" : t.overdue ? "over" : taskGroup(t) === "urgent" ? (t.status === "waiting" ? "o" : "r")
  : t.status === "doing" ? "y" : taskGroup(t) === "today" ? "a" : "");
// Напоминание на время (reminders.py): время — в поясе человека, как он сказал; «личное» — не в рабочей сводке
const remindText = (t) => {
  const [d, hm] = String(t.remind_at || "").split("T");
  if (!d || !hm || t.status === "done") return "";
  return (t.reminded_at ? tr("напомнил ", "reminded ") : tr("напомню ", "will remind "))  + dayName(d) + ", " + hm + (t.scope === "personal" ? tr(" · личное", " · personal") : "");
};
const dueText = (t) => {
  if (t.remind_at && t.status !== "done") return remindText(t);
  if (!t.due) return "";
  if (t.overdue) return tr("просрочено: ", "overdue: ") + dayName(t.due);
  return t.due === today() ? tr("сегодня", "today") : tr("до ", "by ") + dayName(t.due);
};
const dayName = (d) => { const x = new Date(d + "T12:00:00"); return isNaN(x) ? d : x.toLocaleDateString(tr("ru-RU", "en-GB"), { day: "numeric", month: "short" }); };
// Свёрнутые группы запоминаются в браузере (владелец 19.11: «таски удобно сворачивать по группировкам»);
// «Сделано» свёрнуто по умолчанию — флаг для него означает «развернули».
const FOLD_KEY = "gp.tasks.groups";
function folds() { try { return JSON.parse(localStorage.getItem(FOLD_KEY) || "{}") || {}; } catch (e) { return {}; } }
const folded = (k, f = folds()) => (k === "done" ? !f[k] : !!f[k]);
function fold(k) {
  if (k === "trk" && !(TRK?.tasks || []).some((t) => t.open && !trkDone(t) && trkRed(t))) k = "trkopen";   // T463: без срочных флаг — «развернули»
  const f = folds(); f[k] ? delete f[k] : (f[k] = 1);
  try { localStorage.setItem(FOLD_KEY, JSON.stringify(f)); } catch (e) { /* без памяти — свернётся на этот раз */ }
  const sh = document.querySelector(".sheet[data-tasks]"); if (sh) Y = sh.scrollTop;
  document.querySelectorAll(".sheet-bg").forEach((x) => x.remove());
  tasksSheet(true);
}
// Gemini №14: задачи «Выполнить команду» — разработчику; на ПК окно задач — правой шторкой 400 px
const mine = (t) => dev() || t.kind !== "command";
const SIDE_CSS = `.sheet-bg.side { justify-content: flex-end; align-items: stretch; padding: 0; }
.sheet-bg.side .sheet { width: 400px; max-width: 100vw; height: 100%; max-height: none; border-radius: 0; }`;
// Карточки (владелец 21.11): рамка 1 px, радиус 12, полоса тона слева; заголовок 15/600, ниже «что дальше» и мета
// приглушённо; справа — «Готово» (круг с галочкой) и ⋯. Нажатие на карточку — чат задачи и её действия.
const CARD_CSS = `.sheet.tsk { padding-bottom: calc(10px + env(safe-area-inset-bottom)); }
.sheet.tsk > h3 { min-height: 44px; padding-right: 130px; box-sizing: border-box; }   /* «Подсказать» не наезжает на заголовок и поле */
.tsk-add { display: flex; gap: 8px; align-items: center; margin: 8px 16px 10px; padding: 4px 4px 4px 12px; border: 1px solid var(--field-border); border-radius: 12px; background: var(--bg-surface); }
.tsk-add:focus-within { border-color: var(--border-focus); box-shadow: 0 0 0 1px var(--border-focus); }
.tsk-add .i { color: var(--text-secondary); flex: none; }
.tsk-add input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; color: var(--text-primary); font: inherit; font-size: calc(16px * var(--fz, 1)); padding: 8px 0; }
.tsk-add input::placeholder { color: var(--field-ph); }
.tsk-add input[type=date] { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
.tsk-add { position: relative; }
.sheet .tsk-add .tsk-due { flex: none; min-width: 36px; gap: 4px; margin: 0; padding: 0 8px; background: transparent; color: var(--text-secondary); }
.sheet .tsk-add .tsk-due .i { color: var(--text-secondary); } .sheet .tsk-add .tsk-due:hover { background: var(--bg-subtle); }
.sheet .tsk-add .tsk-due span:empty { display: none; }
.sheet .tsk-add button[type=submit] { width: 44px; min-height: 44px; padding: 0; justify-content: center; border-radius: var(--radius-sm); background: var(--accent-primary); flex: none; }
.sheet .tsk-add button[type=submit] .i { color: var(--on-accent); }
.sheet .tsk-g { min-height: 40px; padding: 8px 16px; gap: 8px; font-size: calc(13px * var(--fz, 1)); font-weight: 600; color: var(--text-secondary); }
.sheet .tsk-g span { flex: 0 1 auto; } .sheet .tsk-g em { font-style: normal; font-weight: 500; color: var(--text-muted); }
.sheet .tsk-g .i { width: 16px; height: 16px; transition: transform .15s; } .sheet .tsk-g.off .i { transform: rotate(-90deg); }
.sheet .tsk-g.r span { color: var(--tq-red); }
.tsk-list { display: flex; flex-direction: column; gap: 8px; padding: 0 16px 6px; }
.tsk-c { position: relative; border: 1px solid var(--border-subtle); border-radius: 12px; background: var(--bg-surface); overflow: hidden; }
.tsk-c::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 4px; background: transparent; }
.tsk-c.t-r::before, .tsk-c.t-over::before { background: var(--tq-red); } .tsk-c.t-o::before { background: var(--tq-orange); }
.tsk-c.t-y::before { background: var(--tq-yellow); } .tsk-c.t-g::before { background: var(--tq-green); } .tsk-c.t-a::before { background: var(--accent-primary); }
.tsk-c.t-over { border-color: var(--tq-red); }
.tsk-c.just { box-shadow: 0 0 0 2px var(--border-focus); }
.sheet .tsk-c button { min-height: 0; padding: 0; font-size: inherit; }
.tsk-row { display: flex; align-items: flex-start; gap: 4px; }
.sheet .tsk-c .tsk-b { flex: 1; min-width: 0; display: block; padding: 12px 4px 12px 16px; }
.tsk-c:has(.tsk-m) .tsk-b { padding-bottom: 4px; }
.tsk-t { display: block; font-size: calc(15px * var(--fz, 1)); font-weight: 600; line-height: 1.35; color: var(--text-primary); overflow-wrap: anywhere; }
.tsk-c.t-g .tsk-t { color: var(--text-secondary); text-decoration: line-through; text-decoration-color: var(--text-muted); font-weight: 500; }
.tsk-n { display: block; margin-top: 3px; font-size: calc(14px * var(--fz, 1)); color: var(--text-secondary); line-height: 1.35; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tsk-m { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 10px; padding: 0 12px 10px 16px; font-size: calc(12.5px * var(--fz, 1)); color: var(--text-muted); }
.tsk-m .st { font-weight: 600; } .tsk-m .over { color: var(--tq-red); font-weight: 600; } .tsk-m .wait { color: var(--tq-orange); font-weight: 600; }
.sheet .tsk-c .tsk-chat { display: inline-flex; align-items: center; gap: 4px; width: auto; color: var(--accent-primary); font-size: inherit; min-height: 44px; max-width: 100%; }
.sheet .tsk-c .tsk-chat .i { width: 14px; height: 14px; color: inherit; }
.tsk-chat span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tsk-acts { display: flex; flex: none; align-items: center; padding: 2px 4px 0 0; }
.sheet .tsk-acts button { width: 44px; height: 44px; justify-content: center; border-radius: var(--radius-sm); }
.sheet .tsk-acts button:hover { background: var(--bg-subtle); }
.tsk-ok { display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; border: 1.8px solid var(--text-muted); }
.tsk-ok .i { width: 14px; height: 14px; opacity: .4; }   /* T533: галочка видна всегда, не только при наведении */
.sheet .tsk-acts button:hover .tsk-ok .i { opacity: .8; }
.tsk-c.t-g .tsk-ok { background: var(--tq-green); border-color: var(--tq-green); } .tsk-c.t-g .tsk-ok .i { opacity: 1; color: var(--bg-surface); }
.tsk-empty { margin: 8px 16px 12px; padding: 18px 16px; border: 1px dashed var(--border-subtle); border-radius: 12px; color: var(--text-secondary); text-align: center; font-size: calc(14px * var(--fz, 1)); }`;
// «Поручения» (владелец 27.11, GAS-60): файл команды track штаба — только чтение (/api/tracks, tracks.py). Что, кому,
// состояние, когда обновлено и как проверяется; открытое без движения дольше суток и «провал» / «нужно решение» —
// красным. Закрытые не прячутся — своей свёрнутой группой.
const TRK_T = { "передана": "новая", "принята": "в работе", "в_работе": "в работе", "готово": "готово",
  "ответ_получен": "ждёт вас", "нужно_решение": "ждёт вас", "провал": "не вышло", "закрыта": "готово" };
const TRK_CSS = `.trk-c .tsk-b { cursor: default; }
.trk-c .tsk-m .st { color: var(--text-primary); font-weight: 600; }
.trk-c .n { margin: 0 16px 4px; font-size: calc(12px * var(--fz, 1)); color: var(--text-muted); overflow-wrap: anywhere; }
.trk-c .n summary { cursor: pointer; min-height: 24px; color: var(--text-secondary); }
.trk-old { margin: 4px 0 8px; } .trk-old > summary { cursor: pointer; min-height: 32px; color: var(--text-secondary); }
.trk-acts { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 16px 12px; }
.sheet .tsk-c .trk-acts button { width: auto; min-height: 44px; padding: 6px 14px; font-size: calc(14px * var(--fz, 1)); }`;
let TRK = null;
const trkRed = (t) => t.stale || t.state === "провал" || t.state === "нужно_решение";
// Вид — как у карточки задачи (T678, вариант А): полоса тона слева, заголовок, мета-строка; сами поручения, группы,
// подписи состояний и действия — прежние (сведение статусов к четырём — вопрос T458).
const trkTone = (t) => (trkDone(t) ? "g" : trkRed(t) ? "r" : t.state === "ответ_получен" ? "o" : "y");
function trkCard(t) {
  const meta = [esc(t.to), `<span class="st">${esc(TRK_T[t.state] || t.state)}</span>`,
    `обновлено ${esc(t.updated.slice(8, 10) + "." + t.updated.slice(5, 7) + " " + t.updated.slice(11, 16))}`,
    t.stale ? '<span class="over">без движения больше суток</span>' : ""].filter(Boolean).join(" · ");
  return `<div class="tsk-c trk-c t-${trkTone(t)}" title="${esc(t.id)}"><div class="tsk-row"><div class="tsk-b"><span class="tsk-t">${esc(t.what)}</span></div></div>`
    + `<div class="tsk-m">${meta}</div>`
    + `<details class="n"><summary>Подробнее</summary>Проверка: ${esc(t.check)}${t.last ? " · " + esc(t.last) : ""}</details>${trkActs(t)}</div>`;
}
// Действия владельца на карточке (1007-ветка 20.12): запись — только командой track (сервер, tracks.act); «удалить» нет
function trkActs(t) {
  const b = (a, label, cls = "ghost") => `<button type="button" class="btn ${cls} sm" data-trk="${a}" data-id="${esc(t.id)}">${label}</button>`;
  const back = ["готово", "ответ_получен", "закрыта", "провал"].includes(t.state);
  return `<div class="trk-acts">${t.window ? b("open", "Открыть окно") : ""}${t.open ? b("done", "Подтвердить", back ? "" : "ghost") : ""}${back ? b("reopen", "Вернуть в работу") : ""}${t.open ? b("change", "Изменить") : ""}</div>`;
}
const TRK_FORM = { done: ["Подтвердить результат", "Итог (необязательно)", "Подтвердить", false], reopen: ["Вернуть в работу", "Что доработать — это уйдёт исполнителю", "Вернуть", true],
  change: ["Изменить поручение", "Что изменить — это уйдёт исполнителю", "Отправить", true] };
function trkForm(act, t, after) {
  const [title, ph, go, need] = TRK_FORM[act];
  const bg = sSheet(hv("sheet.tasks"), title, `<p class="note"><b>${esc(t.what)}</b></p>
    <div class="field"><textarea id="trkText" rows="4" maxlength="500" placeholder="${esc(ph)}" aria-label="${esc(ph)}"></textarea></div>
    ${act === "change" ? '<div class="field"><label for="trkDue">Новый срок (необязательно)</label><input id="trkDue" type="date"></div>' : ""}
    <button class="btn cc-main" id="trkGo" type="button">${go}</button><div id="trkOut"></div>
    <p class="note">${act === "done" ? "Поручение станет «закрыта» с вашим итогом." : "Запись попадёт в журнал поручения, а исполнителю уйдёт сообщение."} Ничего не удаляется.</p>`, () => {}, "Отмена");
  $("trkGo").onclick = (e) => {
    const text = $("trkText").value.trim();
    if (need && !text) { $("trkOut").innerHTML = '<div class="result bad">' + ic("warn") + "<span>Напишите текст — без него исполнитель не поймёт, что менять.</span></div>"; return; }
    busy(e.currentTarget, "Записываю…", async () => {
      try {
        const r = await api("/api/tracks/act", { id: t.id, act, text, due: $("trkDue")?.value || "" });
        bg.remove(); haptic("notificationOccurred", "success");
        toast(act === "done" ? "Поручение закрыто" : r.sent ? "Записано, исполнителю отправлено" : "Записано. Окно исполнителя не найдено — сообщение не доставлено", 4500);
        after();
      } catch (err) { $("trkOut").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(errText(err, "Не получилось изменить поручение"))}</span></div>`; haptic("notificationOccurred", "error"); }
    });
  };
  setTimeout(() => $("trkText")?.focus(), 60);
}
// «Поручения»: сделанное («готово», «закрыта») не стоит сверху — свёрнутая группа «Сделано · N» внизу окна; за последние сутки
// — сразу внутри, остальное — «Раньше» по раскрытию (владелец 20.12). Ничего не удаляется.
const trkDone = (t) => t.state === "готово" || t.state === "закрыта";
const trkAt = (t) => { const x = new Date(String(t.updated || "").replace(" ", "T")); return isNaN(x) ? 0 : x.getTime(); };
function trkHtml(f) {
  const list = (TRK?.tasks || []).filter((t) => t.open && !trkDone(t));
  if (!list.length) return "";
  const red = list.filter(trkRed).length, off = red ? !!f.trk : !f.trkopen;   // T463: без срочных — одна строка, свои задачи видны сразу
  return `<button type="button" class="tsk-g${off ? " off" : ""}${red ? " r" : ""}" data-fold="trk" aria-expanded="${!off}">${ic("chev")}<span>${tr("Поручения", "Assignments")} · ${list.length}</span></button>`
    + (off ? "" : `<div class="tsk-list">${list.map(trkCard).join("")}</div>`);
}
function trkDoneHtml(f) {
  const list = (TRK?.tasks || []).filter(trkDone).sort((a, b) => trkAt(b) - trkAt(a));
  if (!list.length) return "";
  const off = !f.trkdone, day = Date.now() - 86400e3, fresh = list.filter((t) => trkAt(t) >= day), old = list.filter((t) => trkAt(t) < day);
  return `<button type="button" class="tsk-g${off ? " off" : ""}" data-fold="trkdone" aria-expanded="${!off}">${ic("chev")}<span>${tr("Поручения: сделано", "Assignments: done")} · ${list.length}</span></button>`
    + (off ? "" : `<div class="tsk-list">${fresh.map(trkCard).join("")}${old.length ? `<details class="trk-old"><summary>Раньше · ${old.length}</summary><div class="tsk-list" style="padding:0">${old.map(trkCard).join("")}</div></details>` : ""}</div>`);
}
function trkPaint(bg) {
  const f = folds(), a = bg.querySelector("#trkBox"), d = bg.querySelector("#trkDone");
  const fd = bg.querySelector("#tskFind");     // поиск ищет и по «Поручениям» (T453): их число — в порог показа (T560)
  if (fd && TASKS.filter(mine).length + (TRK?.tasks || []).length >= FIND_FROM) fd.hidden = false;
  if (a) a.innerHTML = trkHtml(f);
  const j = bg.querySelector("#trkJump"), red = (TRK?.tasks || []).filter((t) => t.open && !trkDone(t) && trkRed(t)).length;   // T463
  bg.querySelector(".tsk-empty")?.toggleAttribute("hidden", red > 0);   // «Всё решено» не спорит с красными поручениями (T470)
  if (j) { j.hidden = !red; j.textContent = red ? tr(`Поручения требуют внимания: ${red} — ниже`, `Assignments need attention: ${red} — below`) : ""; }
  if (d) d.innerHTML = trkDoneHtml(f);
}
const FIND_CSS = `.tsk-find { width: calc(100% - 32px); min-height: 44px; margin: 0 16px 8px; padding: 0 12px; border: 1px solid var(--border-subtle); border-radius: 12px; background: var(--bg-subtle); color: var(--text); font: inherit; box-sizing: border-box; }
.tsk-find[hidden] { display: none; }
.tsk-fw { position: relative; } .tsk-fw .tsk-find { padding-right: 40px; -webkit-appearance: none; appearance: none; }
.tsk-fx { position: absolute; right: 20px; top: 0; height: 44px; width: 36px; border: 0; background: none; color: var(--text-secondary); cursor: pointer; display: flex; align-items: center; justify-content: center; } .tsk-fx[hidden] { display: none; }
.tsk-jump { display: block; width: calc(100% - 32px); min-height: 44px; margin: 0 16px 8px; padding: 0 12px; border: 1px solid var(--status-error, #c0392b); border-radius: 12px; background: var(--bg-subtle); color: var(--status-error, #c0392b); font: inherit; font-weight: 600; text-align: left; cursor: pointer; }
.tsk-jump[hidden], .tsk.tsk-finding .tsk-jump { display: none; }
.sheet.tsk .tsk-add { margin-top: 20px; }   /* T532: пилюля «Подсказать» не касается поля «Добавить задачу» */
.tsk-sub { margin: 10px 0 4px; font-weight: 600; color: var(--text-secondary); }
.tsk.tsk-finding #trkBox, .tsk.tsk-finding .tsk-g, .tsk.tsk-finding .tsk-list:not(#tskFound), .tsk.tsk-finding #trkDone, .tsk.tsk-finding .tsk-empty:not(#tskFound .tsk-empty) { display: none; }`;
function styles() {
  if (!document.getElementById("tasksSideCss")) document.head.insertAdjacentHTML("beforeend", `<style id="tasksSideCss">${SIDE_CSS}\n${CARD_CSS}\n${TRK_CSS}\n${FIND_CSS}</style>`);
}
function card(t) {
  const g = taskGroup(t), ch = chatName(t), due = dueText(t);
  // Карточка в списке — только нужное (T579): срок, «ждёт вас», когда сделано, чат; вид и «кто» — внутри карточки, «в работе» — в её группе
  const meta = [(t.status === "todo" || t.status === "doing") && `<span class="st">${esc(ST_T[t.status])}</span>`,   // T676: статус не только цветом
    due && `<span class="${t.overdue ? "over" : ""}">${esc(due)}</span>`,
    t.status === "waiting" && `<span class="wait">${tr("ждёт вас", "waiting for you")}</span>`,
    t.status === "done" && t.done_at && `<span>${tr("сделано ", "done ")}${esc(when(t.done_at))}</span>`,
    ch && (t.chat_now ? `<button type="button" class="tsk-chat" data-chat="${esc(t.id)}" aria-label="${tr("Открыть чат", "Open chat")} «${esc(ch)}»">${ic("chat")}<span>${tr("из чата", "from chat")} «${esc(ch)}»</span></button>`
      : `<span>${tr("из чата", "from chat")} «${esc(ch)}»</span>`)].filter(Boolean);
  return `<div class="tsk-c t-${tone(t)}" data-id="${esc(t.id)}" data-g="${g}"><div class="tsk-row">
    <button type="button" class="tsk-b" data-go="${esc(t.id)}"><span class="tsk-t">${esc(t.title)}</span>${t.next && t.status !== "done" && !(t.remind_at && t.next.startsWith("напомнить ")) ? `<span class="tsk-n">${esc(t.next)}</span>` : ""}</button>
    <span class="tsk-acts"><button type="button" data-done="${esc(t.id)}" aria-label="${t.status === "done" ? tr("Вернуть в работу", "Reopen") : tr("Готово", "Done")}" title="${t.status === "done" ? tr("Вернуть в работу", "Reopen") : tr("Готово", "Done")}"><i class="tsk-ok">${ic("check")}</i></button><button type="button" data-more="${esc(t.id)}" aria-label="${tr("Действия с задачей", "Task actions")}">${ic("more")}</button></span></div>${meta.length ? `<div class="tsk-m">${meta.join("")}</div>` : ""}</div>`;
}
function tasksSheet(keep) {
  const all = TASKS.filter(mine), open = all.filter((t) => t.status !== "done");
  const f = folds(), by = Object.fromEntries(GROUPS.map(([k]) => [k, []]));
  for (const t of all) (by[taskGroup(t)] || by.later).push(t);
  let body = "";
  for (const [k, title] of GROUPS) {
    const list = k === "done" ? by[k].slice(0, 30) : by[k];
    if (!by[k].length) continue;
    const off = folded(k, f);
    body += `<button type="button" class="tsk-g${off ? " off" : ""}${k === "urgent" ? " r" : ""}" data-fold="${k}" aria-expanded="${!off}"${k === "urgent" ? ` aria-label="${tr("Срочно ", "Urgent ")}${by[k].length}${by[k].some((t) => t.status === "waiting") ? tr(", из них ждут вас ", ", waiting for you: ") + by[k].filter((t) => t.status === "waiting").length : ""}"` : ""}>${ic("chev")}<span>${title}</span><em>${by[k].length}</em></button>`;
    if (!off) body += `<div class="tsk-list">${list.map(card).join("")}</div>`;
  }
  styles();
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.tasks");
  bg.innerHTML = `<div class="sheet tsk" role="dialog" aria-label="${tr("Задачи", "Tasks")}" data-tasks="1"><h3>${tr("Задачи", "Tasks")}</h3>
    <form class="tsk-add" autocomplete="off"><input id="tskNew" maxlength="200" placeholder="${tr("Добавить задачу", "Add a task")}" aria-label="${tr("Новая задача — Enter, чтобы добавить", "New task — press Enter to add")}" enterkeyhint="done"><button type="button" class="btn quiet sm tsk-due" data-due aria-label="${tr("Срок — по желанию", "Due date — optional")}" title="${tr("Срок — по желанию", "Due date — optional")}">${ic("cal")}<span></span></button><input id="tskDue" type="date" tabindex="-1" aria-hidden="true"><button type="submit" aria-label="${tr("Добавить", "Add")}">${ic("plus")}</button></form>
    <div class="tsk-fw"><input id="tskFind" type="search" class="tsk-find"${TASKS.filter(mine).length < FIND_FROM ? " hidden" : ""} maxlength="80" placeholder="${tr("Найти задачу", "Find a task")}" aria-label="${tr("Найти задачу по названию, шагу или чату; поручение — ещё и по исполнителю", "Find a task by title, next step or chat; assignments also by assignee")}" autocomplete="off" enterkeyhint="search"><button type="button" class="tsk-fx" id="tskFx" hidden aria-label="${tr("Очистить поиск", "Clear search")}">${ic("x", "s16")}</button></div>
    <div id="tskFound" class="tsk-list" aria-live="polite"></div>
    ${open.length ? "" : `<p class="tsk-empty">${tr("Всё решено. Скажите агенту в чате «добавь задачу …» — она появится здесь.", "All done. Tell the agent in a chat “add a task …” — it will appear here.")}</p>`}
    <button type="button" id="trkJump" class="tsk-jump" hidden></button>
    ${body}<div id="trkBox">${trkHtml(f)}</div><div id="trkDone">${trkDoneHtml(f)}</div><button class="cancel" data-close>${tr("Закрыть", "Close")}</button></div>`;
  document.body.append(bg);
  const trkLoad = () => api("/api/tracks").then((d) => { TRK = d; trkPaint(bg); }).catch((e) => {
    const box = bg.querySelector("#trkBox"); if (!box) return;
    box.querySelector(".trk-fail")?.remove();
    box.insertAdjacentHTML("afterbegin", `<div class="trk-fail"><div class="result bad">${ic("warn")}<span>Поручения не загрузились. ${esc(errText(e, "Сбой сервера"))}</span></div>
      <button type="button" class="btn ghost sm" data-trk-retry="1" style="width:auto;margin-top:8px">${tr("Повторить", "Retry")}</button></div>`);
    box.querySelector("[data-trk-retry]").onclick = (ev) => busy(ev.currentTarget, "…", trkLoad);   // T717
  });
  if (meta?.role === "owner") trkLoad();
  const sh = bg.firstElementChild, byId = (id) => TASKS.find((x) => x.id === id);
  bg.addEventListener("click", (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) return bg.remove();
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.trk) {
      const t = TRK?.tasks?.find((x) => x.id === b.dataset.id); if (!t) return;
      if (b.dataset.trk === "open") return part("winlink").then((m) => { bg.remove(); m.open(t.window); });
      return trkForm(b.dataset.trk, t, () => api("/api/tracks").then((d) => { TRK = d; trkPaint(bg); }));
    }
    if (b.id === "trkJump") return bg.querySelector("#trkBox")?.scrollIntoView({ block: "start", behavior: "smooth" });
    if (b.dataset.fold) return fold(b.dataset.fold);
    if (b.dataset.due != null) { const d = bg.querySelector("#tskDue"); try { d.showPicker(); } catch (er) { d.focus(); } return; }
    if (b.dataset.chat) { const t = byId(b.dataset.chat); Y = sh.scrollTop; bg.remove(); return t && openSession(t.chat_now); }
    if (b.dataset.done) { const t = byId(b.dataset.done); Y = sh.scrollTop;
      return t && taskSet(t, { status: t.status === "done" ? "todo" : "done" }, t.status === "done" ? "Задача снова в работе" : "Готово"); }
    if (b.dataset.more) { const t = byId(b.dataset.more); Y = sh.scrollTop; bg.remove(); sheetFrom = null; return t && taskSheet(t); }
    if (b.dataset.go) { const t = byId(b.dataset.go); return t && taskGo(t); }
  });
  const fi = bg.querySelector("#tskFind"), fx = bg.querySelector("#tskFx");
  fx.onclick = () => { fi.value = ""; fi.dispatchEvent(new Event("input")); fi.focus(); };      // T718: очистка одним нажатием
  fi.addEventListener("keydown", (e) => { if (e.key === "Escape" && fi.value) { e.stopPropagation(); fx.click(); } });
  if (!fi.hidden && matchMedia("(pointer: fine)").matches) fi.focus({ preventScroll: true });   // с мышью — сразу в поиск; на телефоне клавиатура сама не выезжает
  bg.querySelector("#tskFind").addEventListener("input", (e) => {            // T379: поиск по всем задачам, в том числе в свёрнутых группах
    fx.hidden = !e.target.value;
    const q = e.target.value.trim().toLowerCase(), out = bg.querySelector("#tskFound");
    sh.classList.toggle("tsk-finding", !!q);
    const mineTasks = !q ? [] : TASKS.filter(mine).filter((t) => `${t.title} ${t.next || ""} ${chatName(t) || ""} ${t.who || ""}`.toLowerCase().includes(q));
    const trks = !q ? [] : (TRK?.tasks || []).filter((t) => `${t.what} ${t.to} ${t.id} ${t.check || ""} ${t.state}`.toLowerCase().includes(q));   // T453
    out.innerHTML = !q ? "" : (mineTasks.map(card).join("") + (trks.length ? `<p class="tsk-sub">${tr("Поручения", "Assignments")} · ${trks.length}</p>${trks.map(trkCard).join("")}` : "")
      || `<p class="tsk-empty">${tr("Ничего не найдено по", "Nothing found for")} «${esc(e.target.value.trim())}».</p>`);
  });
  bg.querySelector("#tskDue").addEventListener("change", (e) => { bg.querySelector(".tsk-due span").textContent = e.target.value ? tr("до ", "by ") + dayName(e.target.value) : ""; });
  bg.querySelector(".tsk-add").addEventListener("submit", (e) => { e.preventDefault(); taskQuick(bg); });
  if (split()) {                                       // T682: шторка — под шапкой, кнопки шапки остаются доступны
    bg.classList.add("side");
    const top = document.getElementById("top")?.getBoundingClientRect().bottom || 0;
    if (top > 0 && top < innerHeight * 0.4) bg.style.top = Math.round(top) + "px";
  }
  if (keep) sh.scrollTop = Y;
  sh.addEventListener("scroll", () => { Y = sh.scrollTop; }, { passive: true });
  if (JUST) {                                          // только что изменённая задача — подсветка на месте
    const c = [...sh.querySelectorAll(".tsk-c")].find((x) => x.querySelector(".tsk-t")?.textContent === JUST);
    JUST = "";
    if (c) { c.classList.add("just"); setTimeout(() => c.classList.remove("just"), 2400);
      if (c.offsetTop < sh.scrollTop || c.offsetTop > sh.scrollTop + sh.clientHeight - 40) c.scrollIntoView({ block: "center" }); }
  }
  if (!keep) {                                         // T679: на телефоне фокус — на заголовок шторки (клавиатура не выпрыгивает, диктор объявит, Tab не уходит за шторку)
    const fd = sh.querySelector("#tskFind"), pc = matchMedia("(hover: hover) and (pointer: fine)").matches;
    if (pc && fd && !fd.hidden) fd.focus({ preventScroll: true });   // T799: на компьютере — сразу в поиск: набирать можно без клика
    else { const h = sh.querySelector("h3"); h.tabIndex = -1; h.focus({ preventScroll: true }); }
  }
}
// «Добавить задачу» сверху: одна строка + Enter, срок — по желанию. Открыт чат — задача привязана к нему.
async function taskQuick(bg) {
  const inp = bg.querySelector("#tskNew"), due = bg.querySelector("#tskDue").value, title = inp.value.trim();
  if (!title) return inp.focus();
  const inChat = current && view === "session";
  try {
    await api("/api/tasks/add", { title, kind: "other", next: inChat ? "продолжить в чате" : "решить, с чего начать", ...(due ? { due } : {}),
      ...(inChat ? { chat: current, sid: cur()?.sid || "", chat_title: (cur()?.title || cur()?.name || "").slice(0, 80) } : {}) });
    haptic("notificationOccurred", "success");
    JUST = title; await tasksLoad(); tasksCount(); back();
    document.getElementById("tskNew")?.focus();
  } catch (e) { toast("Не добавлено. " + errText(e, "Задача не сохранилась"), 4500); }
}
const back = () => { document.querySelectorAll(".sheet-bg").forEach((x) => x.remove()); tasksSheet(true); };

const when = (ts) => new Date(ts * 1000).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

async function taskGo(t) {                            // «провалиться»: чат задачи и карточка поверх него
  const sh = document.querySelector(".sheet[data-tasks]"); if (sh) Y = sh.scrollTop;
  document.querySelectorAll(".sheet-bg").forEach((x) => x.remove());
  if (t.chat_now && t.chat_now !== current) await openSession(t.chat_now);
  sheetFrom = null;                                    // своя кнопка «К списку задач» — на то же место, без второй «Назад»
  taskSheet(t);
}

// Кто делает, что уже сделано и чем подтверждено (taskruns.py) — только то, что заполнено. Главное — над кнопками,
// файлы и прежние попытки — под ними.
const infoRow = (icon, label, sub) => ({ info: true, icon, label, sub });
function runRows(t) {
  const run = (t.tries || []).at(-1);
  return [run && !run.end && infoRow("term", "Делает: " + run.who, "взял " + when(run.at) + " · последняя отметка " + when(run.seen)),
    t.point && infoRow("edit", "Уже сделано: " + t.point.text, t.point.who + " · " + when(t.point.at)),
    t.proof ? infoRow("check", "Подтверждено: " + t.proof) : t.accept && infoRow("check", "Готово, когда: " + t.accept)].filter(Boolean);
}
const runMore = (t) => [t.files?.length && infoRow("file", "Файлы и ссылки", t.files.join(" · ")),
  t.tries?.length > 1 && infoRow("refresh", "Попытки: " + t.tries.length, t.tries.map((r) => r.who + (r.note ? " — " + r.note : "")).join("; "))].filter(Boolean);

function taskSheet(t, ret) {                            // ret — куда вернуть вместо списка задач (например, во «Входящие», T519)
  if (t.kind === "decision") {                          // карточка решения и словарь терминов (решение 0012) — своя часть
    return part("decision").then((m) => m.open(t, { set: taskSet, back: ret || back, chatName, day: dayName,
      openChat: (x) => x.chat_now !== current && openSession(x.chat_now),
      ask: (title, hint, save) => textSheet(title, "", hint, save) })).catch((e) => toast(errText(e, "Не открылось"), 4000));
  }
  const a = [];
  if (t.kind === "command") a.push({ label: tr("Выполнить", "Run"), icon: "play", sub: t.cmd, run: () => taskRun(t) },
    { label: tr("Скопировать команду", "Copy the command"), icon: "copy", run: () => copyText(t.cmd, tr("Команда скопирована", "Command copied")) });
  if (t.kind === "call") a.push({ label: tr("Позвонить: ", "Call: ") + t.phone, icon: "phone", run: () => { location.href = "tel:" + String(t.phone).replace(/[^+\d]/g, ""); } });
  if (t.kind === "write") {
    if (t.draft) a.push({ label: tr("Скопировать черновик", "Copy the draft"), icon: "copy", sub: t.draft.slice(0, 160), run: () => copyText(t.draft, tr("Черновик скопирован", "Draft copied")) });
    if (/^@\w{3,}$/.test(t.to || "")) a.push({ label: tr("Открыть ", "Open ") + t.to + tr(" в Telegram", " in Telegram"), icon: "ext", sub: tr("отправляете вы сами", "you send it yourself"), run: () => openUrl("https://t.me/" + t.to.slice(1)) });
    else if (t.to) a.push({ info: true, icon: "mail", label: tr("Кому: ", "To: ") + t.to });
  }
  if (t.kind === "meeting") a.push({ label: tr("Скопировать черновик встречи", "Copy the meeting draft"), icon: "cal", sub: [t.with, t.when].filter(Boolean).join(" · "),
    run: () => copyText(`Встреча: ${t.title}\nС кем: ${t.with || "—"}\nКогда: ${t.when || "—"}`, "Черновик встречи скопирован — приглашения не отправлены") });
  if (t.kind === "decision") {
    a.push({ info: true, icon: "help", label: t.question });
    for (const o of t.options || []) a.push({ label: o, icon: "check", sub: t.chat_now ? "ответ уйдёт в чат «" + chatName(t) + "» дословно" : "чата задачи нет — только отметить", run: () => taskDecide(t, o) });
  }
  if (t.link) a.push({ label: tr("Открыть источник", "Open the source"), icon: "ext", sub: t.link, run: () => openUrl(t.link) });
  if (t.shot) a.push({ label: tr("Снимок экрана", "Screenshot"), icon: "image", sub: t.shot, run: () => copyText(t.shot, tr("Путь к снимку скопирован", "Screenshot path copied")) });
  if (t.chat_now) a.push({ label: tr("Открыть чат «", "Open chat “") + chatName(t) + tr("»", "”"), icon: "chat", sub: tr("откуда пришла задача", "where the task came from"), run: () => t.chat_now !== current && openSession(t.chat_now) });
  if (!t.chat_now) a.push({ label: tr("Продолжить в чате", "Continue in a chat"), icon: "chat", sub: tr("новый чат — задача уже в поле ввода", "new chat — the task is already in the input"), run: () => {   // чата нет — новый
    document.querySelectorAll(".sheet-bg").forEach((x) => x.remove());
    // текст читает агент: срок — с годом (t.due), «15 янв.» без года можно понять и как прошедший, и как будущий
    chatWith(["Задача: " + t.title, t.next && "Дальше: " + t.next, t.due && "Срок: " + t.due, t.link && "Источник: " + t.link, t.shot && "Снимок экрана: " + t.shot,
      t.accept && "Готово, когда: " + t.accept, t.point && "Уже сделано: " + t.point.text, ...(t.files || []).map((f) => "Файл: " + f),
      (t.accept || t.tries) && `Возьми её: gas-pult task take ${t.id}`].filter(Boolean).join("\n") + "\n");
  } });
  a.push(t.status === "done" ? { label: tr("Вернуть в работу", "Reopen"), icon: "refresh", run: () => taskSet(t, { status: "todo" }, tr("Задача снова в работе", "Task reopened")) }
    : { label: tr("Отметить выполненным", "Mark done"), icon: "check", run: () => taskSet(t, { status: "done" }, tr("Выполнено", "Done")) });
  if (t.status !== "done") a.push(t.urgent === true ? { label: tr("Снять «Срочно»", "Remove “Urgent”"), icon: "bolt", run: () => taskSet(t, { urgent: false }, tr("Больше не срочно", "No longer urgent")) }
      : { label: tr("Отметить «Срочно»", "Mark “Urgent”"), icon: "bolt", run: () => taskSet(t, { urgent: true }, tr("Теперь срочно — в группе «Срочно»", "Now urgent — in the “Urgent” group")) },
    { label: tr("Что сделать дальше…", "What to do next…"), icon: "edit", sub: t.next, run: () => taskNext(t) },
    ...(t.status !== "waiting" ? [{ label: tr("Ждёт меня", "Waiting for me"), icon: "wait", run: () => taskSet(t, { status: "waiting" }, tr("Поставил первой в списке", "Put first in the list")) }] : []));
  a.push({ label: tr("Удалить задачу", "Delete the task"), icon: "trash", danger: true, run: () => confirmDanger(tr("Удалить задачу «", "Delete the task “") + t.title + tr("»?", "”?"), () => taskSet(t, null, tr("Задача удалена", "Task deleted"))) });
  helpSheet("sheet.tasks");
  // Карточка проще (T559): главное — сверху; «Срочно», «Ждёт меня», источник, снимок, копирование и «Удалить» — в «Ещё…»
  const SECOND = /^(Отметить «Срочно»|Снять «Срочно»|Ждёт меня|Открыть источник|Снимок экрана|Скопировать команду|Скопировать черновик)/;
  const body = a.slice(0, -1), del = a.at(-1), second = body.filter((x) => SECOND.test(x.label || "")), first = body.filter((x) => !second.includes(x));
  const facts = [t.urgent === true ? tr("срочно", "urgent") : "", KIND_T[t.kind], t.who ? tr("ответственный: ", "owner: ") + t.who : "", t.by ? tr("поставил: ", "set by: ") + t.by : "", t.result ? tr("последний запуск: код ", "last run: code ") + t.result.code : ""].filter(Boolean).join(" · ");
  const more = () => { helpSheet("sheet.tasks"); sheet("Ещё: " + t.title, [{ label: "К карточке", icon: "back", run: () => taskSheet(t, ret) },
    ...(facts ? [{ info: true, icon: KIND_IC[t.kind] || "tasks", label: facts }] : []), ...second, ...runMore(t), del]); };
  sheet(t.title, [{ label: tr("К списку задач", "Back to tasks"), icon: "back", sub: tr("на то же место", "to the same place"), run: ret || back }, { info: true, icon: KIND_IC[t.kind] || "tasks", label: tr("Дальше: ", "Next: ") + (t.next || "—"),
    sub: [ST_T[t.status], t.due ? tr("срок ", "due ") + dayName(t.due) : ""].filter(Boolean).join(" · ") }, ...runRows(t), ...first,
    { label: "Ещё…", icon: "more", sub: "срочно, ждёт меня, источник, удалить", run: more }]);
}

async function taskSet(t, upd, ok, quiet) {
  try {
    if (upd) await api("/api/tasks/update", { id: t.id, ...upd }); else await api("/api/tasks/remove", { id: t.id });
    haptic("notificationOccurred", "success");
    await tasksLoad(); tasksCount(); refreshShared();
    if (quiet) return;
    // обратно в список, на то же место; «Отменить» — 5 с (кроме удаления: его подтверждаем заранее)
    const was = Object.fromEntries(Object.keys(upd || {}).map((k) => [k, t[k] ?? (k === "q" ? 0 : "")]));
    if (upd) JUST = t.title;
    back();
    undoToast(ok, upd && ok !== "Отменено" ? () => taskSet(t, was, "Отменено") : null);
  } catch (e) { toast("Не вышло. " + errText(e, "Задача не изменилась"), 4500); }
}

function undoToast(text, undo) {
  document.querySelectorAll(".toast:not(.notice-remind)").forEach((x) => x.remove());
  const el = document.createElement("div"); el.className = "toast"; el.textContent = text;
  if (undo) {
    const b = document.createElement("button"); b.type = "button"; b.className = "toast-undo"; b.textContent = tr("Отменить", "Undo");
    b.onclick = () => { el.remove(); undo(); }; el.append(" ", b);
  }
  notice(el); setTimeout(() => el.remove(), undo ? 5000 : 2600);
}

async function taskRun(t, confirmed) {
  try {
    const d = await api("/api/tasks/run", { id: t.id, ...(confirmed ? { confirmed: true } : {}) });
    if (d.confirm) return confirmDanger("Команда опасная:\n" + t.cmd + "\n\nВыполнить?", () => taskRun(t, true));
    sheet(d.code === 0 ? "Команда выполнена" : "Команда завершилась с кодом " + d.code, [
      { info: true, icon: d.code === 0 ? "check" : "warn", label: t.cmd, sub: (d.out || "").slice(-600) || "вывода нет" },
      ...(d.code === 0 && t.status !== "done" ? [{ label: "Отметить задачу выполненной", icon: "check", run: () => taskSet(t, { status: "done" }, "Выполнено") }] : []),
      { label: "Скопировать вывод", icon: "copy", run: () => copyText(d.full || d.out || "", "Вывод скопирован") }]);
  } catch (e) { toast("Не выполнено. " + errText(e, "Команда не запустилась"), 5000); }
}

async function taskDecide(t, option) {
  try {
    if (t.chat_now) await api("/api/send", { w: t.chat_now, text: option });
    await taskSet(t, { status: "done" }, t.chat_now ? "Ответ ушёл в чат, задача выполнена" : "Отмечено выполненным");
  } catch (e) { toast("Не отправлено. " + errText(e, "Сообщение не ушло"), 5000); }
}

function textSheet(title, value, hint, save) {          // одно поле: «что дальше», заголовок новой задачи
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.tasks");
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>${esc(title)}</h3>
    <div class="field" style="margin:16px 16px 0"><input id="taskText" maxlength="300" autocomplete="off" value="${esc(value || "")}"></div>
    <p class="note" style="margin:6px 16px 0">${esc(hint)}</p>
    <div class="row2"><button class="btn ghost" data-close>${tr("Отмена", "Cancel")}</button><button class="btn" id="taskOk">${tr("Сохранить", "Save")}</button></div></div>`;
  document.body.append(bg);
  const inp = bg.querySelector("#taskText"); inp.focus();
  const ok = () => { const v = inp.value.trim(); if (!v) return inp.focus(); bg.remove(); save(v); };
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) bg.remove(); if (e.target.closest("#taskOk")) ok(); });
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") ok(); });
}

function taskNext(t) {
  textSheet(tr("Что сделать дальше", "What to do next"), t.next, tr("Одна строка: следующий шаг по задаче", "One line: the next step"), (v) => taskSet(t, { next: v }, tr("Записал", "Saved")));
}

// Опрос панели увидел, что задачи изменились, а шторка открыта (пилот, Н5): перерисовать её на том же месте, чтобы
// число в шторке совпадало с шапкой. Человек пишет новую задачу — не мешаем, обновится при следующем изменении.
let REFRESHING = false;
async function tasksRefresh() {
  const bg = document.querySelector(".sheet[data-tasks]")?.parentElement;
  if (!bg || REFRESHING || (bg.contains(document.activeElement) && document.activeElement.matches("input")) || bg.querySelector("#tskNew")?.value) return;
  REFRESHING = true;
  const was = JSON.stringify(TASKS);
  try { await tasksLoad(); } catch (e) { return; } finally { REFRESHING = false; }
  if (!bg.isConnected || JSON.stringify(TASKS) === was) return;        // шторка уже свежая (своё действие) — не трогаем
  Y = bg.firstElementChild.scrollTop; bg.remove(); tasksSheet(true);
}

function taskNew() {                                   // «Добавить задачу» — поле сверху списка
  tasksOpen().then(() => document.getElementById("tskNew")?.focus());
}

const tasksFind = () => TASKS.filter(mine).filter((t) => t.status !== "done");   // для общего поиска ⌘K (T718)
Object.assign(window, { tasksFind, tasksOpen, taskSheet, tasksLoad, taskNew, textSheet, tasksRefresh });   // textSheet — экрану «Штаб»
