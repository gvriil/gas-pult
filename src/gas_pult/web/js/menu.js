// Новое меню пульта (T133; владелец 16.12: «да, утверждаю меню, начинайте делать в пульте»): «Сегодня · Поручения ·
// микрофон · Картина · Помощник» внизу (на компьютере — слева), профиль справа вверху. Это НАДСТРОЙКА над нынешними
// экранами и данными: ничего не удалено и не перенесено; «Поручения» — тот же список задач и поручений штаба (tasks.js),
// «Картина» — проекты, «Помощник» — чаты, «Сегодня» — брифинг. Слова и счётчики, зависящие от D10–D13, не менялись:
// число на «Поручениях» — то же, что на значке «Задачи» в шапке (taskNums().urgent).
//
// Владельцу включено по умолчанию; «Прежнее меню» (профиль → переключатель) возвращает всё как было — без перезагрузки:
// новый вид целиком держится на классе body.m2, а старые кнопки только скрыты. Участникам, гостям по фокус-ссылке и
// пространствам меню не меняется (их роль — не owner); в демо ?demo&menu=2 — предпросмотр для любой роли.
//
// Каждый нынешний раздел — не больше двух нажатий: таблица SECTIONS (раздел → где теперь; docs/NEW_MENU.md, тест
// tests/test_menu.py сверяет таблицу с кодом ядра). Часть по требованию (#191); position: fixed у нижней панели —
// в ядре (реестр FIXED_OK).

const KEY = "menu";                                   // localStorage: «old» — владелец вернул прежнее меню
const st = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const owner = () => meta?.role === "owner" && !FOCUS && !SLINK;
const goHomeTab = (mode) => { if (projOn()) setMode(mode); show("home"); setHome("sessions"); };   // «go:sessions» ядра

// Правило боя: владельцу пульта, если он не вернул прежнее меню. В демо (?demo) меню прежнее, пока не попросили ``menu=2`` —
// так остальные проверки панели не меняются; ``menu=2`` включает его для любой роли — предпросмотр для снимков.
export const allowed = () => owner() && st(KEY) !== "old";
export const enabled = () => !!meta && view !== "login" && (DEMO ? params.get("menu") === "2" && st(KEY) !== "old" : allowed());

// ---- таблица «раздел → где теперь» (разделы — из кода ядра: левая панель, значки шапки, полоса пространств, go:-карта) ----
// path: нажатия — "tab:<id>" (пункт меню) или "profile" → "item:<id>" (профиль, потом пункт). where — условие показа.
const dev_ = () => typeof dev === "function" && dev();
const cap = (c) => !document.body.classList.contains("nocap-" + c);
export const SECTIONS = [
  { id: "today", title: "Сегодня", was: "левая панель «Сегодня»", path: ["tab:today"], run: () => briefGo() },
  { id: "orders", title: "Поручения", was: "значок «Задачи» в шапке, левая панель «Задачи»", path: ["tab:orders"],
    run: () => part("tasks").then(() => tasksOpen(), (e) => toast("Задачи не загрузились: " + e.message, 4500)) },
  { id: "pic", title: "Картина", was: "левая панель «Проекты», вкладка «Проекты» главной", path: ["tab:pic"],
    run: () => goHomeTab("projects") },
  { id: "assistant", title: "Помощник", was: "левая панель «Чаты», главная", path: ["tab:assistant"], run: () => goHomeTab("sessions") },
  { id: "new-chat", title: "Новый чат", was: "левая панель «Новый чат», ✎ в шапке", path: ["tab:assistant", "new"], run: () => newChat() },
  { id: "overview", title: "Обзор", was: "левая панель «Обзор»", path: ["profile", "item:overview"], icon: "pulse", where: () => meta?.role === "owner",
    run: () => part("overview").then((m) => m.open()) },
  { id: "board", title: "Штаб", was: "левая панель «Штаб»", path: ["profile", "item:board"], icon: "grid", where: () => owner(),
    run: () => part("board").then((m) => m.open(), (e) => toast(e.message)) },
  { id: "meetings", title: "Протоколы встреч", was: "левая панель «Протоколы встреч»", path: ["profile", "item:meetings"], icon: "book",
    where: () => owner(), run: () => part("meeting").then((m) => m.open()) },
  { id: "system", title: "Система", was: "левая панель «Система»", path: ["profile", "item:system"], icon: "server", where: () => owner(),
    run: () => part("system").then((m) => m.open(), (e) => toast(e.message)) },
  { id: "spend", title: "Расход", was: "левая панель, строка «Сегодня $…»", path: ["profile", "item:spend"], icon: "coin",
    where: () => spendOn(), run: () => spendOpen() },
  { id: "integrations", title: "Подключения", was: "Настройки → Подключения, главная «Подключения»", path: ["profile", "item:integrations"],
    icon: "puzzle", where: () => cap("dev_models_mcp"), run: () => { show("home"); setHome("integrations"); } },
  { id: "people", title: "Люди", was: "Настройки → Люди", path: ["profile", "item:people"], icon: "team", where: () => owner(),
    run: () => peopleSheet() },
  { id: "terminal", title: "Терминал", was: "полоса «Где вы сейчас» → «Терминал»", path: ["profile", "item:terminal"], icon: "term",
    where: () => owner() && (meta.desktop || meta.tty), run: () => part("links").then(() => shellOpen()) },
  { id: "browser", title: "Браузер агентов", was: "полоса «Где вы сейчас» → «Браузер»", path: ["profile", "item:browser"], icon: "monitor",
    where: () => owner() && !!meta.desktop, run: () => part("desktop").then(() => deskOpen(), (e) => toast("Рабочий стол не загрузился: " + e.message, 4500)) },
  { id: "commands", title: "Команды", was: "главная «Команды», палитра", path: ["profile", "item:commands"], icon: "bolt",
    where: () => dev_() && cap("dev_terminal"), run: () => { show("home"); setHome("commands"); } },
  { id: "settings", title: "Настройки", was: "значок настроек в шапке, левая панель «Настройки»", path: ["profile", "item:settings"], icon: "settings",
    run: () => $("settingsBtn").click() },
];
const TAB = (id) => SECTIONS.find((s) => s.id === id);

// ---- стили: всё, кроме position: fixed (он — в ядре) ----
const CSS = `
.menu2 .m2in { max-width: 640px; margin: 0 auto; display: grid; grid-template-columns: 1fr 1fr 72px 1fr 1fr; align-items: center; }
.menu2 button, .m2side button { font: inherit; color: var(--text-muted); background: none; border: 0; cursor: pointer; position: relative; }
.menu2 .m2t { min-height: 52px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px; font-size: 12px; }
.menu2 .m2t .i, .m2side .i { width: 24px; height: 24px; }
.menu2 [aria-current=page], .m2side [aria-current=page] { color: var(--text-primary); font-weight: 600; }
.m2mic { width: 56px; height: 56px; margin: 0 auto; border-radius: var(--radius-sm); background: var(--accent-primary) !important; color: var(--on-accent) !important; display: grid; place-items: center; }
.m2n { min-width: 18px; height: 18px; padding: 0 5px; border-radius: 4px; background: var(--accent-primary); color: var(--on-accent); font-size: 11px; font-weight: 600; display: none; place-items: center; }
.m2n.on { display: grid; }
.menu2 .m2n { position: absolute; top: 2px; left: calc(50% + 8px); }
.m2side { display: none; padding: 4px 0 8px; }
body.split.m2 .m2side { display: block; }
.m2side button { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 44px; padding: 0 12px; border-radius: var(--radius-sm); font-size: 15px; text-align: left; }
.m2side button:hover { background: color-mix(in srgb, var(--text-primary) var(--row-hv), transparent); }
.m2side .m2mic { width: 100%; height: 48px; margin: 0 0 8px; justify-content: center; gap: 8px; font-weight: 600; }
.m2side .m2n { margin-left: auto; position: static; }
body.m2 :is(#navOv, #navToday, #navTasks, #navBoard, #navMeet, #navSys) { display: none !important; }
body.m2.m2-home :is(#tasksTop, #settingsBtn) { display: none !important; }
#m2Prof { display: none; }
body.m2.m2-home #m2Prof { display: grid; }
body.m2-bar #home { padding-bottom: calc(var(--m2h, 64px) + 12px); }
/* телефон: без ☰ — в шапке новый чат и профиль; тема, «Подсказать», поиск и окна сервера — в профиле */
body.m2-phone :is(#navBtn, #spaces) { display: none !important; }
body.m2-phone.m2-home :is(#themeTop, #helpBtn) { display: none !important; }
body.m2-phone.m2-new.m2-home #composeBtn { display: grid !important; }
body.m2-phone.in-chat #backBtn { display: grid !important; }
/* «Сегодня» и «Поручения» на телефоне — обычные разделы: экран кончается над нижней панелью, закрывать нечего */
body.m2-bar .brief-bg { bottom: var(--m2h, 64px); }
body.m2-bar .brief [data-bx] { display: none; }
body.m2-bar .sheet-bg:has(> [data-tasks]) { bottom: var(--m2h, 64px); padding: 0; align-items: stretch; background: var(--bg-canvas); animation: none; }
body.m2-bar .sheet-bg > [data-tasks] { width: 100%; max-width: none; height: 100%; max-height: none; border-radius: 0; box-shadow: none; animation: none; background: var(--bg-canvas); }
body.m2-bar .sheet-bg > [data-tasks]::before, body.m2-bar .sheet-bg > [data-tasks] > .cancel { display: none; }
.m2rec { text-align: center; }
.sheet.m2rec > :not(h3) { margin-left: 16px; margin-right: 16px; }
.m2f { display: flex; gap: 8px; margin-bottom: 10px; text-align: left; }
.m2f label { flex: 1; min-width: 0; font-size: 13px; color: var(--text-secondary); }
.m2f input { width: 100%; min-height: 48px; margin-top: 4px; padding: 0 12px; border: 1px solid var(--field-border); border-radius: var(--radius-sm);
  background: var(--bg-surface); color: var(--text-primary); font: inherit; font-size: 16px; }
.m2rec .m2w { display: flex; gap: 3px; align-items: center; justify-content: center; height: 56px; margin: 14px 0; }
.m2rec .m2w i { width: 4px; border-radius: 2px; background: var(--accent-primary); height: 14px; animation: m2w 1s ease-in-out infinite alternate; }
@keyframes m2w { to { height: 46px; } }
@media (prefers-reduced-motion: reduce) { .m2rec .m2w i { animation: none; } }
.m2rec .m2t0 { font-variant-numeric: tabular-nums; color: var(--text-secondary); }
.m2rec textarea { width: calc(100% - 32px); min-height: 140px; margin-top: 4px; margin-bottom: 10px; padding: 12px 14px; border: 1px solid var(--field-border); border-radius: var(--radius-sm);
  background: var(--bg-surface); color: var(--text-primary); font: inherit; resize: vertical; text-align: left; }
.m2rec .m2row { display: flex; gap: 8px; flex-wrap: wrap; }
.m2rec .m2row button { flex: 1; min-height: 48px; border-radius: var(--radius-sm); border: 1px solid var(--border-subtle); background: var(--bg-surface); color: var(--text-primary); font: inherit; font-weight: 600; cursor: pointer; }
.m2rec .m2row .main { background: var(--text-primary); color: var(--bg-canvas); border-color: var(--text-primary); }
`;
const PROFILE_SVG = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>';
const TABS = [["today", "cal"], ["orders", "tasks"], ["mic", "mic"], ["pic", "grid"], ["assistant", "chat"]];
let bar = null, side = null, prof = null, active = "", tab = "", lastBadge = -1;

function build() {
  if (document.getElementById("m2Css")) return;
  document.head.insertAdjacentHTML("beforeend", `<style id="m2Css">${CSS}</style>`);
  const btn = ([id, icon]) => id === "mic"
    ? `<button class="m2mic" data-m2="mic" type="button" aria-label="Новое поручение голосом">${ic("mic")}</button>`
    : `<button class="m2t" data-m2="${id}" type="button">${ic(icon)}<span>${esc(TAB(id).title)}</span>${id === "orders" ? '<b class="m2n" aria-hidden="true"></b>' : ""}</button>`;
  bar = document.createElement("nav"); bar.className = "menu2"; bar.id = "menu2"; bar.hidden = true; bar.setAttribute("aria-label", "Разделы");
  bar.innerHTML = `<div class="m2in">${TABS.map(btn).join("")}</div>`;
  document.body.append(bar);
  side = document.createElement("div"); side.className = "m2side"; side.id = "m2side";
  side.innerHTML = `<button class="m2mic" data-m2="mic" type="button">${ic("mic")}<span>Новое поручение</span></button>` +
    TABS.filter(([id]) => id !== "mic").map(([id, icon]) => `<button data-m2="${id}" type="button">${ic(icon)}<span>${esc(TAB(id).title)}</span>${id === "orders" ? '<b class="m2n" aria-hidden="true"></b>' : ""}</button>`).join("");
  document.getElementById("navNew").before(side);
  prof = document.createElement("button"); prof.className = "icon"; prof.id = "m2Prof"; prof.type = "button";
  prof.setAttribute("aria-label", "Профиль и настройки"); prof.title = "Профиль и настройки"; prof.innerHTML = PROFILE_SVG;
  document.getElementById("settingsBtn").before(prof);
  prof.onclick = profile;
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-m2]"); if (!b || !b.closest("#menu2, #m2side")) return;
    go(b.dataset.m2);
  });
}

// Нажатие на пункт меню. Открытые листы закрываем — как «Перейти» ядра: новый путь, старые листы не накапливаются.
export function go(id) {
  document.querySelectorAll(".sheet-bg, .ov-bg, .brief-bg, .bd-bg, .sys-bg").forEach((x) => x.remove());
  if (id === "mic") return mic();
  const s = TAB(id); if (!s) return;
  tab = ["today", "orders", "pic", "assistant"].includes(id) ? id : "";
  if (tab && !split() && view !== "home") goHomeTab("sessions");   // раздел открывается с нижней панелью
  Promise.resolve(s.run()).then(tick, (e) => toast(e?.message || "Не открылось", 4000));
  tick();
}

// «Профиль и настройки»: прежнее меню — одним нажатием; все разделы, которых нет внизу, — вторым.
export function profile() {
  const rows = SECTIONS.filter((s) => s.path[0] === "profile" && (!s.where || s.where()));
  const order = ["settings", "overview", "board", "meetings", "system", "spend", "integrations", "people", "terminal", "browser", "commands"];
  rows.sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
  const dark = document.documentElement.dataset.theme === "dark";
  const more = split() ? [] : [                        // то, что на телефоне было в шапке и в боковой панели
    { label: "Поиск по чатам", icon: "search", run: () => navSearch(true) },
    { label: dark ? "Светлая тема" : "Тёмная тема", icon: "eye", run: () => $("themeTop")?.click() },
    { label: "Подсказать", icon: "help", run: () => $("helpBtn").click() },
  ];
  const items = [{ label: "Прежнее меню", icon: "menu", sub: "как было: список слева и значки в шапке", toggle: false, run: () => legacy(true) },
    ...more, { sep: true }, ...rows.map((s) => ({ label: s.title, icon: s.icon, run: () => { tab = ""; Promise.resolve(s.run()).catch((e) => toast(e?.message || "Не открылось", 4000)); } }))];
  sheet("Профиль и настройки", items);
}
// Переключатель: «Прежнее меню» — класс снимается сразу, ничего не перезагружаем; вернуть новое — кнопка в Настройках.
export function legacy(on) {
  try { on ? localStorage.setItem(KEY, "old") : localStorage.removeItem(KEY); } catch (e) { /* без хранилища — до перезагрузки */ }
  tick();
  toast(on ? "Прежнее меню. Вернуть новое — Настройки → Внешний вид → Меню" : "Новое меню", on ? 6000 : 2500);
}

// ---- микрофон: запись → «Распознаю…» → текст → поручение (с задачей владельца: tasks.add) ----
export const last = { bytes: 0, ms: 0, text: "" };       // последняя запись — для проверки «микрофон действительно записывает»
async function mic() {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return toast("Этот браузер не даёт панели микрофон", 5000);
  let stream; try { stream = await micGet(); } catch (e) { return micHelp(e, mic); }
  const type = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
  const RS = await part("recsafe").catch(() => null), S = RS?.session(type), chunks = [];
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.m2sheet = "mic";
  bg.innerHTML = `<div class="sheet m2rec" role="dialog" aria-label="Новое поручение голосом"><h3>Говорите</h3>
    <div class="m2w" aria-hidden="true">${Array.from({ length: 17 }, (_, i) => `<i style="animation-delay:${-(i * 37 % 100) / 100}s"></i>`).join("")}</div>
    <div class="m2t0" role="timer">0:00</div><p class="note" id="m2msg">Запись идёт. Нажмите «Готово», когда закончите.</p>
    <div class="m2row"><button type="button" data-no>Отмена</button><button type="button" class="main" data-ok>Готово</button></div></div>`;
  document.body.append(bg);
  const rec = new MediaRecorder(stream, type ? { mimeType: type } : {}), t0 = Date.now();
  rec.ondataavailable = (e) => { if (e.data.size) { chunks.push(e.data); S?.push(e.data); last.bytes += e.data.size; } };
  last.bytes = 0; last.ms = 0; last.text = "";
  const tm = setInterval(() => { const s = Math.floor((Date.now() - t0) / 1000); bg.querySelector(".m2t0").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }, 250);
  let cancelled = false;
  rec.onstop = async () => {
    clearInterval(tm); last.ms = Date.now() - t0; micPark();
    if (cancelled) { S?.drop(); return bg.remove(); }
    const blob = new Blob(chunks, { type: (type || "audio/webm").split(";")[0] }); if (S) blob.rec = S;
    bg.querySelector("h3").textContent = "Распознаю…"; bg.querySelector(".m2w").hidden = true; bg.querySelector(".m2row").hidden = true;
    try {
      const d = await part("voicejob").then((m) => m.sttJob(blob));
      const text = (d.text || "").trim(); if (!text) throw new Error("Ничего не расслышал — попробуйте ещё раз");
      last.text = text; draft(bg, text);
    } catch (e) { toast("Не распознал: " + e.message, 6000); bg.remove(); }
  };
  rec.start(S && RS ? RS.SLICE : undefined);
  bg.querySelector("[data-no]").onclick = () => { cancelled = true; rec.state !== "inactive" ? rec.stop() : bg.remove(); };
  bg.querySelector("[data-ok]").onclick = () => rec.state !== "inactive" && rec.stop();
}
// Текст — в карточку: человек проверяет и сохраняет. Сохранили — это обычная задача владельца (tasks.add), как «Задачи».
function draft(bg, text) {
  bg.querySelector(".sheet").innerHTML = `<h3>Проверьте поручение</h3><textarea aria-label="Что поручить"></textarea>
    <div class="m2f"><label>Кому<input data-who maxlength="200" autocomplete="off" placeholder="Необязательно"></label>
      <label>Срок<input data-due type="date"></label></div>
    <p class="note">Сохранится в «Поручениях». Никому не отправляется.</p>
    <div class="m2row"><button type="button" data-no>Не сохранять</button><button type="button" class="main" data-save>Сохранить</button></div>`;
  const ta = bg.querySelector("textarea"); ta.value = text;
  bg.querySelector("[data-no]").onclick = () => bg.remove();
  bg.querySelector("[data-save]").onclick = async (e) => {
    const t = ta.value.trim(); if (!t) return;
    e.target.disabled = true;
    try {
      const who = bg.querySelector("[data-who]").value.trim(), due = bg.querySelector("[data-due]").value;
      await api("/api/tasks/add", { title: t.split(/(?<=[.!?])\s/)[0].slice(0, 120), text: t.slice(0, 2000), next: "Разобрать голосовое поручение", kind: "other",
        ...(who ? { with: who } : {}), ...(due ? { due } : {}) });
      bg.remove(); toast("Сохранено в «Поручениях»", 3500); part("tasks").then(() => tasksOpen()).catch(() => {});
    } catch (er) { e.target.disabled = false; toast("Не сохранилось: " + er.message + " — текст остался в поле", 6000); }   // текст не теряем
  };
}

// ---- состояние: раз в 300 мс (дёшево): панель/блок, значок «Поручения», активный пункт, отступы ----
function tick() {
  const on = enabled(), phone = !split(), home = view === "home";
  if (on) build();                                    // не владельцу и не в демо — страница не меняется вовсе
  if (!bar) return;
  document.body.classList.toggle("m2", on);
  document.body.classList.toggle("m2-home", on && home);
  document.body.classList.toggle("m2-phone", on && phone);
  document.body.classList.toggle("m2-new", on && meta?.role !== "viewer");
  // «Сегодня» и «Поручения» открыты — это разделы: панель на месте, пункт подсвечен
  const page = document.querySelector(".brief-bg") ? "today" : document.querySelector(".sheet-bg > [data-tasks]") ? "orders" : "";
  const showBar = on && phone && (home || !!page);
  bar.hidden = !showBar;
  document.body.classList.toggle("m2-bar", showBar);
  if (showBar) document.documentElement.style.setProperty("--m2h", bar.offsetHeight + "px");
  if (!on) return;
  const n = typeof taskNums === "function" ? (taskNums().urgent || 0) : 0;
  const head = document.querySelector("[data-tasks] > h3"), title = n ? `Поручения · срочно ${n}` : "Поручения";
  if (head && head.textContent !== title) head.textContent = title;      // одно название и то же число, что на пункте меню
  if (n !== lastBadge) {
    lastBadge = n;
    document.querySelectorAll(".m2n").forEach((b) => { b.textContent = n > 99 ? "99+" : String(n); b.classList.toggle("on", n > 0); });
    const lab = n ? `Поручения: срочно ${n}` : "Поручения";
    document.querySelectorAll('[data-m2="orders"]').forEach((b) => b.setAttribute("aria-label", lab));
  }
  active = page || (view === "home" && !document.querySelector(".sheet-bg, .ov-bg, .bd-bg, .sys-bg") ? (homeView === "sessions" ? (projMode() ? "pic" : "assistant") : "") : tab);
  document.querySelectorAll("[data-m2]").forEach((b) => {
    if (b.dataset.m2 === "mic") return;
    if (b.dataset.m2 === active) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
}

export function init() {
  tick();
  setInterval(tick, 300);
  document.addEventListener("visibilitychange", tick);
}
