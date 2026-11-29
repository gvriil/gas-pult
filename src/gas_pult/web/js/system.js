// Экран «Система» (решение владельца 0012, п. 5.4): живой список агентов — кто, над чем, сколько, ждёт ли вас,
// застрял ли. Вверху счётчики. Данные — список сессий панели (/api/sessions, опрос ядра): экран окна и хвост журнала.
// «Работает» — только если журнал или экран менялись за последние 2 минуты; занят дольше без изменений — «нет движения».
// Событий Claude Code (хуки) здесь нет: это отдельное «да» владельца — поэтому на экране честная пометка об источнике.
// Часть по требованию (#191): грузит ядро через part("system").

export const LIVE = 120;                      // с: «работает» — только при изменении журнала или экрана за 2 минуты

// Статус агента по полям сессии. Порядок важен: что требует внимания — выше.
export const KINDS = [
  ["ask", "Ждёт вас", "var(--status-approval)"],
  ["err", "Ошибка", "var(--status-danger)"],
  ["stall", "Нет движения", "var(--status-danger)"],
  ["run", "Работает", "var(--status-running)"],
  ["ext", "Ждёт внешнего", "var(--status-idle)"],
  ["free", "Свободен", "var(--status-success)"],
  ["sleep", "Спит", "var(--text-muted)"],
  ["off", "Остановлен", "var(--text-muted)"],
];
const ORDER = Object.fromEntries(KINDS.map(([k], i) => [k, i]));
const LABEL = Object.fromEntries(KINDS.map(([k, l]) => [k, l]));
const COLOR = Object.fromEntries(KINDS.map(([k, , c]) => [k, c]));

export function kindOf(s, now) {
  if (s.status === "stopped") return "off";
  if (s.sleep || s.status === "sleep") return "sleep";
  if (s.status === "dialog") return "ask";
  if (s.no_balance) return "err";
  if (s.retry_at || s.cost_paused) return "ext";
  if (s.status === "busy") return s.changed && now - s.changed <= LIVE ? "run" : "stall";
  return "free";
}

function why(s, k, now) {                       // одна строка: что сейчас и сколько
  const since = s.changed ? agoText(s.changed, now) : "";
  if (k === "ask") return "вопрос или выбор на экране" + (since ? " · " + since : "");
  if (k === "err") return "у поставщика модели закончились деньги";
  if (k === "ext" && s.retry_at) return "лимит подписки, повтор в " + new Date(s.retry_at * 1000).toTimeString().slice(0, 5);
  if (k === "ext") return "на паузе по расходу";
  if (k === "stall") return "занят, но без изменений " + (since || "давно") + " — откройте экран";
  if (k === "run") return "изменения " + (since || "только что");
  if (k === "free") return since ? "последнее изменение " + since : "свободен";
  if (k === "sleep") return "первое сообщение разбудит";
  return "агент завершён";
}

const css = document.createElement("style");
css.textContent = `
body:has(.sys-bg) .notices { z-index: 61; }
.sys-bg { position: fixed; inset: 0; z-index: 60; background: var(--bg-canvas); overflow-y: auto; overscroll-behavior: contain; }
.sys { max-width: 780px; margin: 0 auto; padding: 8px 16px calc(32px + env(safe-area-inset-bottom)); color: var(--text-primary); }
.sys .bh { display: flex; align-items: center; gap: 6px; }
.sys .bh h2 { flex: 1; margin: 0; font-size: calc(20px * var(--fz, 1)); }
.sys .src { margin: 2px 0 10px; font-size: calc(13px * var(--fz, 1)); color: var(--text-muted); }
.sys .cnt { display: flex; flex-wrap: wrap; gap: 8px; margin: 6px 0 14px; }
.sys .cnt button { display: flex; align-items: baseline; gap: 6px; min-height: 44px; padding: 6px 12px; border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md); background: var(--bg-surface); color: var(--text-primary); font: inherit; cursor: pointer; }
.sys .cnt button[aria-pressed="true"] { border-color: var(--accent-primary); }
.sys .cnt b { font-size: calc(22px * var(--fz, 1)); font-variant-numeric: tabular-nums; }
.sys .cnt span { font-size: calc(14px * var(--fz, 1)); color: var(--text-secondary); }
.sys ul { list-style: none; margin: 0; padding: 0; }
.sys li { display: flex; align-items: center; gap: 10px; min-height: 56px; padding: 6px 0; border-bottom: 1px solid var(--border-subtle); }
.sys li:last-child { border-bottom: 0; }
.sys .dot { flex: none; width: 10px; height: 10px; border-radius: 50%; }
.sys .tx { flex: 1; min-width: 0; }
.sys .nm { font-size: calc(16px * var(--fz, 1)); font-weight: 600; line-height: 22px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.sys .nm small { font-weight: 400; color: var(--text-muted); margin-left: 6px; }
.sys .st { font-size: calc(14px * var(--fz, 1)); line-height: 20px; }
.sys .pv { font-size: calc(13px * var(--fz, 1)); line-height: 18px; color: var(--text-muted); overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.sys .go { flex: none; width: auto; min-height: 40px; padding: 0 14px; }
.sys .empty { padding: 24px 0; color: var(--text-muted); }`;
document.head.append(css);

let filter = "", timer = 0;
function close() { clearInterval(timer); document.querySelector(".sys-bg")?.remove(); }

function view(bg) {
  const now = nowSec();
  const rows = (sessions || []).map((s) => ({ s, k: kindOf(s, now) }))
    .sort((a, b) => ORDER[a.k] - ORDER[b.k] || (b.s.changed || 0) - (a.s.changed || 0));
  const n = {}; rows.forEach((r) => { n[r.k] = (n[r.k] || 0) + 1; });
  const shown = filter ? rows.filter((r) => r.k === filter) : rows;
  const cnt = KINDS.filter(([k]) => n[k]).map(([k, l]) =>
    `<button type="button" data-f="${k}" aria-pressed="${filter === k}"><b style="color:${COLOR[k]}">${n[k]}</b><span>${l}</span></button>`).join("");
  const html = `<div class="sys"><div class="bh"><h2>Система</h2>
      <button class="icon" data-x aria-label="Закрыть «Систему»">${ic("x")}</button></div>
    <p class="src">Статус — по экрану окна и последним записям журнала, не по событиям агента. «Работает» — только если за 2 минуты что-то менялось.</p>
    <div class="cnt" role="group" aria-label="Счётчики">${cnt}</div>
    ${shown.length ? `<ul>${shown.map(({ s, k }) => `<li>
      <i class="dot" style="background:${COLOR[k]}" aria-hidden="true"></i>
      <div class="tx"><div class="nm">${esc(s.name || s.wname)}${s.wname && s.wname !== s.name ? `<small>${esc(s.wname)}</small>` : ""}</div>
        <div class="st"><b style="color:${COLOR[k]}">${LABEL[k]}</b> · ${esc(why(s, k, now))}</div>
        ${s.preview ? `<div class="pv">${esc(s.preview)}</div>` : ""}</div>
      <button class="btn ghost go" type="button" data-w="${esc(s.id)}">${k === "ask" ? "Ответить" : "Открыть"}</button></li>`).join("")}</ul>`
    : `<div class="empty">${filter ? "Здесь сейчас никого." : "Сессий нет."}</div>`}</div>`;
  if (bg.dataset.h !== html) { bg.dataset.h = html; bg.innerHTML = html; }
}

export function open() {
  close();
  const bg = document.createElement("div"); bg.className = "sys-bg"; bg.setAttribute("role", "dialog"); bg.setAttribute("aria-label", "Система");
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  bg.addEventListener("click", (e) => {
    if (e.target.closest("[data-x]")) return close();
    const f = e.target.closest("[data-f]"); if (f) { filter = filter === f.dataset.f ? "" : f.dataset.f; return view(bg); }
    const w = e.target.closest("[data-w]"); if (w) { close(); return openSession(w.dataset.w); }
  });
  document.body.append(bg);
  view(bg);
  timer = setInterval(() => (bg.isConnected ? view(bg) : clearInterval(timer)), 3000);   // список сессий ядро опрашивает само
}
