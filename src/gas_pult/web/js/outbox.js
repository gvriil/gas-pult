// Отправленное и набранное не пропадают из браузера (P0 14.12: пузырёк с расшифровкой стёрся сам через 120 с).
// - Очередь отправки — в IndexedDB этого устройства: переживает обновление и закрытие вкладки. Из неё сообщение уходит
//   только когда оно видно в переписке (или сервер подтвердил это по разговору агента) или человек нажал «Удалить».
// - Не появилось — «Не дошло до агента»: «Отправить ещё раз», «В поле ввода», «Скопировать». По таймеру — никогда.
// - Черновик поля ввода — у каждого чата свой, в localStorage.
// Чат узнаём по постоянному номеру (cid): сменили модель — окно и id сессии новые, а набранное и неотправленное — того же
// чата (стенд 17.12: после смены модели они исчезали с экрана).
// Всё, что принадлежит ядру (pending, current, $, esc…), — общая область страницы.

const DB = DEMO ? "gas-pult-outbox-demo" : "gas-pult-outbox", ST = "pending", PRE = DEMO ? "demo-draft:" : "draft:";
const LATE = 90000;                                  // нет ни в переписке, ни на сервере, агент свободен — «не дошло»
const FIELDS = ["id", "text", "w", "sid", "state", "err", "at", "born", "server", "after"];
let db = null, saved = new Map(), ready = false, shown = { key: "", value: "" }, plain = { key: "", value: "" };

const open = () => db ||= new Promise((ok, no) => {
  const r = indexedDB.open(DB, 1);
  r.onupgradeneeded = () => r.result.createObjectStore(ST, { keyPath: "id" });
  r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
});
async function tx(mode, fn) {
  const d = await open();
  return new Promise((ok, no) => { const t = d.transaction(ST, mode), r = fn(t.objectStore(ST)); t.oncomplete = () => ok(r?.result); t.onerror = () => no(t.error); });
}
const cid = (s) => s?.chat || s?.sid || "";
const slim = (p) => Object.fromEntries(FIELDS.filter((k) => p[k] !== undefined).map((k) => [k, p[k]]));

// Записать очередь, как она сейчас: новое и изменённое — положить, ушедшее — убрать.
export function persist() {
  if (!ready) return;
  const now = new Map();
  for (const p of pending) {
    if (!p.id) continue;
    p.born ||= Date.now(); p.sid ||= cid(sessions.find((s) => s.id === p.w));
    now.set(p.id, JSON.stringify(slim(p)));
  }
  const put = [...now].filter(([id, v]) => saved.get(id) !== v), gone = [...saved.keys()].filter((id) => !now.has(id));
  if (!put.length && !gone.length) return;
  saved = now;
  tx("readwrite", (s) => { put.forEach(([, v]) => s.put(JSON.parse(v))); gone.forEach((id) => s.delete(id)); }).catch(() => {});
}

// Ожидающие, которых в переписке ещё нет. Один и тот же текст шлют дважды («да», «продолжай»), поэтому дошедшим
// считаем только сообщение, появившееся ПОСЛЕ отправки (after — последний номер ленты в тот миг), и каждое — за одно
// ожидающее. Раньше второе «да» принималось за первое: пузырёк исчезал, а сообщение не уходило на сервер (16.12).
// Чат ещё просыпается — сообщение не отправлено. Лента стала короче — журнал сменился, номера начались заново. Отправили
// раньше, чем загрузилась лента (after нет), — смотрим на время сообщения (минуты, UTC; запас — 2 минуты).
export function notSeen(list, items, same) {
  const used = new Set(), last = items.at(-1)?.i ?? -1;
  const old = (m, p) => p.after == null && Date.parse(String(m.ts).replace(" ", "T") + "Z") < (p.born || Date.now()) - 120000;
  return list.filter((p) => {
    if (p.state === "waking") return true;
    const from = p.after <= last ? p.after : -1;
    const m = items.find((m) => m.role === "user" && m.i > from && !used.has(m.i) && !old(m, p) && same(m.text, p.text));
    if (m) used.add(m.i);
    return !m;
  });
}

// Сообщение этого чата? Окно перезапустили (смена модели) — тот же разговор в новом окне, пузырёк переезжает с ним.
export function mine(p) {
  if (!p.w || p.w === current) return true;
  if (!p.sid || ![cid(cur()), cur()?.sid].includes(p.sid) || sessions.some((s) => s.id === p.w)) return false;
  p.w = current; return true;
}

// Окно открытого чата исчезло: модель сменили — здесь, в боте или на другом устройстве. Идём за чатом в новое окно; оно
// открывается несколько секунд, и всё это время сервер говорит, что чат переезжает (MOVING). Раньше страница писала
// «Чат завершён» и уходила на главную, а простой режим молча открывал другой чат (стенд 17.12). Ответ: id нового окна,
// "wait" — ещё ждём, "" — чат и правда закрыли (спросили дважды: список окон мог быть чуть старше метки).
let gone = {};
export function follow(simple) {
  const at = simple ? SIM.w : current, k = simple ? plain.key.slice(2) : shown.w === current ? shown.key : "", now = Date.now();
  const s = k && sessions.find((x) => x.id !== at && cid(x) === k);
  if (s || !k || NAV.gone.has(at)) return s?.id || "";
  if (gone.at !== at) gone = { at, t: now };                // окно исчезло только что; id окон не повторяются
  if (!MOVING.includes(at) && now - gone.t > 1200) return "";
  if (!simple) { clearTimeout(gone.n); gone.n = setTimeout(refresh, 1500); }   // в покое опрос — раз в 10 с
  return "wait";
}
// То же для отправленного: сообщение уходит в новое окно своего чата. Нового окна нет и не будет — false.
export async function moved(p) {
  const k = p.sid || cid(sessions.find((s) => s.id === p.w));
  for (let n = 0; n < 40 && (n < 3 || MOVING.includes(p.w)); n++) {
    await refresh();
    const s = sessions.find((x) => x.id === p.w) || (k && sessions.find((x) => cid(x) === k));
    if (s || !k) { const other = !!s && s.id !== p.w; if (other) p.w = s.id; return other; }
    await new Promise((r) => setTimeout(r, 1500));
  }
  return false;
}

const who = () => cur()?.model || ({ antigravity: "Antigravity", codex: "Codex", pi: "Pi", opencode: "OpenCode", hermes: "Hermes" }[cur()?.harness]) || profileOf(cur()?.profile)?.title || "Агент";
const btn = (attr, id, label) => ` <button class="link" ${attr}="${esc(id)}">${label}</button>`;
export function stateHtml(p) {
  if (p.state === "sent" && !p.server && Date.now() - (p.at || 0) > LATE && cur()?.status !== "busy") p.state = "nodeliver";
  const bad = /fail|lost|nodeliver/.test(p.state), again = btn("data-resend", p.id, "Отправить ещё раз"), drop = btn("data-unsend", p.id, "Удалить");
  const text = {
    sending: Date.now() - (p.born || Date.now()) > 5000 ? "жду, пока агент будет готов принять…" : "отправляется…",
    waking: "чат просыпается — сообщение уйдёт через несколько секунд…",
    wfail: "чат не проснулся — " + esc(p.err || "") + btn("data-resend", p.id, "Попробовать ещё") + drop,
    unsure: "связь прервалась — проверяю, дошло ли…",
    sent: cur()?.status === "busy" ? `доставлено · ${esc(who())} занят и прочитает по ходу работы` : "передано в " + esc(cur()?.name || "сессию"),
    fail: "не отправлено — " + esc(p.err || "") + again,
    lost: "нет связи — не знаю, дошло ли" + again,
    nodeliver: "Не дошло до агента" + again,
  }[p.state] || "";
  const keep = bad && p.state !== "wfail" ? btn("data-toinput", p.id, "В поле ввода") + btn("data-pcopy", p.id, "Скопировать") + drop : "";
  return `<div class="state ${p.state === "sent" ? "ok" : bad ? "bad" : "wait"}">${text}${keep}</div>`;
}

// Состояния своих сообщений с сервера (вместе с /api/activity) — по ним, а не по таймеру.
export const ids = () => pending.filter((p) => p.id && ["sent", "nodeliver"].includes(p.state)).slice(-20).map((p) => p.id);
export function apply(states) {
  if (!states) return;
  let changed = false;
  for (const p of pending) {
    const s = states[p.id];
    if (!s || p.server === s.status) continue;
    p.server = s.status; changed = true;
    if (s.status === "unconfirmed" || s.status === "failed") { p.state = "nodeliver"; p.err = s.error || ""; }
    else if (s.status === "confirmed") p.done = true;
    else if (p.state === "nodeliver") p.state = "sent";
  }
  pending = pending.filter((p) => !p.done);
  if (changed && tab === "chat" && view === "session") renderChat(false);
  persist();
}

// ---------- черновик: у каждого чата свой ----------
// Окно закрыли, а новое ещё не открылось (идёт смена модели) — чат прежний.
const key = () => DRAFT ? "new" : !current ? "" : cid(cur()) || (current === shown.w && shown.key) || current;
const read = (k) => { try { return localStorage.getItem(PRE + k) || ""; } catch (e) { return ""; } };
const write = (k, v) => { try { v.trim() ? localStorage.setItem(PRE + k, v) : localStorage.removeItem(PRE + k); } catch (e) {} };

export function forget(k) { write(k, ""); if (shown.key === k) shown = { key: "", value: "" }; }
function simpleSync() {                              // простой режим: свой черновик у каждого чата
  const el = $("sInput"), s = sessions.find((x) => x.id === SIM.w);
  if (!SIM.w || (!s && plain.key)) return;
  const k = "s:" + (cid(s) || SIM.w);
  if (k !== plain.key) {
    const moved = plain.key && plain.value === el.value;
    plain = { key: k, value: read(k) || read("s:" + SIM.w) || (moved ? "" : el.value) };
    if (el.value !== plain.value) { el.value = plain.value; sGrow(); }
  } else if (el.value !== plain.value) write(k, plain.value = el.value);
}
export function draftSave() {
  if (!ready || !shown.key || key() !== shown.key) return;      // чат уже другой — не записать его текст прежнему
  const value = $("input").value;
  if (value !== shown.value) write(shown.key, shown.value = value);
}
export function draftLoad() {                        // открыли другой чат — в поле его черновик
  if (!ready) return;
  const k = key(), old = !DRAFT && cur()?.sid;
  if (old && old !== k && read(old)) {               // набрано до обновления пульта; в чате есть и другой черновик — оставить оба
    if (!read(k).includes(read(old))) write(k, [read(k), read(old)].filter(Boolean).join("\n\n"));
    write(old, "");
  }
  if (k === shown.key) { shown.w = DRAFT ? "" : current; return; }      // тот же чат в новом окне
  const field = $("input").value, w = DRAFT ? "" : current;
  if (shown.key && w && w === shown.w) {             // то же окно получило id разговора — черновик переезжает с ним
    write(shown.key, ""); write(k, field); shown = { key: k, value: field, w }; return;
  }
  // поле не менялось с прошлой сверки — это текст прежнего чата; изменилось — его уже подставили этому («В чат»)
  const value = shown.key && shown.value === field ? read(k) : field || read(k);
  shown = { key: k, value, w };
  if (value) write(k, value);
  if (field !== value) { $("input").value = value; grow(); }
}
// Набранное в терминале и не отправленное: перезапуск окна его стирает. Вернуть в поле и не затереть то, что там уже есть.
export function take(d) {
  const el = $("input"), v = el.value;
  if (!d?.draft || v.includes(d.draft)) return;
  el.value = [v.trim() && v, d.draft].filter(Boolean).join("\n\n"); grow(); draftSave();
}
function tick() { if (key() !== shown.key) draftLoad(); else draftSave(); simpleSync(); }

export async function init() {
  let old = [];
  try { old = await tx("readonly", (s) => s.getAll()) || []; } catch (e) { /* нет IndexedDB — очередь только в памяти */ }
  old.sort((a, b) => (a.born || 0) - (b.born || 0));
  for (const p of old) if (["sending", "waking", "unsure"].includes(p.state)) p.state = "lost";   // вкладку закрыли посреди отправки
  saved = new Map(old.map((p) => [p.id, JSON.stringify(slim(p))]));
  pending = [...old.filter((p) => !pending.some((x) => x.id === p.id)), ...pending];
  ready = true; tick(); persist();
  setInterval(() => { tick(); persist(); }, 700);
  addEventListener("pagehide", () => { draftSave(); simpleSync(); persist(); });
  $("input").addEventListener("input", () => { if (key() === shown.key) draftSave(); });
  $("content").addEventListener("click", (e) => {
    const t = e.target.closest("[data-toinput]"), c = e.target.closest("[data-pcopy]"), id = t?.dataset.toinput || c?.dataset.pcopy;
    const p = id && pending.find((x) => x.id === id);
    if (!p) return;
    if (c) return navigator.clipboard?.writeText(p.text).then(() => toast("Скопировано"), () => toast("Не скопировалось — выделите текст сообщения"));
    $("input").value = $("input").value.trim() ? $("input").value + "\n\n" + p.text : p.text;
    pending = pending.filter((x) => x !== p); grow(); draftSave(); persist(); renderChat(false); $("input").focus();
  });
  if (old.length && view === "session" && tab === "chat") renderChat(false);
  if (old.some((p) => p.state === "lost")) retryLost();          // тот же id — сервер не вставит дважды
}
