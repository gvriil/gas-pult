// «Входящие» с колокольчиком (владелец 20.12): новые сообщения почты и мессенджеров одной лентой. Сервер — inbox.py
// (/api/inbox: лента, «прочитано» только в пульте, ответ черновиком — уйдёт после «Да»). Пока — владелец.
// Колокольчик в шапке со счётчиком; лента с фильтром по каналу; вкладка «Пульт» — уведомления пульта.

const css = document.createElement("style");
css.textContent = `
#inboxBtn, #inboxBtnS { position: relative; }
#inboxBtn .bdg, #inboxBtnS .bdg { position: absolute; top: 2px; right: 0; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px; background: var(--accent-primary); color: var(--on-accent);
  font-size: 11px; font-weight: 700; line-height: 16px; text-align: center; }
#inboxBtn .bdg[hidden], #inboxBtnS .bdg[hidden] { display: none; }
.ib-bad { display: flex; gap: 6px; align-items: center; margin: 0 0 8px; color: var(--status-warn, var(--text-secondary)); }
.ib-top { display: flex; gap: 8px; align-items: center; justify-content: space-between; margin: 0 0 8px; }
.ib-bad .btn, .ib-top .btn { flex: none; white-space: nowrap; } .ib-bad .btn { margin-left: auto; }
.ib-chips { display: flex; gap: 6px; overflow-x: auto; margin: 0 0 8px; scrollbar-width: none; } .ib-chips::-webkit-scrollbar { display: none; }
.ib-chips button { flex: none; min-height: 44px; padding: 4px 12px; border-radius: var(--radius-pill); border: 1px solid var(--border-subtle); background: var(--bg-surface); color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.ib-chips button.on { border-color: var(--accent-primary); color: var(--accent-primary); background: var(--accent-soft); }
.ib-row { display: block; width: 100%; text-align: left; padding: 10px 12px; margin: 0 0 6px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); }
.ib-w { position: relative; } .ib-w .ib-row { margin: 0 0 6px; padding-bottom: 54px; }
.ib-mk { position: absolute; right: 10px; bottom: 6px; width: auto; left: auto; min-height: 44px; padding: 0 12px; display: inline-flex; align-items: center; gap: 4px; border-radius: var(--radius-pill); border: 1px solid var(--border-subtle); background: var(--bg-surface); color: var(--accent-primary); font: inherit; font-size: calc(13px * var(--fz, 1)); }
.ib-row.un { border-color: color-mix(in srgb, var(--accent-primary) 45%, var(--border-subtle)); }
.ib-row .h { display: flex; gap: 8px; align-items: baseline; font-size: calc(12px * var(--fz, 1)); color: var(--text-secondary); }
.ib-row .h b { color: var(--text-primary); font-weight: 600; font-size: calc(14px * var(--fz, 1)); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.ib-row .h time { margin-left: auto; flex: none; }
.ib-row .l { margin-top: 2px; color: var(--text-primary); overflow-wrap: anywhere; }
.ib-row .dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--accent-primary); align-self: center; }
.ib-msg { margin: 0 0 8px; padding: 8px 10px; border-radius: var(--radius-md); background: var(--bg-subtle); max-width: 92%; overflow-wrap: anywhere; }
.ib-msg.me { margin-left: auto; background: var(--accent-soft); } .ib-msg small { display: block; color: var(--text-muted); } .ib-msg b { display: block; }
#ibThread { max-height: 40vh; overflow-y: auto; margin: 0 0 10px; }
.ib-empty { padding: 22px 8px; text-align: center; color: var(--text-secondary); }
`;
document.head.append(css);

const tr = (ru, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : ru);
let total = 0, timer = 0;
const btns = () => [...document.querySelectorAll("#inboxBtn, #inboxBtnS")];

export const count = () => total;
export const refresh = () => poll();
function badge() {
  document.dispatchEvent(new CustomEvent("inbox-total", { detail: total }));
  for (const btn of btns()) {
    const b = btn.querySelector(".bdg"); if (!b) continue;
    b.hidden = !total; b.textContent = total > 99 ? "99+" : String(total);
    const n = document.querySelector("#navInbox .nav-n"); if (n) { n.hidden = !total; n.textContent = total > 99 ? "99+" : String(total); }
    btn.setAttribute("aria-label", total ? `${LT("ib.title", "Входящие")}: ${total}` : LT("ib.title", "Входящие"));
  }
}
async function poll() {
  if (document.hidden && timer) return;
  try { total = (await api("/api/inbox?limit=1")).total || 0; } catch (e) { return; }
  badge();
}

export function init() {
  if (btns().length) return;
  for (const [id, anchorId] of [["inboxBtn", "settingsBtn"], ["inboxBtnS", "sSet"]]) {      // полный и простой режим — своя шапка
    const anchor = document.getElementById(anchorId); if (!anchor) continue;
    const btn = document.createElement("button"); btn.className = "icon"; btn.id = id; btn.type = "button";
    btn.setAttribute("aria-label", LT("ib.title", "Входящие")); btn.title = LT("ib.title", "Входящие"); btn.innerHTML = `${ic("bell")}<span class="bdg" hidden></span>`;
    const hubB = document.getElementById(id === "inboxBtn" ? "hubBtn" : "hubBtnS");   // T738: порядок один — Входящие, Мессенджер, Настройки
    anchor.parentElement.insertBefore(btn, hubB?.parentElement === anchor.parentElement ? hubB : anchor); btn.onclick = open;
  }
  navRow();
  poll(); timer = setInterval(poll, 60000);
}
// T682: «Входящие» — постоянная строка левой колонки рядом с «Задачи» (раньше — только колокольчик в шапке)
function navRow() {
  const pins = document.getElementById("navPins"); if (!pins || document.getElementById("navInbox")) return;
  const b = document.createElement("button"); b.className = "nav-new nav-pin"; b.id = "navInbox"; b.type = "button";
  b.innerHTML = `${ic("bell")}<span class="lbl">${LT("ib.title", "Входящие")}</span><b class="nav-n" hidden></b>`;
  b.onclick = () => { if (typeof navOpen === "function") navOpen(false); open(); };
  const hb = document.getElementById("navHub");   // T748: «Входящие» — перед «Мессенджером», как в шапке
  if (hb?.parentElement === pins) pins.insertBefore(b, hb); else pins.append(b);
}

const hhmm = (ts) => { const d = new Date(ts * 1000), now = new Date(); const p = (n) => String(n).padStart(2, "0");
  return d.toDateString() === now.toDateString() ? `${p(d.getHours())}:${p(d.getMinutes())}` : `${p(d.getDate())}.${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`; };

// «К списку задач» из карточки, открытой из «Входящих», ведёт обратно во «Входящие», а не в общий список задач (T519)
const toInbox = () => { document.querySelectorAll(".sheet-bg").forEach((x) => x.remove()); part("inbox").then((m) => m.open()); };

export async function open() {
  const cc = await part("connectcard");
  const hum = (e) => (e?.net || e?.name === "TimeoutError" ? errText(e) : cc.human(e.message));   // T793: обрыв связи — «Нет связи…», не сырой текст
  let tab = "msg", ch = "", data = { items: [], channels: [], total: 0, counts: {} }, pult = { items: [] }, dig = null;
  const bg = sSheet(hv("int.messengers"), tr("Входящие", "Inbox"), `<div id="ibBox"><div class="ib-empty">${tr("Загружаю…", "Loading…")}</div></div>`, () => {}, tr("Свернуть", "Minimize"));
  const box = bg.querySelector("#ibBox");
  const mk = PERS();            // T574: «В задачу» прямо в строке — 2 нажатия вместо 4; у участника и админа — в личный список (T550)
  const row = (x) => `<div class="ib-w"><button type="button" class="ib-row${x.unread ? " un" : ""}" data-id="${esc(x.id)}"><div class="h">${x.unread ? '<span class="dot"></span>' : ""}<b>${esc(x.from || x.channel || "")}</b><span>${esc(x.channel || "")}</span><time>${esc(hhmm(x.ts))}</time></div><div class="l">${esc(x.line || "")}</div></button>${mk ? `<button type="button" class="ib-mk" data-mk="${esc(x.id)}">${ic("plus")}${tr("В задачу", "To task")}</button>` : ""}</div>`;
  let replies = [];
  const loadReplies = async () => { if (!MINE) return; try { replies = (await api("/api/inbox/replies")).items.filter((r) => r.state === "wait" || r.state === "failed"); paint(); } catch (e) { /* список — не главное */ } };
  const MINE = ["member", "admin"].includes(meta?.role);
  const draftsHtml = () => replies.length ? `<div class="ib-drafts"><b>${tr("Ждут вашего «Да»", "Waiting for your “Yes”")}</b>${replies.map((r) => `<div class="ib-row"><div class="l"><b>${esc(r.to.join(", "))}</b> · ${esc(r.subject)}</div><div class="l">${esc(r.text)}</div>${r.error ? `<div class="l">${esc(r.error)}</div>` : ""}<button type="button" class="btn cc-main sm" data-ryes="${esc(r.id)}">${tr("Да, отправить", "Yes, send")}</button> <button type="button" class="btn ghost sm" data-rno="${esc(r.id)}">${tr("Нет", "No")}</button></div>`).join("")}</div>` : "";
  const paint = () => {
    const chips = [["", tr("Все", "All"), data.total], ...data.channels.filter((c) => c.n).map((c) => [c.id, c.title, c.n])];
    box.innerHTML = `<div class="sseg ib-tabs" role="tablist" style="margin:0 0 10px"><button role="tab" aria-selected="${tab === "msg"}" class="${tab === "msg" ? "on" : ""}" data-tab="msg">${tr("Сообщения", "Messages")}${data.total ? " · " + data.total : ""}</button><button role="tab" aria-selected="${tab === "pult"}" class="${tab === "pult" ? "on" : ""}" data-tab="pult">${tr("Пульт", "Panel")}</button><button role="tab" aria-selected="${tab === "dig"}" class="${tab === "dig" ? "on" : ""}" data-tab="dig">${tr("Черновики", "Drafts")}${dig?.items?.length ? " · " + dig.items.length : ""}</button></div>`
      + (tab === "msg" ? draftsHtml() + `<div class="ib-chips">${chips.map(([id, t, n]) => `<button type="button" data-ch="${esc(id)}" class="${ch === id ? "on" : ""}">${esc(t)}${n ? " · " + n : ""}</button>`).join("")}</div>
        <div class="ib-top"><small class="note" style="margin:0">${tr("Прочитано — только в пульте, в самом сервисе отметки нет.", "Read only in the panel; the service itself is not marked.")}</small>${data.total ? `<button type="button" class="btn ghost sm" data-readall>${ic("check")}${tr("Прочитано", "Mark read")}${ch ? tr(" — канал", " — channel") : tr(" — всё", " — all")}</button>` : ""}</div>
        ${(data.problems || []).map((x) => x.login ? `<p class="note ib-bad">${ic("key")} <span>${esc(x.title)}: ${tr("вход слетел, новых сообщений нет.", "signed out, no new messages.")}</span>${CHAN() ? `<button type="button" class="btn sm" data-relogin="${esc(x.svc)}">${tr("Войти заново", "Sign in again")}</button>` : ""}</p>` : `<p class="note ib-bad">${ic("warn")} ${esc(x.title)} ${tr("не отвечает — показаны остальные каналы. Откройте позже.", "is not responding — other channels are shown. Try again later.")}</p>`).join("")}
        ${data.items.length ? data.items.map(row).join("") : `<div class="ib-empty">${data.connected === 0 ? tr("Каналы не подключены. Подключите почту или мессенджер — сообщения появятся здесь.", "No channels connected. Connect mail or a messenger — messages will appear here.") : tr("Новых сообщений нет. Письма и сообщения из подключённых каналов появятся здесь.", "No new messages. Mail and messages from connected channels will appear here.")}<br><button type="button" class="btn ghost" data-ibconn>${tr("Подключить канал", "Connect a channel")}</button></div>`}`
        : tab === "dig" ? `<div id="ibDig"></div>` : (pult.items.length ? pult.items.map((x) => `<div class="ib-row"><div class="h"><b>${esc(x.title || tr("Пульт", "Panel"))}</b><time>${esc(hhmm(x.ts))}</time></div><div class="l">${esc(x.line || "")}</div></div>`).join("") : `<div class="ib-empty">${tr("Уведомлений пульта нет.", "No panel notifications.")}</div>`));
    if (tab === "dig") part("digests").then((m) => m.mount(box.querySelector("#ibDig"), dig, { human: cc.human, changed: (d) => { dig = d; paint(); } }));
  };
  const load = async () => {
    try {
      if (tab === "pult") pult = await api("/api/inbox?tab=pult");
      else if (tab === "dig") dig = await api("/api/digests");
      else { data = await api("/api/inbox?limit=50" + (ch ? "&channel=" + encodeURIComponent(ch) : "")); total = data.total || 0; badge(); }
      paint();
    } catch (e) {                                   // T441: обрыв связи — это не «сообщений нет»: причина и «Повторить»
      box.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(hum(e))}</span></div><button type="button" class="btn ghost" id="ibRetry" style="margin-top:10px">${tr("Повторить", "Retry")}</button>`;
      box.querySelector("#ibRetry").onclick = () => { box.innerHTML = `<div class="ib-empty">${tr("Загружаю…", "Loading…")}</div>`; load(); };
    }
  };
  const OWN = meta?.role === "owner";   // задача — у владельца; ответ — владельцу и (на письма, со своего ящика) участнику и админу
  const confirmReply = (sh, d) => {                // участник: письмо уйдёт с его ящика только после его «Да»
    const f = sh.querySelector("#ibText")?.closest(".field"); if (f) f.hidden = true; sh.querySelector("#ibSend")?.remove();
    sh.querySelector("#ibOut").innerHTML = `<div class="ib-conf"><p class="note">${(d.svc || "mail") === "mail" ? tr("Письмо уйдёт с вашей почты", "The email goes from your mailbox") : tr("Сообщение уйдёт от вашего имени", "The message goes from your account")} ${esc(d.box || "")} → ${esc((d.to || []).join(", "))}</p>
      <p class="note"><b>${esc(d.subject || "")}</b></p><blockquote style="margin:0 0 10px;white-space:pre-wrap">${esc(d.text || "")}</blockquote>
      <button class="btn cc-main" id="ibYes" type="button">${tr("Да, отправить", "Yes, send")}</button> <button class="btn ghost" id="ibNo" type="button">${tr("Нет", "No")}</button><div id="ibErr"></div></div>`;
    sh.querySelector("#ibNo").onclick = () => busy(sh.querySelector("#ibNo"), "…", async () => { await api("/api/inbox/reply/no", { id: d.id }).catch(() => {}); sh.remove(); loadReplies(); });
    sh.querySelector("#ibYes").onclick = () => busy(sh.querySelector("#ibYes"), tr("Отправляю…", "Sending…"), () => yesReply(d.id, sh.querySelector("#ibErr"), () => sh.remove()));
  };
  const yesReply = async (id, errBox, done) => {
    try {
      const r = await api("/api/inbox/reply/yes", { id });
      if (r.state === "failed" || r.ok === false) throw new Error(r.error || tr("не ушло", "not sent"));
      toast(r.again ? tr("Уже отправлено", "Already sent") : tr("Отправлено", "Sent"), 4000); done?.(); loadReplies();
    } catch (err) {
      if (errBox) errBox.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(sendErr(err, tr("Не отправилось", "Not sent")) + " " + tr("Текст сохранён — нажмите «Да» ещё раз.", "The text is saved — press “Yes” again."))}</span></div>`;
      else toast(hum(err), 5000);
      loadReplies();
    }
  };
  const card = (x) => {
  const MEM = MINE && (x.svc === "mail" || !!meta?.space), CAN = x.reply && (OWN || MEM);
    const sh = sSheet(hv("int.messengers"), x.from || x.channel || tr("Сообщение", "Message"), `<p class="note">${esc(x.channel || "")} · ${esc(hhmm(x.ts))}${x.addr ? " · " + esc(x.addr) : ""}</p><div id="ibThread"><p>${esc(x.line)}</p></div>
      ${CAN ? `<div class="field"><textarea id="ibText" rows="4" maxlength="2000" placeholder="${MEM ? (x.svc === "mail" ? tr("Ответ — уйдёт с вашей почты после вашего «Да»", "Reply — sent from your mailbox after you press “Yes”") : tr("Ответ — уйдёт после вашего «Да»", "Reply — sent after you press “Yes”")) : tr("Ответ — уйдёт после вашего «Да»", "Reply — sent after you press “Yes”")}" aria-label="${tr("Ответ", "Reply")}"></textarea></div>
        <button class="btn cc-main" id="ibSend" type="button">${tr("Подготовить ответ", "Prepare reply")}</button>` : `<p class="note">${tr("Ответить отсюда нельзя — только прочитать.", "You cannot reply from here — read only.")}</p>`}
      ${PERS() ? `<button class="btn ghost" id="ibTask" type="button">${ic("plus")}${tr("Сделать задачей", "Make a task")}</button>` : ""}
      <button class="btn ghost" id="ibRead" type="button">${ic("check")}${tr("Прочитано", "Mark read")}</button><div id="ibOut"></div>`, () => {}, tr("Закрыть", "Close"));
    if (x.chat) api(`/api/inbox/chat?svc=${encodeURIComponent(x.svc)}&chat=${encodeURIComponent(x.chat)}&limit=30`).then((r) => {       // переписка (#1049)
      const m = r.messages || []; if (!m.length) return;
      sh.querySelector("#ibThread").innerHTML = m.map((y) => `<div class="ib-msg${y.mine ? " me" : ""}"><small>${esc(y.mine ? tr("Вы", "You") : y.from || "")} · ${esc(hhmm(y.ts))}</small>${y.subject ? `<b>${esc(y.subject)}</b>` : ""}<div>${esc(y.text || "")}</div></div>`).join("");
      sh.querySelector("#ibThread").scrollTop = 1e6;
    }).catch(() => { /* адрес переписки ещё не выложен — остаётся первая строка */ });
    if (PERS()) sh.querySelector("#ibTask").onclick = () => busy(sh.querySelector("#ibTask"), "…", async () => {      // T378: одно нажатие — задача ядра задач
      try {
        const t = await api("/api/inbox/task", { id: x.id });
        // T505: человек остаётся в карточке сообщения; «Открыть задачу» — одно нажатие вместо 5–6 через список
        sh.querySelector("#ibOut").innerHTML = `<div class="result ok">${ic("check")}<span>${t.dup ? tr("Задача уже есть.", "The task already exists.") : tr("Задача создана.", "Task created.")}</span></div>
          <button class="btn cc-main" id="ibOpenTask" type="button">${tr("Открыть задачу", "Open the task")}</button>`;
        sh.querySelector("#ibTask").hidden = true;
        sh.querySelector("#ibOpenTask").onclick = async () => {
          try { await part("tasks"); await tasksLoad(); sh.remove(); box.closest(".sheet-bg")?.remove(); taskSheet(t, toInbox); }
          catch (e3) { toast(tr("Не открылось — «Задачи» в шапке", "Could not open — use Tasks in the header"), 4000); }
        };
      } catch (err) { sh.querySelector("#ibOut").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(hum(err))}</span></div>`; }
    });
    sh.querySelector("#ibRead").onclick = () => busy(sh.querySelector("#ibRead"), "…", async () => { await api("/api/inbox/read", { ids: [x.id] }); sh.remove(); load(); });
    sh.querySelector("#ibSend")?.addEventListener("click", (e) => busy(e.currentTarget, tr("Готовлю…", "Preparing…"), async () => {
      const text = sh.querySelector("#ibText").value.trim(); if (!text) return toast(tr("Напишите ответ", "Write a reply"), 3000);
      try {
        if (MEM) return confirmReply(sh, await api("/api/inbox/reply", { id: x.id, text }));   // черновик у вас; «Да» — здесь же
        await api("/api/inbox/reply", { id: x.id, text }); sh.remove(); box.closest(".sheet-bg")?.remove();   // закрыть и карточку, и «Входящие»: человек сразу видит «Да»
        try { localStorage.setItem("gp.fold.yes", "0"); } catch (e2) { /* без памяти */ }
        toast(LT("ib.ready", "Ответ готов. Нажмите «Да» в блоке «Ждут вашего Да» — и он уйдёт"), 5000);
        if (typeof fullYesLoad === "function") fullYesLoad(true); if (typeof sYesLoad === "function") sYesLoad();
      }
      catch (err) { sh.querySelector("#ibOut").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(hum(err))}</span></div>`; }
    }));
  };
  box.addEventListener("click", (e) => {
    if (e.target.closest("[data-ibconn]")) { bg.remove(); return typeof go === "function" && go("go:integrations"); }   // T486: пусто — куда идти дальше
    const ry = e.target.closest("[data-ryes]"); if (ry) return busy(ry, tr("Отправляю…", "Sending…"), () => yesReply(ry.dataset.ryes, null, null));
    const rn = e.target.closest("[data-rno]"); if (rn) return busy(rn, "…", () => api("/api/inbox/reply/no", { id: rn.dataset.rno }).then(loadReplies).catch((er) => toast(cc.human(er.message), 4000)));
    const rl = e.target.closest("[data-relogin]"); if (rl) return busy(rl, "…", async () => { try { await (await part("messengers")).relogin(rl.dataset.relogin); } catch (er) { toast(cc.human(er.message), 4000); } });
    const t = e.target.closest("[data-tab]"); if (t) { tab = t.dataset.tab; return load(); }
    const c = e.target.closest("[data-ch]"); if (c) { ch = c.dataset.ch; return load(); }
    if (e.target.closest("[data-readall]")) return api("/api/inbox/read", ch ? { svc: ch } : { all: true }).then(load).catch((err) => toast(hum(err), 4000));
    const mkb = e.target.closest("[data-mk]");
    if (mkb) return busy(mkb, "…", async () => {                      // T574: задача из строки одним нажатием, «Открыть задачу» — вторым
      try {
        const t = await api("/api/inbox/task", { id: mkb.dataset.mk });
        mkb.textContent = tr("Открыть задачу", "Open the task"); mkb.removeAttribute("data-mk");
        mkb.onclick = async () => { try { await part("tasks"); await tasksLoad(); bg.remove(); taskSheet(t, toInbox); } catch (e3) { toast(tr("Не открылось — «Задачи» в шапке", "Could not open — use Tasks in the header"), 4000); } };
        toast(t.dup ? tr("Задача уже есть", "The task already exists") : tr("Задача создана", "Task created"), 2500);
      } catch (err) { toast(hum(err), 4000); }
    });
    const r = e.target.closest(".ib-row[data-id]"); if (r) { const x = data.items.find((i) => i.id === r.dataset.id); if (x) card(x); }
  });
  load(); loadReplies();
  api("/api/digests").then((d) => { dig = d; if (tab !== "dig") paint(); }).catch(() => { /* счётчик на вкладке — не главное */ });
}
