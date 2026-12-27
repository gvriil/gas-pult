// «Мессенджер» (T592, план 2026-12-25): люди и агенты в одном списке, переписка человека по его каналам одной лентой,
// у каждого сообщения виден источник. Модуль отдельный: свой код, своя база (/api/hub*, hub/), выключатель
// `hub = false` в config.toml (кнопки нет). Здесь только чтение; отправка — отдельным шагом, по кнопке человека.
// Связывает человек: пульт предлагает («то же имя»), нажимает человек; «Разъединить» — всегда рядом.

const css = document.createElement("style");
css.textContent = `
.hub-bg { position: fixed; inset: 0; z-index: 60; background: var(--bg-canvas); display: flex; flex-direction: column; color: var(--text-primary); }
.hub-top { display: flex; align-items: center; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--border-subtle); }
.hub-top h2 { margin: 0; font-size: 18px; flex: none; }
.hub-lights { display: flex; gap: 10px; overflow-x: auto; flex: 1; min-width: 0; scrollbar-width: none; font-size: calc(12px * var(--fz, 1)); color: var(--text-secondary); }
.hub-lights::-webkit-scrollbar { display: none; }
.hub-lights span { flex: none; display: inline-flex; align-items: center; gap: 4px; }
.hub-lights i { width: 8px; height: 8px; border-radius: 50%; background: var(--text-muted); }
.hub-lights .ok i { background: var(--status-success, #2E7D4F); } .hub-lights .wait i { background: var(--status-warning, #B45309); } .hub-lights .login i { background: var(--status-error, #C2361A); }
.hub-main { flex: 1; min-height: 0; display: grid; grid-template-columns: 320px 1fr; }
.hub-list { overflow-y: auto; border-right: 1px solid var(--border-subtle); padding: 8px 8px 24px; }
.hub-list h3 { margin: 14px 4px 6px; font-size: calc(12px * var(--fz, 1)); font-weight: 600; text-transform: none; color: var(--text-muted); display: flex; align-items: center; gap: 6px; }
.hub-list h3 button { margin-left: auto; width: auto; flex: none; } .hub-list h3 button + button { margin-left: 4px; }
.hub-imp { padding: 8px 14px; } .hub-imp label { display: flex; gap: 10px; align-items: center; min-height: 44px; border-bottom: 1px solid var(--border-subtle); } .hub-imp label.off { color: var(--text-muted); }
.hub-imp input[type=checkbox] { width: 22px; height: 22px; flex: none; } .hub-imp .t { flex: 1; min-width: 0; overflow-wrap: anywhere; } .hub-imp small { display: block; color: var(--text-muted); }
.hub-bar { position: sticky; bottom: 0; display: flex; gap: 8px; align-items: center; padding: 10px 14px; background: var(--bg-canvas); border-top: 1px solid var(--border-subtle); }
.hub-merge { margin: 8px 14px 0; padding: 10px 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); }
.hub-merge ul { margin: 6px 0; padding-left: 18px; }
.hub-row { display: flex; width: 100%; gap: 10px; align-items: center; min-height: 52px; padding: 6px 8px; border: 0; border-radius: var(--radius-md); background: none; text-align: left; color: inherit; cursor: pointer; }
.hub-row:hover, .hub-row.on { background: var(--bg-subtle); }
.hub-av { flex: none; width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center; background: var(--accent-soft); color: var(--accent-primary); font-weight: 600; }
.hub-row.agent .hub-av { border-radius: var(--radius-md); background: var(--bg-subtle); color: var(--text-secondary); }
.hub-row .nm { flex: 1; min-width: 0; } .hub-row .nm b { display: block; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hub-row .nm small { display: block; color: var(--text-muted); font-size: calc(12px * var(--fz, 1)); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hub-chip { display: inline-block; margin: 2px 4px 0 0; padding: 0 6px; border-radius: 6px; font-size: calc(11px * var(--fz, 1)); line-height: 18px; background: var(--bg-subtle); color: var(--text-secondary); }
.hub-view { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.hub-head { padding: 10px 14px; border-bottom: 1px solid var(--border-subtle); display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; }
.hub-head h3 { margin: 0; font-size: 17px; flex: 1 1 auto; min-width: 0; overflow-wrap: anywhere; }
.hub-feed { flex: 1; overflow-y: auto; padding: 12px 14px 24px; }
.hub-feed, .hub-msg { text-align: left; }
.hub-msg { max-width: 88%; margin: 0 0 8px; padding: 8px 10px; border-radius: var(--radius-md); background: var(--bg-subtle); overflow-wrap: anywhere; }
.hub-msg.me { margin-left: auto; background: var(--accent-soft); }
.hub-msg small { display: flex; gap: 6px; align-items: center; color: var(--text-muted); font-size: calc(12px * var(--fz, 1)); }
.hub-msg small .hub-chip { margin: 0; }
.hub-note { padding: 14px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.hub-sug { margin: 8px 14px 0; padding: 10px 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.hub-chs { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px 14px; }
.hub-chs .hub-chip { display: inline-flex; align-items: center; gap: 4px; min-height: 28px; }
.hub-chs button.x { border: 0; background: none; color: var(--text-muted); cursor: pointer; padding: 0 2px; min-width: 24px; min-height: 28px; }
.hub-add { display: flex; flex-wrap: wrap; gap: 6px; padding: 0 14px 10px; align-items: center; }
.hub-add .btn, .hub-sug .btn { width: auto; flex: none; }
.hub-sug select { width: auto; min-height: 44px; }
.hub-add select, .hub-add input { min-height: 44px; width: auto; flex: 1 1 140px; min-width: 0; box-sizing: border-box; padding: 6px 10px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface); }
.hub-send { border-top: 1px solid var(--border-subtle); padding: 10px 14px; display: grid; gap: 8px; background: var(--bg-canvas); }
.hub-send textarea { width: 100%; box-sizing: border-box; padding: 8px 10px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface); font: inherit; resize: vertical; }
.hub-sendrow { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; } .hub-sendrow select { width: auto; min-height: 44px; flex: 1 1 140px; min-width: 0; } .hub-sendrow .btn { width: auto; flex: none; }
.hub-back { display: none; }
@media (max-width: 700px) {
  .hub-main { grid-template-columns: 1fr; }
  .hub-bg.hub-pick .hub-list, .hub-bg:not(.hub-pick) .hub-view { display: none; }
  .hub-bg.hub-pick .hub-back { display: inline-grid; }
}
`;
document.head.append(css);

const KINDS = [["whatsapp", "WhatsApp"], ["telegram", "Telegram"], ["max", "MAX"], ["mail", "Почта"], ["sms", "SMS"], ["phone", "Телефон"]];
const TITLE = Object.fromEntries(KINDS);
let S = null, sel = null, bg = null, busy = false, gen = 0;   // gen — номер открытой карточки: ответ запоздавшего запроса её не трогает
const hhmm = (ts) => { const d = new Date(ts * 1000), n = new Date(), p = (x) => String(x).padStart(2, "0");
  return d.toDateString() === n.toDateString() ? `${p(d.getHours())}:${p(d.getMinutes())}` : `${p(d.getDate())}.${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`; };
const ini = (s) => (String(s || "?").trim().match(/[\p{L}\p{N}]/u) || ["?"])[0].toUpperCase();
const chip = (svc, t) => `<span class="hub-chip">${esc(t || TITLE[svc] || svc)}</span>`;

export async function init() {                       // кнопка в шапке; выключен модуль (hub = false) — кнопки нет
  if (document.getElementById("hubBtn")) return;
  try { if (!(await api("/api/hub?probe=1")).enabled) return; } catch (e) { return; }
  for (const [id, anchorId] of [["hubBtn", "settingsBtn"], ["hubBtnS", "sSet"]]) {
    const anchor = document.getElementById(anchorId); if (!anchor) continue;
    const b = document.createElement("button"); b.className = "icon"; b.id = id; b.type = "button";
    b.setAttribute("aria-label", LT("hub.title", "Мессенджер")); b.title = LT("hub.title", "Мессенджер"); b.innerHTML = ic("chat");
    anchor.parentElement.insertBefore(b, anchor); b.onclick = open;
  }
}

async function load() {
  try { S = await api("/api/hub"); } catch (e) { toast(LT("hub.title", "Мессенджер") + ": " + e.message, 4500); return false; }
  return !!S?.enabled;
}

const agentRows = () => (typeof sessions !== "undefined" ? sessions : []).filter((s) => s.name).slice(0, 40);

function listHtml() {
  const row = (k, id, name, sub, extra = "") => `<button type="button" class="hub-row ${k}${sel?.id === id ? " on" : ""}" data-sel="${esc(id)}"><span class="hub-av">${esc(ini(name))}</span><span class="nm"><b>${esc(name)}</b><small>${sub}</small></span>${extra}</button>`;
  const people = S.people.map((e) => row("human", e.id, e.name, e.channels.map((c) => chip(c.svc)).join("") || "каналов нет"));
  const agents = agentRows().map((a) => row("agent", "s:" + a.id, a.title || a.name, esc(a.name) + (a.status ? " · " + esc(a.status) : "")));
  const free = S.unlinked.map((c) => row("free", "u:" + c.svc + ":" + c.chat, c.title || c.chat, `${chip(c.svc, c.channel)} ${esc(c.line)}`));
  return `<h3>Люди <button type="button" class="btn ghost sm" data-import>Импорт</button><button type="button" class="btn ghost sm" data-new="human">+ Человек</button></h3>${people.join("") || `<div class="hub-note">Пока никого. Нажмите «+ Человек» или выберите чат ниже.</div>`}
    <h3>Агенты</h3>${agents.join("") || `<div class="hub-note">Окон агентов нет.</div>`}
    ${free.length ? `<h3>Не привязаны · ${free.length}</h3>${free.join("")}` : ""}`;
}

function paint() {
  bg.querySelector(".hub-lights").innerHTML = S.lights.length ? S.lights.map((l) => `<span class="${esc(l.state)}"><i></i>${esc(l.title)} — ${esc(l.text)}</span>`).join("") : `<span>Каналы не подключены</span>`;
  bg.querySelector(".hub-list").innerHTML = listHtml();
}

async function view(id) {
  const g = ++gen;
  sel = { id }; bg.classList.add("hub-pick"); paint();
  const v = bg.querySelector(".hub-view");
  if (id.startsWith("s:")) { const s = agentRows().find((x) => "s:" + x.id === id); close(); if (s && typeof openSession === "function") openSession(s.id); return; }
  if (id.startsWith("u:")) return viewFree(v, id, g);
  const e = S.people.find((x) => x.id === id) || S.agents.find((x) => x.id === id); if (!e) return;
  v.innerHTML = `<div class="hub-head"><button class="icon hub-back" data-back aria-label="К списку">${ic("back")}</button><h3>${esc(e.name)}</h3><button class="btn ghost sm" data-arch="${esc(e.id)}">В архив</button></div>
    ${(S.merge_suggest || []).filter((m) => m.a.id === e.id || m.b.id === e.id).map((m) => { const o = m.a.id === e.id ? m.b : m.a;
      return `<div class="hub-merge" data-mbox="${esc(o.id)}"><span>Похоже, это один человек: «${esc(o.name)}» (то же имя).</span> <button class="btn sm" data-mprev="${esc(e.id)}" data-other="${esc(o.id)}">Объединить…</button></div>`; }).join("")}
    ${(e.merged || []).map((m) => `<div class="hub-merge"><span>Объединён: «${esc(m.name)}». Его каналы — в этой ленте.</span> <button class="btn ghost sm" data-mundo="${esc(m.id)}">Разъединить</button></div>`).join("")}
    <div class="hub-chs">${e.channels.map((c) => `<span class="hub-chip">${esc(TITLE[c.svc] || c.svc)}${c.value ? " · " + esc(c.value) : ""}${c.chat ? " · чат" : ""}${c.from ? " · из «" + esc(c.from) + "»" : ""}<button class="x" data-unlink="${esc(c.id)}" aria-label="Разъединить" title="Разъединить">×</button></span>`).join("") || `<span class="hub-note" style="padding:0">Каналов нет</span>`}</div>
    <div class="hub-add"><select id="hubKind" aria-label="Канал">${KINDS.map(([k, t]) => `<option value="${k}">${t}</option>`).join("")}</select><input id="hubVal" placeholder="+79990000000, @ник или почта" aria-label="Адрес"><button class="btn sm" data-addch="${esc(e.id)}">Добавить канал</button></div>
    <div class="hub-feed" id="hubFeed"><div class="hub-note">Загружаю…</div></div>${composer(e)}`;
  try {
    const f = await api("/api/hub/feed?id=" + encodeURIComponent(id) + "&limit=30");
    if (g !== gen || !bg) return;                        // за это время открыли другого человека — чужую ленту не пишем
    const m = f.messages || [];
    bg.querySelector("#hubFeed").innerHTML = (m.length ? m.map((x) => `<div class="hub-msg${x.mine ? " me" : ""}"><small>${chip(x.svc, x.channel)}${esc(x.mine ? "Вы" : x.from || "")} · ${esc(hhmm(x.ts))}</small><div>${esc(x.text || "")}</div></div>`).join("")
      : `<div class="hub-note">${e.channels.some((c) => c.chat) ? "Сообщений пока нет." : "Переписка появится, когда к человеку привязан чат из списка «Не привязаны»."}</div>`)
      + (f.errors?.length ? `<div class="hub-note">Не открылось: ${f.errors.map((x) => esc(TITLE[x.svc] || x.svc)).join(", ")}</div>` : "") + (meta?.role === "owner" ? "" : `<div class="hub-note">Ответить отсюда пока нельзя — «Входящие» с кнопкой «Да».</div>`);
    bg.querySelector("#hubFeed").scrollTop = 1e6;
  } catch (err) { if (g === gen && bg) bg.querySelector("#hubFeed").innerHTML = `<div class="hub-note">${esc(err.message)}</div>`; }
}

function composer(e) {                                  // ответ текстом: канал и адрес видны до отправки; уходит только по кнопке
  const ways = e.channels.filter((c) => c.chat && !["mail", "pult"].includes(c.svc));
  if (meta?.role !== "owner") return "";                // у участника отправка отсюда — следующим шагом
  if (e.archived || e.merged_into) return `<div class="hub-bar"><span class="hub-note" style="padding:0">Карточка в архиве или объединена — пишите из основной.</span></div>`;
  if (!ways.length) return `<div class="hub-bar"><span class="hub-note" style="padding:0">Чтобы написать отсюда, привяжите чат мессенджера.</span></div>`;
  const label = (c) => `${TITLE[c.svc] || c.svc} · чат …${esc(String(c.chat).slice(-10))}${c.from ? " · из «" + esc(c.from) + "»" : ""}`;
  const opt = (c) => `<option value="${esc(c.id)}" data-svc="${esc(c.svc)}" data-chat="${esc(c.chat)}"${ways.length === 1 ? " selected" : ""}>${label(c)}</option>`;
  return `<div class="hub-send"><div class="hub-sendrow"><label for="hubVia">Куда</label><select id="hubVia" aria-label="Канал отправки">${ways.length > 1 ? `<option value="">— выберите канал —</option>` : ""}${ways.map(opt).join("")}</select></div>
    <textarea id="hubText" rows="2" maxlength="4000" placeholder="Сообщение" aria-label="Сообщение"></textarea>
    <div class="hub-sendrow"><button class="btn" data-send="${esc(e.id)}" disabled>Отправить</button><span class="hub-note" style="padding:0" id="hubSendNote">Уходит сразу после нажатия, от вашего аккаунта.</span></div></div>`;
}

async function viewFree(v, id, g) {
  const [, svc, ...rest] = id.split(":"), chat = rest.join(":"), c = S.unlinked.find((x) => x.svc === svc && x.chat === chat); if (!c) return;
  const sg = S.suggest.filter((x) => x.svc === svc && x.chat === chat);
  v.innerHTML = `<div class="hub-head"><button class="icon hub-back" data-back aria-label="К списку">${ic("back")}</button><h3>${esc(c.title || c.chat)}</h3>${chip(svc, c.channel)}</div>
    ${sg.map((x) => `<div class="hub-sug"><span>Похоже на «${esc(x.name)}» (${esc(x.why)}).</span><button class="btn sm" data-bind="${esc(x.entity)}" data-svc="${esc(svc)}" data-chat="${esc(chat)}">Связать</button></div>`).join("")}
    <div class="hub-sug"><span>Это человек:</span><select id="hubWho" aria-label="Человек">${S.people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select>
      <button class="btn sm" data-bind-sel data-svc="${esc(svc)}" data-chat="${esc(chat)}"${S.people.length ? "" : " disabled"}>Связать</button>
      <button class="btn ghost sm" data-mk data-svc="${esc(svc)}" data-chat="${esc(chat)}" data-name="${esc(c.title || "")}">Новый человек «${esc((c.title || "").slice(0, 24))}»</button></div>
    <div class="hub-feed" id="hubFeed"><div class="hub-note">Загружаю…</div></div>`;
  try {
    const r = await api(`/api/inbox/chat?svc=${encodeURIComponent(svc)}&chat=${encodeURIComponent(chat)}&limit=30`);
    if (g !== gen || !bg) return;
    bg.querySelector("#hubFeed").innerHTML = (r.messages || []).map((y) => `<div class="hub-msg${y.mine ? " me" : ""}"><small>${chip(svc, c.channel)}${esc(y.mine ? "Вы" : y.from || "")} · ${esc(hhmm(y.ts))}</small><div>${esc(y.text || "")}</div></div>`).join("") || `<div class="hub-note">Сообщений нет.</div>`;
    bg.querySelector("#hubFeed").scrollTop = 1e6;
  } catch (err) { if (g === gen && bg) bg.querySelector("#hubFeed").innerHTML = `<div class="hub-note">${esc(err.message)}</div>`; }
}

async function post(path, body, then) {
  if (busy) return; busy = true;
  try { const r = await api(path, body); await load(); paint(); await (then ? then(r) : view(sel.id)); }
  catch (e) { toast(e.message, 5000); }
  finally { busy = false; }
}

function close() { bg?.remove(); bg = null; document.removeEventListener("keydown", esc2); }
const esc2 = (e) => { if (e.key === "Escape" && !document.querySelector(".sheet-bg")) close(); };

export async function open() {
  if (bg) return;
  bg = document.createElement("div"); bg.className = "hub-bg"; bg.setAttribute("role", "dialog"); bg.setAttribute("aria-label", LT("hub.title", "Мессенджер"));
  bg.innerHTML = `<div class="hub-top"><h2>${LT("hub.title", "Мессенджер")}</h2><div class="hub-lights"></div><button class="icon" data-x aria-label="Закрыть">${ic("x")}</button></div>
    <div class="hub-main"><div class="hub-list"><div class="hub-note">Загружаю…</div></div><div class="hub-view"><div class="hub-note">Выберите человека, агента или чат слева.</div></div></div>`;
  document.body.append(bg); document.addEventListener("keydown", esc2);
  bg.addEventListener("click", (e) => {
    const t = e.target;
    if (t.closest("[data-x]")) return close();
    if (t.closest("[data-back]")) { gen++; bg.classList.remove("hub-pick"); sel = null; return paint(); }
    const r = t.closest("[data-sel]"); if (r) return view(r.dataset.sel);
    if (t.closest("[data-import]")) return importView();
    const sd = t.closest("[data-send]"); if (sd) return sendMsg(sd);
    const mp = t.closest("[data-mprev]"); if (mp) return mergePreview(mp.dataset.mprev, mp.dataset.other, mp.closest("[data-mbox]"));
    const mu = t.closest("[data-mundo]"); if (mu) return post("/api/hub/merge", { act: "undo", id: mu.dataset.mundo });
    const n = t.closest("[data-new]"); if (n) return newForm(n.dataset.new);
    const cr = t.closest("[data-create]"); if (cr) { const name = bg.querySelector("#hubName").value.trim(); if (!name) return toast("Впишите имя", 3000); return post("/api/hub/entity", { act: "create", kind: cr.dataset.create, name }, (e2) => view(e2.id)); }
    const a = t.closest("[data-addch]"); if (a) { const v = bg.querySelector("#hubVal").value.trim(); if (!v) return toast("Впишите адрес", 3000); return post("/api/hub/channel", { act: "add", id: a.dataset.addch, svc: bg.querySelector("#hubKind").value, value: v }); }
    const u = t.closest("[data-unlink]"); if (u) return confirmAsk("Разъединить канал? Переписка и история останутся, чат снова станет «не привязан».", () => post("/api/hub/channel", { act: "unlink", cid: u.dataset.unlink }));
    const ar = t.closest("[data-arch]"); if (ar) return post("/api/hub/entity", { act: "archive", id: ar.dataset.arch }, () => { sel = null; bg.classList.remove("hub-pick"); bg.querySelector(".hub-view").innerHTML = `<div class="hub-note">В архиве. Вернуть можно через API (restore).</div>`; });
    const b = t.closest("[data-bind]"); if (b) return post("/api/hub/channel", { act: "add", id: b.dataset.bind, svc: b.dataset.svc, chat: b.dataset.chat, confirmed: true }, () => view(b.dataset.bind));
    const bs = t.closest("[data-bind-sel]"); if (bs) { const id = bg.querySelector("#hubWho").value; return post("/api/hub/channel", { act: "add", id, svc: bs.dataset.svc, chat: bs.dataset.chat, confirmed: true }, () => view(id)); }
    const mk = t.closest("[data-mk]"); if (mk) return post("/api/hub/entity", { act: "create", kind: "human", name: mk.dataset.name || "Без имени" }, (e2) => post("/api/hub/channel", { act: "add", id: e2.id, svc: mk.dataset.svc, chat: mk.dataset.chat, confirmed: true }, () => view(e2.id)));
  });
  bg.addEventListener("input", (e) => { if (e.target.id === "hubText") syncSend(); });
  bg.addEventListener("change", (e) => { if (e.target.id === "hubVia") syncSend(); });
  if (!(await load())) return close();
  paint();
}

let sendOp = null, forceNext = false;                    // номер операции живёт, пока человек не получил точный итог: повтор — та же операция
const opId = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36)).replace(/[^A-Za-z0-9_-]/g, "").padEnd(16, "0");
function syncSend() {
  const b = bg.querySelector("[data-send]"); if (!b) return;
  b.disabled = !(bg.querySelector("#hubText")?.value.trim() && bg.querySelector("#hubVia")?.value);
}

async function watchSend(op, note, entity) {              // итог отправки: ушло / не ушло / исход неизвестен
  for (let i = 0; i < 45 && bg; i++) {
    await new Promise((r) => setTimeout(r, 2000));
    let r; try { r = await api("/api/hub/send/state?op=" + encodeURIComponent(op)); } catch (e) { continue; }
    if (!bg || !note.isConnected) return;
    if (r.state === "sent") { sendOp = null; note.textContent = "Отправлено."; return; }
    if (r.state === "failed") { sendOp = null; note.textContent = "Не ушло — повторите (в «Ждут вашего Да» есть причина)."; return; }
    if (r.state === "unknown") { forceNext = true; note.textContent = "Результат неизвестен: сообщение могло уйти. Проверьте переписку; если не ушло — «Отправить всё равно»."; const b = bg.querySelector("[data-send]"); if (b) { b.textContent = "Отправить всё равно"; b.disabled = false; } return; }
  }
}

async function sendMsg(btn) {                           // нажатие — отправка; текст не уходит иначе
  const via = bg.querySelector("#hubVia"), opt = via.selectedOptions[0], text = bg.querySelector("#hubText").value.trim(), note = bg.querySelector("#hubSendNote");
  if (!text || !via.value || busy) return;
  const key = [btn.dataset.send, via.value, text].join("|");
  if (!sendOp || sendOp.key !== key) sendOp = { key, id: opId() };
  busy = true; btn.disabled = true; note.textContent = "Отправляю…";
  try {
    const r = await api("/api/hub/send", { id: btn.dataset.send, cid: via.value, svc: opt.dataset.svc, chat: opt.dataset.chat, text, op: sendOp.id, ...(forceNext ? { force: true } : {}) });
    forceNext = false; btn.textContent = "Отправить";
    bg.querySelector("#hubText").value = "";
    note.textContent = r.dup ? `Это сообщение уже отправлено или отправляется: ${TITLE[r.svc] || r.svc} · ${r.to}.` : `Отправляется: ${TITLE[r.svc] || r.svc} · ${r.to}…`;
    watchSend(r.op || sendOp.id, note, btn.dataset.send);
  } catch (e) {
    note.textContent = e.message; toast(e.message, 5000);
    if (/Результат неизвестен/.test(e.message)) forceNext = true;       // следующее нажатие — осознанное «всё равно»
    btn.disabled = false;
  } finally { busy = false; syncSend(); }
}

async function mergePreview(into, other, box) {        // предпросмотр: что поменяется, и только потом «Да»
  try {
    const pv = await api("/api/hub/merge", { act: "preview", into, id: other });
    box.innerHTML = `<b>Объединить «${esc(pv.from.name)}» в «${esc(pv.into.name)}»?</b><ul>${pv.moves.map((m) => `<li>${esc(TITLE[m.svc] || m.svc)}${m.value ? " · " + esc(m.value) : ""}${m.chat ? " · чат" : ""} — в общую ленту</li>`).join("") || "<li>каналов у него нет</li>"}</ul>
      <span class="hub-note" style="padding:0">Ничего не удаляется и не переносится: каналы остаются у прежней записи, «Разъединить» вернёт всё как было.</span>
      <div class="acts" style="margin-top:8px"><button class="btn sm" data-mdo>Объединить</button> <button class="btn ghost sm" data-mno>Не надо</button></div>`;
    box.querySelector("[data-mdo]").onclick = () => post("/api/hub/merge", { act: "merge", into, id: other, confirmed: true }, () => view(into));
    box.querySelector("[data-mno]").onclick = () => view(into);
  } catch (e) { toast(e.message, 5000); }
}

async function importView() {                           // импорт галочками: пульт показывает, человек отмечает
  gen++; sel = null; bg.classList.add("hub-pick"); paint();
  const v = bg.querySelector(".hub-view");
  v.innerHTML = `<div class="hub-head"><button class="icon hub-back" data-back aria-label="К списку">${ic("back")}</button><h3>Импорт контактов</h3></div><div class="hub-note">Загружаю…</div>`;
  let d; try { d = await api("/api/hub/import"); } catch (e) { v.querySelector(".hub-note").textContent = e.message; return; }
  const items = d.items || [], ok = (c) => !c.group;
  v.innerHTML = `<div class="hub-head"><button class="icon hub-back" data-back aria-label="К списку">${ic("back")}</button><h3>Импорт контактов</h3><button class="btn ghost sm" data-all>Отметить всех</button></div>
    <div class="hub-feed"><div class="hub-imp">${items.map((c, i) => `<label class="${ok(c) ? "" : "off"}"><input type="checkbox" data-i="${i}"${ok(c) ? "" : " disabled"}><span class="t">${esc(c.title || c.chat)} ${chip(c.svc, c.channel)}<small>${c.group ? "группа — человеком не станет" : c.source === "contacts" ? "из контактов, переписки нет" : esc(c.line || "")}</small></span></label>`).join("") || `<div class="hub-note">Некого импортировать: все чаты уже привязаны.</div>`}</div></div>
    <div class="hub-bar"><button class="btn" data-go disabled>Создать людей</button><span class="hub-note" style="padding:0" data-cnt></span></div>`;
  const boxes = () => [...v.querySelectorAll("input[data-i]:not(:disabled)")], sync = () => { const n = boxes().filter((x) => x.checked).length; v.querySelector("[data-go]").disabled = !n; v.querySelector("[data-cnt]").textContent = n ? `Отмечено: ${n}` : "Отметьте тех, кого нужно завести"; };
  v.addEventListener("change", sync); sync();
  v.querySelector("[data-all]")?.addEventListener("click", () => { boxes().forEach((x) => { x.checked = true; }); sync(); });
  v.querySelector("[data-go]").onclick = () => {
    const pick = boxes().filter((x) => x.checked).map((x) => items[+x.dataset.i]).map((c) => ({ svc: c.svc, chat: c.chat, name: c.title }));
    post("/api/hub/import", { items: pick, confirmed: true }, (r) => { toast(`Создано: ${r.created.length}${r.skipped.length ? ", пропущено: " + r.skipped.length : ""}`, 4000); bg.classList.remove("hub-pick"); bg.querySelector(".hub-view").innerHTML = `<div class="hub-note">Готово. Выберите человека слева.</div>`; });
  };
}

function newForm(kind) {
  gen++; sel = null; bg.classList.add("hub-pick"); paint();
  bg.querySelector(".hub-view").innerHTML = `<div class="hub-head"><button class="icon hub-back" data-back aria-label="К списку">${ic("back")}</button><h3>${kind === "agent" ? "Новый агент" : "Новый человек"}</h3></div>
    <div class="hub-add" style="padding-top:12px"><input id="hubName" maxlength="80" placeholder="Имя" aria-label="Имя"><button class="btn sm" data-create="${esc(kind)}">Создать</button></div>
    <div class="hub-note">Каналы добавите после: адрес вручную или чат из списка «Не привязаны». Человек не становится пользователем пульта.</div>`;
  bg.querySelector("#hubName").focus();
}

function confirmAsk(text, ok) { confirmDanger(text, ok); }
