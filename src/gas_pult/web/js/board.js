// Экран «Штаб» (поручение владельца 29.11; основа — obeya Toyota и недельный обзор): одна страница руководителя
// крупным шрифтом — приоритеты недели, «Решить сегодня», партнёры и сделки, карта исследований, «Входящие» и
// «Что зависло». Данные — /api/board (board.py): доска штаба (md), задачи пульта, поручения track — только чтение.
// В каждой строке — «Чат» и «Править». Задачи и решения правятся сразу (лист задачи, карточка решения). Строки доски и
// поручений пульт не пишет (писатель один — штаб): «Править» отправляет текст правки в чат штаба.
// Часть по требованию (#191): грузит ядро через part("board").

const css = document.createElement("style");
css.textContent = `
body:has(.bd-bg) .notices { z-index: 61; }
.bd-bg { position: fixed; inset: 0; z-index: 60; background: var(--bg-canvas); overflow-y: auto; overscroll-behavior: contain; }
.bd { max-width: 1180px; margin: 0 auto; padding: 8px 16px calc(32px + env(safe-area-inset-bottom)); color: var(--text-primary);
  font-size: calc(16px * var(--fz, 1)); line-height: 1.45; }
.bd .bh { display: flex; align-items: center; gap: 6px; }
.bd .bh h2 { flex: 1; margin: 0; font-size: calc(22px * var(--fz, 1)); }
.bd .bh small { display: block; font-size: calc(13px * var(--fz, 1)); font-weight: 400; color: var(--text-muted); }
.bd .cols { display: grid; gap: 0 32px; }
@media (min-width: 900px) { .bd .cols { grid-template-columns: 1fr 1fr; } .bd .prs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0 12px; } .bd .pr { display: flex; flex-direction: column; } .bd .pr > p:last-child { margin-top: auto; padding-top: 6px; } }
.bd section { margin-top: 20px; min-width: 0; }
.bd h3 { display: flex; align-items: baseline; gap: 8px; margin: 0 0 8px; font-size: calc(18px * var(--fz, 1)); }
.bd h3 .n { font-weight: 400; color: var(--text-muted); font-size: calc(15px * var(--fz, 1)); }
.bd .pr { border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); padding: 12px 14px; margin-bottom: 8px; }
.bd .pr .t { font-size: calc(18px * var(--fz, 1)); font-weight: 600; line-height: 1.35; }
.bd .pr .t b { color: var(--accent-primary); margin-right: 6px; }
.bd .pr p { margin: 6px 0 0; } .bd .lb { color: var(--text-secondary); font-weight: 600; }
.bd .pause { margin: 4px 0 0; color: var(--text-muted); font-size: calc(14px * var(--fz, 1)); }
.bd ul { list-style: none; margin: 0; padding: 0; }
.bd li { display: flex; align-items: flex-start; gap: 10px; padding: 8px 0; border-bottom: 1px solid var(--border-subtle); }
.bd li:last-child { border-bottom: 0; }
.bd li .tx { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.bd li .tx .m { display: block; font-size: calc(14px * var(--fz, 1)); color: var(--text-muted); }
.bd li .who { font-weight: 600; }
.bd .warn { color: var(--status-approval); } .bd .bad { color: var(--status-danger); }
.bd .acts { flex: none; display: flex; gap: 4px; }
.bd .acts button { width: auto; min-height: 40px; margin: 0; padding: 0 12px; }
@media (max-width: 600px) { .bd li { flex-wrap: wrap; row-gap: 6px; } .bd li .acts { width: 100%; justify-content: flex-end; } }
.bd a { color: var(--accent-primary); }
.bd .empty { color: var(--text-muted); padding: 6px 0; }
.bd .src { margin: 2px 0 0; color: var(--text-muted); font-size: calc(13px * var(--fz, 1)); }`;
document.head.append(css);

let D = null;
const close = () => document.querySelector(".bd-bg")?.remove();
const shtab = () => (sessions || []).find((s) => /^shtap/i.test(s.wname || ""));   // окно штаба — по имени (19.11)
const day = (ts) => (ts ? new Date(ts * 1000).toLocaleString("ru", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "");

const btn = (a, label, data) => `<button class="btn ghost" type="button" data-a="${a}" data-k="${esc(data)}">${label}</button>`;
const acts = (key, chat = true, label = "Править") => `<span class="acts">${chat ? btn("chat", "Чат", key) : ""}${btn("edit", label, key)}</span>`;

function view(bg) {
  const d = D, rows = {};                              // ключ строки → что делать по «Чат» и «Править»
  const put = (k, r) => { rows[k] = r; return k; };
  const doc = d.src ? `доска штаба «${esc(d.name)}», обновлена ${day(d.at)}` : esc(d.why || "доски нет");
  const pr = (d.priorities || []).map((p, i) => `<div class="pr"><div class="t"><b>${esc(p.n)}</b>${esc(p.title)}</div>
      ${p.why ? `<p><span class="lb">Почему сейчас:</span> ${esc(p.why)}</p>` : ""}
      ${p.next ? `<p><span class="lb">Ближайший шаг:</span> ${esc(p.next)}</p>` : ""}
      <p>${acts(put("p" + i, { doc: `приоритет ${p.n}`, text: p.title }))}</p></div>`).join("");
  const dec = d.decisions || { n: 0, top: [] };
  const decs = dec.top.map((t) => `<li><div class="tx">${esc(t.title)}</div>${acts(put("d" + t.id, { task: t.id }), false, "Открыть")}</li>`).join("");
  const parts = (d.partners || []).map((p, i) => `<li><div class="tx"><span class="who">${esc(p.who)}</span> — ${esc(p.what)}
      <span class="m">${p.next ? "Следующий шаг: " + esc(p.next) + " · " : ""}${p.due ? "до " + esc(p.due) : '<span class="warn">нет даты</span>'}${p.src === "track" ? " · поручение штаба" : ""}</span></div>
      ${acts(put("pt" + i, p.src === "task" ? { task: p.id, chat: p.chat } : { track: p.id, text: p.what }), p.src !== "task" || !!p.chat)}</li>`).join("");
  const res = (d.research || []).map((r, i) => `<li><div class="tx">${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.topic)}</a>` : `<b>${esc(r.topic)}</b>`}
      <span class="m">${esc(r.found)}</span>${(r.more || []).length ? `<span class="m">Ещё: ${r.more.map((u, j) => `<a href="${esc(u)}" target="_blank" rel="noopener">документ ${j + 2}</a>`).join(" · ")}</span>` : ""}${!r.url && r.doc ? `<span class="m">Диск: ${esc(r.doc)}</span>` : ""}</div>
      ${acts(put("r" + i, { doc: "исследование «" + r.topic + "»", text: r.found }), false)}</li>`).join("");
  const inb = (d.inbox || []).map((x, i) => `<li><div class="tx"><b>${esc(x.n)}</b> ${esc(x.said)}
      <span class="m">${esc(x.state)}${x.where ? " · " + esc(x.where) : ""}</span></div>${acts(put("i" + i, { doc: "входящее " + x.n, text: x.said }))}</li>`).join("");
  const stale = (d.stale || []).map((x, i) => `<li><div class="tx">${esc(x.what)}
      <span class="m ${x.no_due ? "warn" : "bad"}">${x.no_due ? "обязательство без даты" : `без движения ${x.days} дн.` + (x.by_created ? " (по дате создания)" : "")}${x.src === "track" ? " · поручение штаба" : ""}</span></div>
      ${acts(put("s" + i, x.src === "task" ? { task: x.id, chat: x.chat } : { track: x.id, text: x.what }), x.src !== "task" || !!x.chat)}</li>`).join("");
  const sec = (title, n, body, empty) => `<section><h3>${title}${n !== "" ? `<span class="n">${n}</span>` : ""}</h3>${body || `<div class="empty">${empty}</div>`}</section>`;
  bg.innerHTML = `<div class="bd"><div class="bh"><h2>Штаб<small>${doc}</small></h2>
      <button class="icon" data-x aria-label="Закрыть «Штаб»">${ic("x")}</button></div>
    ${sec("Приоритеты недели", "", (pr && `<div class="prs">${pr}</div>`) + (d.pause ? `<p class="pause">${esc(d.pause)}</p>` : ""), "Приоритетов на доске нет.")}
    <div class="cols"><div>
      ${sec("Решить сегодня", dec.n, decs ? `<ul>${decs}</ul>` + (dec.n > dec.top.length ? `<p class="src"><a href="#" data-a="tasks">Все решения — ${dec.n}</a></p>` : "") : "", "Решений не ждёт.")}
      ${sec("Партнёры и сделки", (d.partners || []).length, parts && `<ul>${parts}</ul>`, "Нет. У задачи заполните «с кем», у поручения — «кому».")}
      ${sec("Входящие", (d.inbox || []).length, inb && `<ul>${inb}</ul>`, "Пусто.")}
    </div><div>
      ${sec("Что зависло", d.stale_n || 0, stale && `<ul>${stale}</ul>` + (d.stale_n > (d.stale || []).length ? `<p class="src">Показаны ${(d.stale || []).length} самых старых.</p>` : ""), "Ничего не зависло.")}
      ${sec("Исследования", (d.research || []).length, res && `<ul>${res}</ul>`, "Карты исследований на доске нет.")}
    </div></div>
    <p class="src">Только чтение: доска штаба, задачи и поручения. «Без движения» — с ${esc(d.updated_since || "даты выкладки")}; у старых задач — по дате создания.</p></div>`;
  bg._rows = rows;
}

async function edit(r) {
  if (r.task) {                                        // задача или решение — сразу в их лист (карточка решения — своя)
    await part("tasks");
    const t = (await tasksLoad()).find((x) => x.id === r.task);
    return t ? (close(), taskSheet(t)) : toast("Задачи уже нет", 3500);
  }
  const s = shtab();                                   // доска и поручения — пишет штаб: правка уходит ему текстом
  if (!s) return toast("Окно штаба не найдено — правку отправить некому", 4500);
  await part("tasks");
  textSheet("Что поправить?", "", "Уйдёт в чат штаба: " + (r.doc || "поручение " + r.track), (txt) =>
    api("/api/send", { w: s.id, text: `[правка с экрана «Штаб»] ${r.doc || "поручение " + r.track} («${r.text}»): ${txt}` })
      .then(() => toast("Правка отправлена штабу"), (e) => toast("Не отправлено: " + e.message, 5000)));
}

function chat(r) {
  const w = r.chat || shtab()?.id;
  if (!w) return toast("Чата нет", 3000);
  close(); openSession(w);
}

export async function open() {
  close();
  const bg = document.createElement("div"); bg.className = "bd-bg"; bg.setAttribute("role", "dialog"); bg.setAttribute("aria-label", "Штаб");
  bg.innerHTML = `<div class="bd"><div class="bh"><h2>Штаб</h2><button class="icon" data-x aria-label="Закрыть «Штаб»">${ic("x")}</button></div><div class="empty">Собираю…</div></div>`;
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  bg.addEventListener("click", (e) => {
    if (e.target.closest("[data-x]")) return close();
    const b = e.target.closest("[data-a]"); if (!b) return;
    if (b.dataset.a === "tasks") { e.preventDefault(); close(); return part("tasks").then(() => tasksOpen()); }
    const r = bg._rows?.[b.dataset.k]; if (!r) return;
    return b.dataset.a === "chat" ? chat(r) : edit(r);
  });
  document.body.append(bg);
  try { D = await api("/api/board"); } catch (e) { close(); return toast("Штаб: " + e.message, 4500); }
  if (bg.isConnected) view(bg);
}
