// «Одна большая кнопка» (владелец 24.12: «сказал — карточка поручения или что-то другое»). Круглый микрофон на главной:
// нажал — говорю, нажал ещё раз — карточка: поручение, напоминание, сообщение человеку или вопрос агенту. Вид можно
// сменить одним касанием, поля — поправить. Ничего не создаётся и не отправляется, пока человек не нажал кнопку внизу;
// сообщение человеку — черновиком. Запись — та же диктовка ядра (voiceStart): защита от обрыва и запасной путь общие.
const K = { task: ["Поручение", "tasks", "Создать поручение"], remind: ["Напоминание", "bell", "Напомнить"],
  message: ["Сообщение", "send", "Сохранить черновик"], agent: ["Помощнику", "spark", "Передать помощнику"] };
const zone = () => (typeof effTz === "function" ? effTz() : "") || Intl.DateTimeFormat().resolvedOptions().timeZone || "";
let bg = null, card = null;

const close = () => { document.removeEventListener("keydown", esc1); if (vs?.where === MIC) voiceCancel(vs); bg?.remove(); bg = card = null; };
const esc1 = (e) => {
  if (e.key !== "Escape" || !bg) return;
  const over = [...document.querySelectorAll("body > .sheet-bg, body > .pal-bg, body > .pop")].at(-1);   // сверху другое окно («? Подсказать») — Esc его, не карточку (T783)
  if (over && over !== bg) return;
  close();
};
// Диктовка ядра пишет в поле #ovText; «➤» в строке записи и вторая половина нажатия большой кнопки — сразу разбор
const MIC = { inp: "ovText", hide: [], after: "ovText", liveHide: [], liveAfter: "ovText", send: () => make() };

export function init() {
  const go = () => {
    const on = meta?.role === "owner" && !meta?.space;       // доска задач пока только у владельца (access.py)
    let b = document.getElementById("oneMic");
    strip(on);
    if (!on) return b?.remove();
    if (b) return;
    b = document.createElement("button"); b.id = "oneMic"; b.type = "button";
    b.setAttribute("aria-label", "Сказать: поручение, напоминание или вопрос"); b.title = "Сказать"; b.innerHTML = ic("mic");
    b.onclick = () => open(false); document.body.append(b);   // T785: шторка открывается без записи — сначала заголовок, запись по кнопке внутри
    hideOnScroll(b);
  };
  go(); setTimeout(go, 3000);                                 // роль приходит с /api/meta — может быть позже
}

// Кнопка не закрывает «⋯» и дату у карточек: листаете вниз — она уходит, листаете вверх или остановились — возвращается (T541)
function hideOnScroll(b) {
  const last = new WeakMap();
  document.addEventListener("scroll", (e) => {
    const el = e.target === document ? document.scrollingElement : e.target; if (!el || el === b) return;
    const y = el.scrollTop || 0, prev = last.get(el) ?? 0; last.set(el, y);
    if (y > prev + 4) b.classList.add("away"); else if (y < prev - 4) b.classList.remove("away");
    if (y < 40) b.classList.remove("away");                    // у самого верха — возвращается; внизу не выскакивает по таймеру поверх «⋯» (T628)
  }, true);
}

// В чате большая кнопка закрывала бы переписку — там она в верхней полосе, рядом с «Браузер» и «Терминал»
function strip(on) {
  const box = document.getElementById("spaces"); let b = box?.querySelector(".sp-say");
  if (!on) return b?.remove();
  if (!box || b) return;
  b = document.createElement("button"); b.type = "button"; b.className = "sp-say"; b.title = "Сказать — карточка готова";
  b.innerHTML = ic("mic") + '<span class="lbl">Сказать</span>'; b.onclick = (e) => { e.stopPropagation(); open(true); };
  box.append(b);
}

export function open(talk) {
  close(); card = null;
  bg = document.createElement("div"); bg.className = "sheet-bg ov-bg";
  bg.innerHTML = `<div class="sheet ov" role="dialog" aria-label="Сказать"><h3>Что нужно сделать?</h3>
    <textarea id="ovText" rows="2" aria-label="Что нужно сделать?" placeholder="Например: Марине подготовить смету по террасе к пятнице"></textarea>
    <div id="ovCard"></div><button type="button" id="ovMic"></button><p class="note" id="ovTip" role="status"></p>
    <button class="cancel" type="button" data-ovclose>Закрыть</button></div>`;
  bg.dataset.escOwn = "1"; document.addEventListener("keydown", esc1);   // «Закрыть» и Esc — через close(): запись останавливается (T495)
  bg.querySelector("[data-ovclose]").onclick = close;
  document.body.append(bg);
  bg.addEventListener("click", (e) => { if (e.target === bg) close(); });
  bg.querySelector("#ovMic").onclick = tap;
  bg.querySelector("#ovText").oninput = () => { fitLines(bg.querySelector("#ovText")); if (!card) paint(); };
  paint();
  (talk || bg.querySelector("#ovText").hidden ? bg.querySelector("#ovMic") : bg.querySelector("#ovText")).focus({ preventScroll: true });   // фокус — внутрь шторки (T520)
  if (talk) tap();
}

function tap() {                                              // одна кнопка: говорить → готово → карточка
  if (vs?.where === MIC) { if (vs.cap) voiceStop(true); return; }
  if (vs || micBar) return;
  if (!card && bg.querySelector("#ovText").value.trim()) return make();
  if (!canStream()) return toast(card ? "Здесь нет доступа к микрофону — поправьте текст руками" : "Здесь нет доступа к микрофону — напишите текстом", 4500);   // карточка и правки остаются (T496)
  if (card) { card = null; bg.querySelector("#ovText").value = ""; bg.querySelector("#ovText").hidden = false; bg.querySelector("#ovCard").innerHTML = ""; bg.querySelector("h3").textContent = "Что нужно сделать?"; }
  voiceStart(MIC); watch();
}
function watch() {                                            // вид кнопки — по состоянию записи
  paint(); if (!bg) return;
  if (vs?.where === MIC || micBar) setTimeout(watch, 200); else paint();
}

function paint(busy) {
  if (!bg) return;
  const b = bg.querySelector("#ovMic"), tip = bg.querySelector("#ovTip"), live = vs?.where === MIC, typed = !!bg.querySelector("#ovText").value.trim();
  const st = busy ? "busy" : live ? (vs.cap ? (vs.ending ? "busy" : "rec") : "busy") : card ? "again" : typed ? "ok" : "";
  if (b.dataset.st !== st || !b.innerHTML) {
    b.dataset.st = st; b.className = st;
    b.innerHTML = st === "busy" ? "<span class=\"spin\"></span>" : ic(st === "rec" || st === "ok" ? "check" : "mic") + (st === "again" ? "<span class=\"lbl\">Сказать заново</span>" : "");
    b.setAttribute("aria-label", { rec: "Готово", ok: "Разобрать", again: "Сказать заново", busy: "Подождите" }[st] || "Говорить");
  }
  tip.textContent = busy ? "Разбираю…" : { rec: "Говорите. Нажмите ещё раз, когда закончите", ok: "Нажмите, чтобы разобрать", again: "", busy: "Секунду…" }[st] ?? "Нажмите и говорите";
}

async function make() {
  if (!bg) return;
  const text = bg.querySelector("#ovText").value.trim(); if (!text) return paint();
  const mine = bg; paint(true);
  let d;
  try { d = await api("/api/voice/card", { text, tz: zone() }); }
  catch (e) { d = { kind: "task", title: text.slice(0, 120), who: "", due: "", at: "", draft: "", text, by: "words" }; }   // нет связи с моделью — карточка всё равно есть
  if (bg !== mine) return;
  card = d; show(); paint();
}

const field = (id, label, html) => `<label class="ov-f" for="${id}"><span>${label}</span>${html}</label>`;
function show() {
  const c = card, box = bg.querySelector("#ovCard"), msg = c.kind === "message", v = (x) => esc(x || "");
  const soon = () => { const d = new Date(Date.now() + 3600e3); d.setMinutes(0, 0, 0); return d.toLocaleString("sv-SE", { timeZone: zone() || undefined }).slice(0, 16).replace(" ", "T"); };
  box.innerHTML = `<div class="ov-k" role="radiogroup" aria-label="Что это">${Object.entries(K).map(([k, [t, i]]) =>
      `<button type="button" role="radio" aria-checked="${k === c.kind}" data-k="${k}">${ic(i, "s16")}<span>${t}</span></button>`).join("")}</div>
    ${field("ovTitle", c.kind === "agent" ? "Вопрос" : "Что сделать", `<textarea id="ovTitle" rows="2">${v(c.kind === "agent" ? c.text : c.title)}</textarea>`)}
    ${c.kind === "task" || msg ? field("ovWho", msg ? "Кому" : "Кто отвечает", `<input id="ovWho" value="${v(c.who)}" placeholder="${msg ? "имя" : "вы"}">`) : ""}
    ${c.kind === "task" || msg ? field("ovDue", "Срок", `<input id="ovDue" type="date" value="${v(c.due)}">`) : ""}
    ${c.kind === "remind" ? field("ovAt", "Когда", `<input id="ovAt" type="datetime-local" value="${v(c.at || soon())}">`) : ""}
    ${msg ? field("ovDraft", "Текст", `<textarea id="ovDraft" rows="3">${v(c.draft || c.text)}</textarea>`) : ""}
    <button type="button" class="btn" id="ovGo">${K[c.kind][2]}</button>
    ${msg ? `<p class="note">Сохраню черновиком. Отправляете вы сами.</p>` : ""}`;
  bg.querySelector("h3").textContent = "Проверьте карточку"; bg.querySelector("#ovText").hidden = true;
  box.querySelectorAll("textarea").forEach((t) => { fitLines(t); t.oninput = () => fitLines(t); });
  box.querySelectorAll("[data-k]").forEach((b) => (b.onclick = () => { read(); card.kind = b.dataset.k; show(); }));
  box.querySelector("#ovGo").onclick = (e) => go(e.currentTarget);
}
function read() {                                             // правки человека не теряем при смене вида
  const g = (id) => bg.querySelector("#" + id)?.value.trim();
  if (card.kind === "agent") card.text = g("ovTitle") || card.text; else card.title = g("ovTitle") || card.title;
  for (const [id, k] of [["ovWho", "who"], ["ovDue", "due"], ["ovAt", "at"], ["ovDraft", "draft"]]) if (g(id) != null) card[k] = g(id);
}

// Куда передать вопрос: варианты — в той же шторке; экран меняется только после выбора человека (T499).
async function placeStep(text, btn) {
  btn.disabled = true;
  let d; try { d = await api("/api/place", { text }); } catch (e) { d = { options: [] }; }
  if (!bg) return;
  const box = bg.querySelector("#ovCard"), items = [];
  if (typeof view !== "undefined" && view === "session" && current && sessions.some((x) => x.id === current))
    items.push(["w", current, "В этот чат", "где вы сейчас"]);
  for (const o of d.options || []) {
    if (o.w && sessions.some((x) => x.id === o.w)) items.push(["w", o.w, `${o.name} → ${o.title}`, "продолжить этот чат"]);
    else if (o.project) items.push(["p", o.project, `${o.name} → новый чат`, "новый чат в этом проекте"]);
  }
  items.push(["p", "", "Новый чат без проекта", "личное или разовое дело"]);
  bg.querySelector("h3").textContent = "Куда передать?";
  box.innerHTML = `<div class="ov-k" style="grid-template-columns:1fr">${items.map(([k, id, t, sub], i) =>
    `<button type="button" data-pl="${i}"><span>${esc(t)}<br><small>${esc(sub)}</small></span></button>`).join("")}</div>
    <button type="button" class="btn ghost" data-plback>Назад к карточке</button>`;
  box.querySelector("[data-plback]").onclick = () => { bg.querySelector("h3").textContent = "Проверьте карточку"; show(); };
  box.onclick = async (e) => {
    const b = e.target.closest("[data-pl]"); if (!b) return;
    const [k, id] = items[+b.dataset.pl];
    close();
    if (k === "w") { await openSession(id); if (current !== id) return toast("Чат не открылся — попробуйте ещё раз", 4000); }
    else { newChat(); if (!DRAFT) return toast("Чат не открылся — попробуйте ещё раз", 4000); Object.assign(DRAFT, { proj: id, place: false }); }
    $("input").value = text; grow(); void sendText();
  };
}

async function go(btn) {
  read(); const c = card;
  if (c.kind === "agent") return placeStep(c.text, btn);       // «одно окно»: место выбираем здесь же, экран не меняем (T499)
  if (!c.title) return toast("Напишите, что сделать");
  if (c.kind === "message" && !c.who) { bg.querySelector("#ovWho").focus(); return toast("Кому написать?"); }
  const base = { title: c.title, text: c.text, ...(c.due && c.kind !== "remind" ? { due: c.due } : {}) };
  const body = c.kind === "remind" ? { ...base, kind: "other", remind_at: c.at, tz: zone(), next: "напомнить" }
    : c.kind === "message" ? { ...base, kind: "write", to: c.who, who: c.who, draft: c.draft || c.text, next: "проверить текст и отправить" }
      : { ...base, kind: "other", who: c.who, next: c.who ? "передать: " + c.who : "сделать" };
  btn.disabled = true;
  try {
    const t = await api("/api/tasks/add", body);
    haptic("notificationOccurred", "success"); close();
    toast(t.dup ? "Такое напоминание уже есть" : c.kind === "remind" ? "Напомню " + c.at.replace("T", " в ") : c.kind === "message" ? "Черновик — в «Задачах»" : "Поручение — в «Задачах»", 3500);
    if (typeof tasksCount === "function") Promise.resolve(tasksCount()).catch(() => {});
  } catch (e) { btn.disabled = false; toast("Не сохранилось: " + e.message, 5000); }   // карточка остаётся на экране
}

document.head.insertAdjacentHTML("beforeend", `<style>
  #oneMic, #ovMic { display: grid; place-items: center; border: 0; border-radius: 50%; background: var(--accent-primary); color: var(--on-accent); cursor: pointer; }
  #oneMic { position: fixed; z-index: 5; right: 20px; bottom: calc(20px + env(safe-area-inset-bottom)); width: 72px; height: 72px; box-shadow: 0 4px 16px rgba(0,0,0,.24); }
  #oneMic { transition: transform .18s ease, opacity .18s ease; } #oneMic.away { transform: translateX(90px); opacity: 0; pointer-events: none; }
  body:has(#oneMic) #home { padding-bottom: 88px; }   /* последняя карточка списка прокручивается выше кнопки (T628) */
  #oneMic .i, #ovMic .i { width: 30px; height: 30px; color: inherit; }
  body.in-chat #oneMic, body.simple-on #oneMic, body.on-login #oneMic, body:has(.sheet-bg) #oneMic, body:has(.cn-search) #oneMic { display: none; }   /* T558: на «Подключениях» не закрывает карточки */
  .spaces button.sp-say { background: var(--accent-primary); border-color: var(--accent-primary); color: var(--on-accent); } .spaces button.sp-say .i { color: inherit; }
  body:not(.in-chat) #home, body:not(.in-chat) #content { padding-bottom: 108px; }
  body:not(.in-chat) .spaces button.sp-say { display: none; }   /* на главной микрофон уже есть внизу — не дублируем (T498) */
  body:has(#mini:not([hidden])) #oneMic { bottom: calc(84px + env(safe-area-inset-bottom)); }
  @media (max-width: 520px) { #oneMic { width: 56px; height: 56px; right: auto; left: 16px; } #oneMic.away { transform: translateX(-90px); }   /* T737: уходит за левый край, где стоит */
     /* T648: слева — правый столбец «⋯» карточек свободен */
  body:has(input:focus, textarea:focus, select:focus) #oneMic { display: none; }
  #oneMic .i { width: 26px; height: 26px; } }
  .ov textarea, .ov input { width: 100%; box-sizing: border-box; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); padding: 11px 12px; background: var(--bg-surface); resize: none; }
  .ov > textarea, .ov #ovCard { margin: 0 0 12px; } .ov { padding: 16px 16px calc(16px + env(safe-area-inset-bottom)); } .ov h3 { margin: 0 0 12px; padding: 0; }
  #ovMic { width: 88px; height: 88px; margin: 8px auto 0; } #ovMic.rec { background: var(--status-danger); } #ovMic.busy { background: var(--bg-subtle); color: var(--text-primary); }
  #ovMic.again { width: auto; height: 48px; padding: 0 20px; gap: 8px; border-radius: 24px; grid-auto-flow: column; background: var(--bg-subtle); color: var(--text-primary); font: inherit; font-weight: 500; } #ovMic.again .i { width: 22px; height: 22px; }
  #ovMic .spin { width: 24px; height: 24px; border-radius: 50%; border: 2px solid currentColor; border-right-color: transparent; animation: spin .8s linear infinite; }
  .ov #ovTip { text-align: center; margin: 10px 0 0; min-height: 1.4em; } .ov .recbar .ok, .ov .recbar .txt { display: none; }
  .ov-k { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 0 0 12px; }
  .ov-k button { display: flex; align-items: center; justify-content: center; gap: 6px; min-height: 44px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface); color: var(--text-secondary); font: inherit; font-size: calc(14px * var(--fz, 1)); }
  .ov-k button[aria-checked="true"] { border-color: var(--accent-primary); color: var(--text-primary); background: var(--accent-soft); }
  .ov-f { display: block; margin: 0 0 10px; } .ov-f > span { display: block; margin: 0 0 4px; font-size: calc(13px * var(--fz, 1)); color: var(--text-secondary); }
  .ov #ovGo { width: 100%; margin: 6px 0 0; background: var(--accent-primary); color: var(--on-accent); }
</style>`);
