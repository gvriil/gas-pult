// Экран «Обзор» (GAS-79, владелец 08.12): одно место, где видно состояние всей системы — что работает, что не работает
// и что нестабильно, что выполняется сейчас и что остановилось, расход и лимиты, что система восстановила сама, где
// нужно ваше решение и что мешает результату. «Сначала существенное, затем подробности».
// Данные — GET /api/overview (overview.py: файл сборщика и источники пульта, только чтение) и список сессий ядра: окна
// агентов — тот же опрос, что у списка чатов, статус — kindOf экрана «Система». Фиктивных чисел нет: нет данных —
// «Не проверено» с причиной; график — только по настоящим точкам. Демо-данные — только в демо (js/demo.js).
// Часть по требованию (#191): ядро зовёт init() у владельца (пункт меню первым и красная точка, если что-то не работает)
// и open() в отдельном окне /w/overview — вынос в окно, главное окно с чатом остаётся рабочим.

import { kindOf } from "./system.js";

const t = (k, v) => T("ov." + k, v);
const ST = ["bad", "warn", "unknown", "ok"];
const COLOR = { ok: "var(--status-success)", warn: "var(--status-approval)", bad: "var(--status-danger)", unknown: "var(--text-muted)" };
const KCOLOR = { run: "var(--status-running)", ask: "var(--status-approval)", err: "var(--status-danger)", stall: "var(--status-danger)",
  ext: "var(--status-idle)", off: "var(--text-muted)" };
const STOP = ["ask", "err", "stall", "ext", "off"];        // «Остановилось»: что требует внимания — выше
// что в меню и в свёрнутой полосе уводит на другой экран (раскрыть проект, поиск, «⋯» — нет)
const GO_AWAY = ".nrow[data-nw], .nrow[data-nall], .nrow[data-ncmd], [data-nnew], [data-nnewp], .nav-new, #navHome, #navSpend, #navSet, #rail [data-id], #railNew, #railSettings, #railSpend";
const POLL = 300000, RELOAD = 30000, TICK = 3000, TOP = 5;
const S = { open: new Set(), secs: new Set(), more: new Set(), filter: "" };   // что раскрыто — переживает перерисовку
let D = null, err = "", loadedAt = 0, polledAt = 0, seq = 0;
const HIST = {};                                           // ключ графика → точки (перекрестие по наведению)

const STYLE = `body:has(.ov-bg) .notices { z-index: 61; }
.ov-bg { position: fixed; inset: 0; z-index: 60; background: var(--bg-canvas); overflow-y: auto; overscroll-behavior: contain; }
body.split .ov-bg { left: var(--side); } html.popwin .ov-bg { left: 0; }
.ov { max-width: 1240px; margin: 0 auto; padding: calc(6px + env(safe-area-inset-top)) 16px calc(32px + env(safe-area-inset-bottom));
  color: var(--text-primary); font-size: calc(15px * var(--fz, 1)); line-height: 1.45; }
.ov-h { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 4px; min-height: 52px; margin: 0 -16px; padding: 0 12px 0 16px; background: var(--bg-canvas); }
.ov-h h2 { margin: 0; font-size: calc(22px * var(--fz, 1)); font-weight: 600; } .ov-h h2:focus { outline: none; }
.ov-h .at { flex: 1; min-width: 0; margin-left: 6px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: var(--text-muted); font-size: calc(13px * var(--fz, 1)); }
.ov-bg.old #ovSum, .ov-bg.old .ov-card, .ov-bg.old .ov-sec { opacity: .55; }
.ov-err { margin: 4px 0 8px; padding: 8px 12px; border-radius: var(--radius-sm); background: var(--status-approval-bg); color: var(--text-primary); }
.ov-dot { flex: none; display: inline-block; width: 10px; height: 10px; border-radius: 50%; }
.ov-sum { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin: 4px 0 0; }
.ov-sum button { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; min-height: 68px; margin: 0; padding: 10px 12px;
  border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); color: var(--text-primary); font: inherit; text-align: left; cursor: pointer; }
.ov-sum b { font-size: calc(28px * var(--fz, 1)); line-height: 1.1; font-weight: 700; font-variant-numeric: proportional-nums; }
.ov-sum button.z b { color: var(--text-muted); font-weight: 600; }
.ov-sum span { display: flex; align-items: center; gap: 6px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.ov-sum button[aria-pressed="true"] { border-color: var(--border-focus); box-shadow: inset 0 0 0 1px var(--border-focus); }
@media (max-width: 640px) { .ov-sum { grid-template-columns: repeat(2, minmax(0, 1fr)); } .ov-sum button { min-height: 60px; } }
.ov-card, .ov-sec { scroll-margin-top: 60px; }
.ov-card { min-width: 0; margin-top: 12px; padding: 12px 14px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); }
.ov-grid { display: grid; gap: 0 12px; }
@media (min-width: 900px) { .ov-grid { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); align-items: start; } }
.ov h3 { display: flex; align-items: baseline; gap: 8px; margin: 0 0 4px; font-size: calc(16px * var(--fz, 1)); font-weight: 600; }
.ov h3 .n { color: var(--text-muted); font-weight: 400; font-variant-numeric: tabular-nums; }
.ov ul { list-style: none; margin: 0; padding: 0; }
.ov li.r { display: flex; align-items: flex-start; gap: 10px; padding: 9px 0; border-top: 1px solid var(--border-subtle); }
.ov li.r:first-child { border-top: 0; }
.ov li.r > .ov-dot { margin-top: 7px; }
.ov .tx { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.ov .tx b { font-weight: 600; }
.ov .tx small { margin-left: 6px; color: var(--text-muted); font-size: calc(13px * var(--fz, 1)); }
.ov .m { display: block; color: var(--text-muted); font-size: calc(13px * var(--fz, 1)); }
.ov .pv { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.ov .go { flex: none; width: auto; min-height: 36px; margin: 0; padding: 0 12px; } .ov a.btn { text-decoration: none; }
.ov .empty { margin: 2px 0; padding: 4px 0; color: var(--text-muted); text-align: left; }
.ov .more { display: inline-flex; align-items: center; min-height: 36px; margin: 4px 8px 0 0; padding: 0 10px; border: 0; border-radius: var(--radius-sm); background: var(--bg-subtle); color: var(--text-primary); font: inherit; font-size: calc(14px * var(--fz, 1)); cursor: pointer; }
.ov-it { border-top: 1px solid var(--border-subtle); } .ov-it:first-child { border-top: 0; }
.ov-ir { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto; column-gap: 10px; align-items: baseline; width: 100%; min-height: 48px; margin: 0; padding: 8px 2px;
  border: 0; background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.ov-ir:hover { background: color-mix(in srgb, var(--text-primary) var(--row-hv), transparent); }
.ov-ir .ov-dot { align-self: center; }
.ov-ir .tt { font-weight: 600; overflow-wrap: anywhere; }
.ov-ir .tt small { margin-left: 6px; color: var(--text-muted); font-weight: 400; font-size: calc(12px * var(--fz, 1)); }
.ov-ir .v { max-width: 46vw; color: var(--text-secondary); text-align: right; overflow-wrap: anywhere; }
.ov-ir .v.u { color: var(--text-muted); }
.ov-ir .m { grid-column: 2 / 4; }
@media (max-width: 600px) { .ov-ir { grid-template-columns: 10px minmax(0, 1fr); } .ov-ir .v { grid-column: 2; max-width: none; text-align: left; }
  .ov-ir .m { grid-column: 2; } }
.ov-d { padding: 2px 2px 12px 22px; color: var(--text-secondary); font-size: calc(14px * var(--fz, 1)); }
.ov-d p { margin: 4px 0; } .ov-d .acts { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.ov-d .acts .btn { width: auto; min-height: 36px; margin: 0; padding: 0 12px; text-decoration: none; }
.ov-sec { margin-top: 8px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); }
.ov-sh { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 52px; margin: 0; padding: 8px 14px; border: 0; background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.ov-sh b { font-size: calc(16px * var(--fz, 1)); font-weight: 600; }
.ov-sh .cs { flex: 1; min-width: 0; color: var(--text-muted); font-size: calc(13px * var(--fz, 1)); text-align: right; }
.ov-sh .i { color: var(--text-muted); transition: transform .15s; } .ov-sh[aria-expanded="true"] .i { transform: rotate(90deg); }
.ov-sec > .ov-sb { padding: 0 14px 6px; }
@media (max-width: 600px) { .ov-sh { flex-wrap: wrap; row-gap: 2px; } .ov-sh b { flex: 1; } .ov-sh .cs { order: 9; flex: 0 0 100%; padding-left: 20px; text-align: left; } }
.ov-big { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 18px; }
.ov-big b { font-size: calc(28px * var(--fz, 1)); font-weight: 700; line-height: 1.15; font-variant-numeric: proportional-nums; }
.ov-big span { color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.ov-cols { display: flex; align-items: flex-end; gap: 2px; height: 92px; margin-top: 10px; border-bottom: 1px solid var(--border-subtle); }
.ov-cols button { flex: 1; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; height: 100%; min-width: 0; margin: 0; padding: 0;
  border: 0; background: none; color: var(--text-secondary); font: inherit; cursor: pointer; }
.ov-cols button i { display: block; width: min(24px, 70%); min-height: 2px; border-radius: 4px 4px 0 0; background: var(--accent-primary); }
.ov-cols button i.z { background: var(--border-subtle); }
.ov-cols button:hover i, .ov-cols button:focus-visible i, .ov-cols button.on i { opacity: .75; }
.ov-cols small { margin-bottom: 2px; font-size: calc(11px * var(--fz, 1)); font-variant-numeric: tabular-nums; }
.ov-ax { display: flex; gap: 2px; margin-top: 3px; } .ov-ax span { flex: 1; text-align: center; color: var(--text-muted); font-size: calc(11px * var(--fz, 1)); }
.ov-tip { min-height: 20px; margin-top: 4px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); font-variant-numeric: tabular-nums; }
.ov-me { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 2px 10px; align-items: baseline; padding: 7px 0; border-top: 1px solid var(--border-subtle); }
.ov-me:first-child { border-top: 0; }
.ov-me .bar { grid-column: 1 / 3; height: 6px; border-radius: 3px; background: var(--bg-subtle); overflow: hidden; }
.ov-me .bar i { display: block; height: 100%; border-radius: 3px; }
.ov-me .fig { font-variant-numeric: tabular-nums; color: var(--text-primary); }
.ov-me .m { grid-column: 1 / 3; }
.ov-sp { position: relative; height: 64px; margin: 8px 0 2px; }
.ov-sp svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
.ov-sp .ln { fill: none; stroke: var(--text-secondary); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
.ov-sp .end, .ov-sp .cur { position: absolute; width: 8px; height: 8px; margin: -4px 0 0 -4px; border-radius: 50%; background: var(--text-primary); box-shadow: 0 0 0 2px var(--bg-surface); }
.ov-sp .x { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--border-focus); }
.ov-sp .lab { position: absolute; left: 0; color: var(--text-muted); font-size: calc(11px * var(--fz, 1)); font-variant-numeric: tabular-nums; }
.ov-d details { margin-top: 6px; } .ov-d summary { cursor: pointer; color: var(--text-secondary); }
.ov-d table { border-collapse: collapse; margin-top: 4px; font-variant-numeric: tabular-nums; font-size: calc(13px * var(--fz, 1)); }
.ov-d td { padding: 2px 12px 2px 0; border-bottom: 1px solid var(--border-subtle); }
.ov-dep { padding: 9px 0; border-top: 1px solid var(--border-subtle); } .ov-dep:first-of-type { border-top: 0; }
.ov-dep .hd { display: flex; align-items: center; gap: 10px; } .ov-dep .hd b { flex: 1; min-width: 0; font-weight: 600; overflow-wrap: anywhere; }
.ov-dep .hd span { flex: none; color: var(--text-secondary); font-variant-numeric: tabular-nums; }
.ov-dep > .m { margin-left: 20px; }
.ov-dep .ws { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0 0 20px; }
.ov-dep .ws button { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; min-height: 32px; margin: 0; padding: 0 10px;
  border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface); color: var(--text-primary); font: inherit;
  font-size: calc(13px * var(--fz, 1)); cursor: pointer; }
.ov-dep .ws button span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ov-dep .ws .ov-dot { width: 8px; height: 8px; }
.ov-foot { margin-top: 14px; color: var(--text-muted); font-size: calc(13px * var(--fz, 1)); }
.ov-foot p { margin: 2px 0; }
#navOv .i { color: var(--text-secondary); }
html[data-ov="bad"] #navOv::after { content: ""; flex: none; width: 8px; height: 8px; margin-left: auto; border-radius: 50%; background: var(--status-danger); }
html[data-ov="bad"] #navBtn, html[data-ov="bad"] .rail #railOpen { position: relative; }
html[data-ov="bad"] #navBtn::after, html[data-ov="bad"] .rail #railOpen::after { content: ""; position: absolute; right: 4px; top: 4px; width: 8px; height: 8px; border-radius: 50%;
  background: var(--status-danger); border: 2px solid var(--bg-surface); }
@media (prefers-reduced-motion: reduce) { .ov-sh .i { transition: none; } }`;

function css() { if (!document.getElementById("ovCss")) document.head.insertAdjacentHTML("beforeend", `<style id="ovCss">${STYLE}</style>`); }

// ---------- формат ----------
const loc = () => (LANG === "en" ? "en-GB" : "ru-RU");
const exact = (ts) => new Date(ts * 1000).toLocaleString(loc(), { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const hm = (ts) => new Date(ts * 1000).toLocaleString(loc(), { weekday: "short", hour: "2-digit", minute: "2-digit" });
const ago = (ts) => (ts ? agoText(ts, nowSec(), true) || exact(ts) : "");
const money = (x) => (x == null ? t("sp.unknown") : "$" + (x >= 1000 ? Math.round(x).toLocaleString(loc()) : (+x).toFixed(2)));
const num = (x) => (Math.abs(x) >= 100 ? Math.round(x).toLocaleString(loc()) : (Math.round(x * 100) / 100).toLocaleString(loc()));
const dot = (st, label) => `<i class="ov-dot" style="background:${COLOR[st] || COLOR.unknown}" role="img" aria-label="${esc(label || t("s." + st))}"></i>`;
function dur(sec) {                                      // «12 мин», «1 ч 5 мин», «40 с»
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return T("status.sec", { n: sec });
  const m = Math.floor(sec / 60);
  return m < 60 ? t("dur.m", { m }) : t("dur.h", { h: Math.floor(m / 60), m: m % 60 });
}
function noteText(it) {                                  // почему «Не проверено»
  const n = it.note || {};
  if (n.code === "old") return t("note.old", { ago: ago(it.checked_at) || "—" });
  return t("note." + (n.code || "status"), { n: n.n ?? "?" });
}

// ---------- окна агентов: тот же список сессий, что у панели чатов ----------
function windows() {
  const now = nowSec(), run = [], stop = [];
  for (const s of sessions || []) {
    const k = kindOf(s, now);
    if (k === "run") run.push({ s, k });
    else if (STOP.includes(k) && (k !== "off" || (s.changed && now - s.changed < 86400))) stop.push({ s, k });   // завершённые — за сутки
  }
  run.sort((a, b) => (a.s.asked || a.s.changed || 0) - (b.s.asked || b.s.changed || 0));
  stop.sort((a, b) => STOP.indexOf(a.k) - STOP.indexOf(b.k) || (b.s.changed || 0) - (a.s.changed || 0));
  return { run, stop };
}
const wname = (s) => s.title || s.name || s.id;
function why(s, k, now) {
  const since = s.changed ? agoText(s.changed, now, true) : "";
  if (k === "ask") return t("k.ask") + (since ? " · " + since : "");
  if (k === "err") return t("k.err");
  if (k === "ext" && s.retry_at) return t("k.retry", { at: hm(s.retry_at) });
  if (k === "ext") return t("k.pause");
  if (k === "stall") return t("k.stall", { ago: since || "—" });
  return t("k.off", { ago: since || "—" });
}
function winRow({ s, k }, now) {
  const agent = [s.model, s.harness && s.harness !== "claude" ? s.harness : ""].filter(Boolean).join(" · ");
  const line = k === "run" ? (s.asked ? t("k.run", { d: dur(now - s.asked) }) : t("k.changed", { ago: agoText(s.changed, now, true) || "—" })) : why(s, k, now);
  return `<li class="r">${dot(k === "run" ? "ok" : k === "ask" || k === "ext" ? "warn" : k === "off" ? "unknown" : "bad", k === "run" ? t("k.runs") : line)}
    <div class="tx"><b>${esc(wname(s))}</b>${agent ? `<small>${esc(agent)}</small>` : ""}<span class="m">${esc(line)}</span>
      ${s.preview ? `<span class="pv">${esc(s.preview)}</span>` : ""}</div>
    <button class="btn ghost go" type="button" data-a="w" data-w="${esc(s.id)}">${t(k === "ask" ? "btn.answer" : "btn.open")}</button></li>`;
}

// ---------- пункты ----------
const items = () => (D?.sections || []).flatMap((s) => s.items.map((it) => ({ it, sec: s })));
const key = (sec, it) => sec.id + "/" + it.id;
function deps(it) {                                       // поставщик → окна, которые на нём работают
  if (!it.profile) return "";
  const ws = (sessions || []).filter((s) => (s.profile || "claude") === it.profile && s.status !== "stopped");
  return ws.length ? `<p>${esc(t("d.deps", { n: ws.length, names: ws.slice(0, 6).map(wname).join(", ") }))}</p>` : "";
}
function spark(h, k) {                                    // линия истории: настоящие точки, подписи — мин, макс, последнее
  HIST[k] = h;
  const x0 = h[0][0], x1 = h[h.length - 1][0], vs = h.map((p) => p[1]);
  const lo = Math.min(...vs), hi = Math.max(...vs), span = hi - lo || 1, w = x1 - x0 || 1;
  const X = (ts) => ((ts - x0) / w) * 100, Y = (v) => 8 + (1 - (v - lo) / span) * 84;
  const pts = h.map((p) => `${X(p[0]).toFixed(2)},${Y(p[1]).toFixed(2)}`).join(" ");
  const last = h[h.length - 1];
  const rows = h.slice(-48).reverse().map((p) => `<tr><td>${esc(exact(p[0]))}</td><td>${esc(num(p[1]))}</td></tr>`).join("");
  return `<div class="ov-sp" data-sp="${esc(k)}" tabindex="0" role="img" aria-label="${esc(t("d.hist", { n: h.length, lo: num(lo), hi: num(hi), last: num(last[1]) }))}">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polyline class="ln" points="${pts}"/></svg>
      <span class="lab" style="top:-2px">${esc(num(hi))}</span><span class="lab" style="bottom:-2px">${esc(num(lo))}</span>
      <i class="end" style="left:${X(last[0])}%;top:${Y(last[1])}%"></i></div>
    <div class="ov-tip" data-tip="${esc(k)}">${esc(t("d.last", { v: num(last[1]), at: exact(last[0]) }))}</div>
    <details><summary>${esc(t("btn.values", { n: h.length }))}</summary><table>${rows}</table></details>`;
}
function det(it, k) {
  const a = it.action;
  const act = !a ? "" : a.url ? `<a class="btn ghost" href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.text || a.url)}</a>`
    : a.task ? `<button class="btn ghost" type="button" data-a="task" data-t="${esc(a.task)}">${esc(a.text)}</button>`
      : a.go === "spend" ? `<button class="btn ghost" type="button" data-a="spend">${esc(a.text)}</button>`   // «Подписки и лимиты»
      : a.go && typeof HELP_GO !== "undefined" && HELP_GO[a.go] ? `<button class="btn ghost" type="button" data-a="go" data-g="${esc(a.go)}">${esc(a.text)}</button>` : "";
  return `<div class="ov-d" id="ovd-${esc(k)}">
    <p><b>${esc(t("s." + it.status))}</b>${it.status === "unknown" ? " — " + esc(noteText(it)) : ""}${it.was ? ". " + esc(t("d.was", { st: t("s." + it.was) })) : ""}</p>
    ${it.detail ? `<p>${esc(it.detail)}</p>` : ""}${it.value && it.status === "unknown" ? `<p>${esc(t("d.value", { v: it.value }))}</p>` : ""}
    ${deps(it)}${it.history ? spark(it.history, k) : ""}
    <p class="m">${esc(it.checked_at ? t("d.checked", { at: exact(it.checked_at) }) : t("d.nocheck"))}${it.source ? " · " + esc(t("d.source", { src: it.source })) : ""}</p>
    ${act || (a && !a.url && a.text) ? `<div class="acts">${act || `<span>${esc(t("d.todo", { what: a.text }))}</span>`}</div>` : ""}</div>`;
}
function itRow(it, sec, pre = "") {
  const k = pre + key(sec, it), on = S.open.has(k), tag = !!pre;
  const val = it.status === "unknown" ? `<span class="v u">${esc(t("s.unknown"))}${it.note ? " (" + esc(noteText(it)) + ")" : ""}</span>`
    : it.value ? `<span class="v">${esc(it.value)}</span>` : "<span></span>";
  const meta = [it.source, it.checked_at ? t("checked", { ago: ago(it.checked_at) }) : ""].filter(Boolean).join(" · ");
  return `<div class="ov-it"><button class="ov-ir" type="button" data-a="it" data-k="${esc(k)}" aria-expanded="${on}" aria-controls="ovd-${esc(k)}">
      ${dot(it.status)}<span class="tt">${esc(it.title)}${tag ? `<small>${esc(sec.title)}</small>` : ""}</span>${val}
      ${meta ? `<span class="m">${esc(meta)}</span>` : ""}</button>${on ? det(it, k) : ""}</div>`;
}

// ---------- блоки ----------
function sumBlock() {
  const n = D.counts || {};
  return ["ok", "bad", "warn", "unknown"].map((s) => `<button type="button" data-a="f" data-f="${s}" aria-pressed="${S.filter === s}" class="${n[s] ? "" : "z"}">
    <b>${n[s] || 0}</b><span><i class="ov-dot" style="background:${COLOR[s]}" aria-hidden="true"></i>${esc(t("s." + s))}</span></button>`).join("");
}
function attBlock() {                                    // «Требует внимания»: не работает и нестабильно; фильтр — по плитке
  const want = S.filter ? [S.filter] : ["bad", "warn"];
  const xs = items().filter(({ it }) => want.includes(it.status)).sort((a, b) => ST.indexOf(a.it.status) - ST.indexOf(b.it.status));
  const title = S.filter ? t("s." + S.filter) : t("b.att");
  if (!xs.length && !S.filter) {
    const u = D.counts?.unknown || 0;
    return `<h3>${esc(title)}<span class="n">0</span></h3><p class="empty">${esc(u ? t("e.att.u", { n: u }) : t("e.att"))}</p>`;
  }
  const all = S.more.has("att"), shown = all ? xs : xs.slice(0, 8);
  const first = xs.length ? "att:" + key(xs[0].sec, xs[0].it) : "";   // что сделать — одной строкой со ссылкой на действие (обзор 19.12, E)
  const doit = first ? `<p class="m ov-do">${esc(t("do.att"))} <button type="button" class="btn quiet sm" data-a="it" data-k="${esc(first)}">${esc(t("do.first"))}</button></p>` : "";
  return `<h3>${esc(title)}<span class="n">${xs.length}</span></h3>${doit}${shown.length ? shown.map(({ it, sec }) => itRow(it, sec, "att:")).join("") : `<p class="empty">${esc(t("e.none"))}</p>`}
    ${xs.length > 8 ? `<button class="more" type="button" data-a="more" data-m="att">${esc(all ? t("btn.less") : t("btn.all", { n: xs.length }))}</button>` : ""}`;
}
function decBlock() {
  const xs = (D.decisions || []).filter((d) => d.kind !== "task" || d.task_kind !== "command" || dev());
  const total = (D.decisions_total || 0) - ((D.decisions || []).length - xs.length);
  const all = S.more.has("dec"), shown = all ? xs : xs.slice(0, TOP);
  const row = (d) => {
    const lv = d.level || (d.kind === "file" ? "warn" : "unknown");
    const btn = d.kind === "task" ? `<button class="btn ghost go" type="button" data-a="task" data-t="${esc(d.task)}">${esc(t("btn.open"))}</button>`
      : d.url ? `<a class="btn ghost go" href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.action || t("btn.open"))}</a>` : "";
    return `<li class="r">${d.kind === "task" ? `<i class="ov-dot" style="background:var(--status-approval)" aria-hidden="true"></i>` : dot(lv)}
      <div class="tx"><b>${esc(d.title)}</b>${d.why ? `<span class="m">${esc(d.why)}</span>` : ""}${d.kind !== "task" && d.action && !d.url ? `<span class="m">${esc(t("d.todo", { what: d.action }))}</span>` : ""}
        <span class="m">${esc(t("src." + d.kind, { src: d.source || "" }) + (d.stale != null ? " · " + t("note.stale", { n: d.stale < 0 ? "?" : d.stale }) : ""))}</span></div>${btn}</li>`;
  };
  return `<h3>${esc(t("b.dec"))}<span class="n">${total}</span></h3>${shown.length ? `<ul>${shown.map(row).join("")}</ul>` : `<p class="empty">${esc(t("e.dec"))}</p>`}
    ${xs.length > TOP ? `<button class="more" type="button" data-a="more" data-m="dec">${esc(all ? t("btn.less") : t("btn.all", { n: xs.length }))}</button>` : ""}
    ${xs.some((d) => d.kind === "task") ? `<button class="more" type="button" data-a="tasks">${esc(t("btn.tasks"))}</button>` : ""}`;
}
function blockBlock() {                                   // «Мешает результату» — раздел «Проекты» сборщика: не работает и нестабильно
  const f = D.file || {};
  if (f.state === "missing") return "";
  const sec = (D.sections || []).find((s) => s.id === "projects");
  const xs = (sec?.items || []).filter((it) => it.status === "bad" || it.status === "warn");
  const unk = (sec?.items || []).filter((it) => it.status === "unknown").length;
  const body = f.state === "invalid" ? `<p class="empty">${esc(t("e.blk.bad"))}</p>`
    : f.state === "stale" ? `<p class="empty">${esc(t("e.blk.stale", { n: f.age_min ?? "?" }))}</p>`
      : !sec ? `<p class="empty">${esc(t("e.blk.none"))}</p>`
        : xs.length ? xs.map((it) => itRow(it, sec, "blk:")).join("")
          : `<p class="empty">${esc(unk ? t("e.blk.unk", { n: unk }) : t("e.blk"))}</p>`;
  return `<h3>${esc(t("b.blk"))}${xs.length ? `<span class="n">${xs.length}</span>` : ""}</h3>${body}`;
}
function runBlock(w, now) {
  const all = S.more.has("run"), shown = all ? w.run : w.run.slice(0, TOP + 1);
  return `<h3>${esc(t("b.run"))}<span class="n">${w.run.length}</span></h3>${shown.length ? `<ul>${shown.map((x) => winRow(x, now)).join("")}</ul>` : `<p class="empty">${esc(t("e.run"))}</p>`}
    ${w.run.length > TOP + 1 ? `<button class="more" type="button" data-a="more" data-m="run">${esc(all ? t("btn.less") : t("btn.all", { n: w.run.length }))}</button>` : ""}`;
}
function stopBlock(w, now) {
  const all = S.more.has("stop"), shown = all ? w.stop : w.stop.slice(0, TOP + 1);
  return `<h3>${esc(t("b.stop"))}<span class="n">${w.stop.length}</span></h3>${shown.length ? `<ul>${shown.map((x) => winRow(x, now)).join("")}</ul>` : `<p class="empty">${esc(t("e.stop"))}</p>`}
    ${w.stop.length > TOP + 1 ? `<button class="more" type="button" data-a="more" data-m="stop">${esc(all ? t("btn.less") : t("btn.all", { n: w.stop.length }))}</button>` : ""}
    <p class="m">${esc(t("src.win"))}</p>`;
}
const WD = () => (LANG === "en" ? ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] : ["вс", "пн", "вт", "ср", "чт", "пт", "сб"]);
function meters() {                                       // лимиты (D.limits): имя, полоса, число; худшие — выше
  const xs = (D.limits || []).filter((it) => it.meter).sort((a, b) => ST.indexOf(a.status) - ST.indexOf(b.status)
    || (b.meter.used ?? 0) / (b.meter.of || 1) - (a.meter.used ?? 0) / (a.meter.of || 1));
  if (!xs.length) return `<p class="empty">${esc(t("e.lim"))}</p>`;
  return xs.map((it) => {
    const m = it.meter, pct = m.used == null ? 0 : Math.max(0, Math.min(100, (m.used / (m.of || 1)) * 100));
    const fig = m.used == null ? t("s.unknown") : m.unit === "%" ? `${Math.round(m.used)} %` : `${money(m.used)} ${t("sp.of", { of: money(m.of) })}`;
    const sub = [m.out_at ? t("sp.out", { at: hm(m.out_at) }) : m.proj != null ? t("sp.proj", { n: m.proj }) : "", m.resets_at ? t("sp.reset", { at: hm(m.resets_at) }) : ""].filter(Boolean).join(" · ");
    const fill = it.status === "ok" ? "var(--text-secondary)" : COLOR[it.status];
    const src = [it.source, it.checked_at ? t("checked", { ago: ago(it.checked_at) }) : ""].filter(Boolean).join(" · ");
    return `<div class="ov-me"><span>${dot(it.status)} ${esc(it.title)}</span><span class="fig">${esc(fig)}</span>
      <span class="bar" role="img" aria-label="${esc(it.title + ": " + fig)}"><i style="width:${pct.toFixed(1)}%;background:${fill}"></i></span>
      ${sub ? `<span class="m">${esc(sub)}</span>` : ""}${src ? `<span class="m">${esc(src)}</span>` : ""}</div>`;
  }).join("");
}
function spendBlock() {
  const sp = D.spend || {}, td = sp.today, wk = sp.week || {};
  const days = wk.days || [], max = Math.max(0, ...days.map((d) => d.usd || 0));
  const wd = (iso) => WD()[new Date(iso + "T12:00:00").getDay()];
  const lbl = (d) => `${wd(d.date)} ${d.date.slice(8, 10)}.${d.date.slice(5, 7)}`;
  const cols = wk.updated ? `<div class="ov-cols" role="group" aria-label="${esc(t("sp.chart"))}">${days.map((d, i) => {
      const h = max ? Math.max(2, Math.round((d.usd / max) * 100)) : 2, last = i === days.length - 1, na = d.seen === false;
      const v = na ? t("sp.na") : money(d.usd);
      return `<button type="button" data-a="col" data-i="${i}" aria-label="${esc(lbl(d) + ": " + v)}" title="${esc(lbl(d) + " · " + v)}" style="height:100%">
        ${last && !na ? `<small>${esc(money(d.usd))}</small>` : ""}${na ? "" : `<i class="${d.usd ? "" : "z"}" style="height:${h}%"></i>`}</button>`;
    }).join("")}</div><div class="ov-ax" aria-hidden="true">${days.map((d) => `<span>${esc(wd(d.date))}</span>`).join("")}</div>
    <div class="ov-tip" id="ovTip">${esc(t("sp.tap"))}</div>` : `<p class="empty">${esc(t("sp.nodays"))}</p>`;
  const est = td?.estimate ? " · " + t("sp.est") : "";
  return `<h3>${esc(t("b.spend"))}</h3><div class="ov-big"><div><b>${esc(td ? money(td.usd) : "—")}</b><span> ${esc(t("sp.today") + est)}</span></div>
      ${wk.updated ? `<div><b>${esc(money(wk.total))}</b><span> ${esc(t("sp.week"))}</span></div>` : ""}</div>${cols}
    <p class="m">${esc(t("sp.src") + (wk.updated ? " " + t("sp.src.week", { at: exact(wk.updated) }) + (wk.missing ? " " + t("sp.missing", { n: wk.missing }) : "") : ""))}</p>
    <h3 style="margin-top:10px">${esc(t("sp.limits"))}</h3>${meters()}
    <button class="more" type="button" data-a="spend">${esc(t("btn.spend"))}</button>`;
}
// «Поставщики и окна» — зависимости: какие окна агентов работают на каком поставщике и в каком он состоянии. Поставщик
// пункта — поле profile (пульт) или id сборщика «prov.<поставщик>.…»; состояние — худшее из его пунктов, пунктов нет —
// «Не проверено». Окна — те же, что у панели чатов (без завершённых и спящих: спящих — числом).
const provOf = (it) => it.profile || /^prov\.([a-z0-9_-]+)\./.exec(it.id)?.[1] || "";
function depBlock(now) {
  const by = {}, slot = (p) => (by[p] ||= { its: [], ws: [], sleep: 0 }), seen = new Set();
  for (const it of [...items().map((x) => x.it), ...(D.limits || [])]) {
    const p = provOf(it); if (p && !seen.has(p + "/" + it.id)) { seen.add(p + "/" + it.id); slot(p).its.push(it); }
  }
  for (const s of sessions || []) {
    if (s.status === "stopped") continue;
    const p = s.harness && s.harness !== "claude" ? s.harness : s.profile || "claude";
    if (s.sleep || s.status === "sleep") slot(p).sleep++; else slot(p).ws.push(s);
  }
  const rows = Object.entries(by).filter(([, v]) => v.ws.length || v.sleep).map(([p, v]) => {
    const worst = ["bad", "warn", "ok"].find((x) => v.its.some((it) => it.status === x)) || "unknown";
    const why = v.its.filter((it) => it.status === worst && worst !== "ok").map((it) => it.title + (it.value ? ": " + it.value : ""))[0] || "";
    return { p, v, worst, why, name: (meta?.profiles || []).find((x) => x.id === p)?.title || p };
  }).sort((a, b) => ST.indexOf(a.worst) - ST.indexOf(b.worst) || b.v.ws.length - a.v.ws.length);
  if (!rows.length) return `<h3>${esc(t("b.deps"))}</h3><p class="empty">${esc(t("e.deps"))}</p>`;
  return `<h3>${esc(t("b.deps"))}</h3>${rows.map(({ v, worst, why, name }) => `<div class="ov-dep"><div class="hd">${dot(worst)}<b>${esc(name)}</b>
      <span>${esc(t("deps.n", { n: v.ws.length }) + (v.sleep ? " · " + t("deps.sleep", { n: v.sleep }) : ""))}</span></div>
      ${worst === "unknown" ? `<span class="m">${esc(t("s.unknown"))}</span>` : why ? `<span class="m">${esc(why)}</span>` : ""}
      ${v.ws.length ? `<div class="ws">${v.ws.slice(0, 8).map((s) => { const k = kindOf(s, now);
        return `<button type="button" data-a="w" data-w="${esc(s.id)}" title="${esc(wname(s))}"><i class="ov-dot" style="background:${KCOLOR[k] || "var(--status-idle)"}" aria-hidden="true"></i><span>${esc(wname(s))}</span></button>`; }).join("")}
        ${v.ws.length > 8 ? `<span class="m">${esc(t("deps.more", { n: v.ws.length - 8 }))}</span>` : ""}</div>` : ""}</div>`).join("")}
    <p class="m">${esc(t("src.deps"))}</p>`;
}
function recBlock() {
  const xs = (D.events || []).filter((e) => e.level === "recovered");
  const all = S.more.has("rec"), shown = all ? xs : xs.slice(0, TOP);
  return `<h3>${esc(t("b.rec"))}<span class="n">${xs.length}</span></h3>${shown.length ? `<ul>${shown.map((e) => `<li class="r">${dot("ok", t("lv.recovered"))}
      <div class="tx">${esc(e.title)}<span class="m">${esc(ago(e.at))} · ${esc(e.source || "")}</span></div></li>`).join("")}</ul>` : `<p class="empty">${esc(t("e.rec"))}</p>`}
    ${xs.length > TOP ? `<button class="more" type="button" data-a="more" data-m="rec">${esc(all ? t("btn.less") : t("btn.all", { n: xs.length }))}</button>` : ""}`;
}
function secBlock() {
  return (D.sections || []).map((s) => {
    const on = S.secs.has(s.id), c = s.counts || {};
    const cs = ["bad", "warn", "unknown", "ok"].filter((x) => c[x]).map((x) => `${t("c." + x)}: ${c[x]}`).join(" · ");
    return `<div class="ov-sec"><button class="ov-sh" type="button" data-a="sec" data-s="${esc(s.id)}" aria-expanded="${on}">${dot(s.worst)}<b>${esc(s.title)}</b>
        <span class="cs">${esc(cs)}</span>${ic("chevron")}</button>${on ? `<div class="ov-sb">${s.items.map((it) => itRow(it, s)).join("")}</div>` : ""}</div>`;
  }).join("") || `<p class="empty">${esc(t("e.secs"))}</p>`;
}
function evBlock() {
  const xs = D.events || [], all = S.more.has("ev"), shown = all ? xs : xs.slice(0, 6);
  const lv = { bad: "bad", warn: "warn", info: "unknown", recovered: "ok" };
  return `<h3>${esc(t("b.ev"))}<span class="n">${xs.length}</span></h3>${shown.length ? `<ul>${shown.map((e) => `<li class="r">${dot(lv[e.level] || "unknown", t("lv." + e.level))}
      <div class="tx">${esc(e.title)}<span class="m">${esc(exact(e.at))} · ${esc(t("lv." + e.level))}${e.source ? " · " + esc(e.source) : ""}</span></div></li>`).join("")}</ul>`
    : `<p class="empty">${esc(t("e.ev"))}</p>`}
    ${xs.length > 6 ? `<button class="more" type="button" data-a="more" data-m="ev">${esc(all ? t("btn.less") : t("btn.all", { n: xs.length }))}</button>` : ""}`;
}
function footBlock() {
  const f = D.file || {};
  const file = f.state === "missing" ? t("f.none", { name: f.name || "status.json" })
    : f.state === "invalid" ? t("f.bad", { name: f.name })
      : t("f.file", { name: f.name, host: f.host || "—", ago: f.generated_at ? ago(f.generated_at) : "—" });
  return `<p>${esc(file)}</p><p>${esc(t("f.pult", { ago: ago(D.now) }))}</p><p>${esc(t("f.rule"))}</p>`;
}

// ---------- отрисовка: блок меняется, только если изменился его текст ----------
function put(bg, id, html) {
  const el = bg.querySelector("#" + id);
  if (!el || el.dataset.h === html) return;
  const a = document.activeElement, keep = el.contains(a) && a.dataset?.a ? `[data-a="${a.dataset.a}"]` + ["k", "s", "f", "m", "w", "t", "g", "i"]
    .filter((x) => a.dataset[x] != null).map((x) => `[data-${x}="${CSS.escape(a.dataset[x])}"]`).join("") : "";
  el.dataset.h = html; el.innerHTML = html; el.hidden = !html;
  if (keep) el.querySelector(keep)?.focus({ preventScroll: true });   // перерисовка не сбрасывает фокус клавиатуры
}
function paint(bg) {
  if (!bg?.isConnected) return stop(bg);
  const now = nowSec();
  bg.classList.toggle("old", !!D && Date.now() - loadedAt > 2 * RELOAD + 5000);   // давно не обновлялось — приглушить
  bg.querySelector(".at").textContent = D ? t("upd", { ago: ago(loadedAt / 1000) }) : t("loading");
  put(bg, "ovErr", err ? esc(err) : "");
  if (!D) return;
  const w = windows();
  put(bg, "ovSum", sumBlock());
  put(bg, "ovAtt", attBlock());
  put(bg, "ovDec", decBlock());
  put(bg, "ovBlk", blockBlock());
  put(bg, "ovRun", runBlock(w, now));
  put(bg, "ovStop", stopBlock(w, now));
  put(bg, "ovSpend", spendBlock());
  put(bg, "ovRec", recBlock());
  put(bg, "ovDeps", depBlock(now));
  put(bg, "ovSecs", `<h3 style="margin-top:18px">${esc(t("b.secs"))}</h3>` + secBlock());
  put(bg, "ovEv", evBlock());
  put(bg, "ovFoot", footBlock());
}
async function load(bg) {
  const n = ++seq;                                        // применяется только последний ответ
  try {
    const d = await api("/api/overview?lang=" + LANG);
    if (n !== seq || !bg.isConnected) return;
    D = d; err = ""; loadedAt = Date.now(); mark(D);
  } catch (e) {
    if (n !== seq || !bg.isConnected) return;
    err = t("err", { e: e.message });
    if (!e.net) D = null;                                 // сервер отказал (права, вход) — прежние статусы не показываем
  }
  paint(bg);
}

// ---------- действия: в отдельном окне — в главном окне пульта (оно рядом, чат не блокируется) ----------
function main() { return POP_KIND && window.opener && !window.opener.closed ? window.opener : window; }
function run(fn) {
  const w = main();
  if (w === window) close(); else w.focus();
  Promise.resolve().then(() => fn(w)).catch((e) => toast(e.message, 4000));
}
function openTask(id) {
  run(async (w) => { await w.part("tasks"); const x = (await w.tasksLoad()).find((y) => y.id === id); return x ? w.taskSheet(x) : w.toast(t("gone"), 3500); });
}

function stop(bg) { (bg?._timers || []).forEach((x) => clearInterval(x)); if (bg) { bg._timers = []; bg._off?.(); } }
export function close() {
  const bg = document.querySelector(".ov-bg"); if (!bg) return;
  const inside = bg.contains(document.activeElement);
  stop(bg); bg.remove();
  if (inside) document.getElementById("navOv")?.focus({ preventScroll: true });   // фокус — туда, откуда пришли
}

export async function open() {
  close(); css();
  const bg = document.createElement("div"); bg.className = "ov-bg"; bg.setAttribute("role", "dialog");
  document.body.append(bg);
  await dictReady;
  const pop = !POP_KIND && split() && !tg?.initData;      // вынос в окно — на компьютере, не в Telegram
  bg.setAttribute("aria-label", t("title"));
  if (POP_KIND === "overview") document.title = t("title") + " — " + brandName();
  bg.innerHTML = `<div class="ov"><div class="ov-h"><h2>${esc(t("title"))}</h2><span class="at"></span>
      <button class="icon" type="button" data-a="re" aria-label="${esc(t("btn.re"))}" title="${esc(t("btn.re"))}">${ic("refresh")}</button>
      ${pop ? `<button class="icon" type="button" data-a="pop" aria-label="${esc(t("btn.pop"))}" title="${esc(t("btn.pop"))}">${ic("ext")}</button>` : ""}
      ${POP_KIND ? "" : `<button class="icon" type="button" data-a="x" aria-label="${esc(t("btn.x"))}" title="${esc(t("btn.x"))}">${ic("x")}</button>`}</div>
    <div class="ov-err" id="ovErr" role="alert" hidden></div>
    <div class="ov-sum" id="ovSum" role="group" aria-label="${esc(t("sum"))}"></div>
    <section class="ov-card" id="ovAtt"></section>
    <div class="ov-grid"><section class="ov-card" id="ovDec"></section><section class="ov-card" id="ovBlk" hidden></section>
      <section class="ov-card" id="ovRun"></section><section class="ov-card" id="ovStop"></section>
      <section class="ov-card" id="ovSpend"></section><section class="ov-card" id="ovRec"></section></div>
    <section class="ov-card" id="ovDeps"></section>
    <section id="ovSecs"></section><section class="ov-card" id="ovEv"></section><footer class="ov-foot" id="ovFoot"></footer></div>`;
  const onKey = (e) => { if (e.key === "Escape" && !POP_KIND && !document.querySelector(".sheet-bg") && bg.isConnected) close(); };
  document.addEventListener("keydown", onKey);                     // Esc — где бы ни был фокус
  bg._off = () => document.removeEventListener("keydown", onKey);
  bg.addEventListener("pointermove", (e) => hover(bg, e));
  bg.addEventListener("focusin", (e) => hover(bg, e));
  bg.addEventListener("click", (e) => click(bg, e));
  paint(bg);
  bg.querySelector("h2").tabIndex = -1; bg.querySelector("h2").focus({ preventScroll: true });
  await load(bg);
  bg._timers = [setInterval(() => paint(bg), TICK), setInterval(() => document.hidden || load(bg), RELOAD)];
}

function click(bg, e) {
  const b = e.target.closest("[data-a]"); if (!b) return;
  const a = b.dataset.a;
  if (a === "x") return close();
  if (a === "re") return load(bg);
  if (a === "pop") { window.open("/w/overview", "_blank"); return close(); }
  if (a === "f") { S.filter = S.filter === b.dataset.f ? "" : b.dataset.f; return paint(bg); }
  if (a === "it") { const k = b.dataset.k; S.open.has(k) ? S.open.delete(k) : S.open.add(k); return paint(bg); }
  if (a === "sec") { const s = b.dataset.s; S.secs.has(s) ? S.secs.delete(s) : S.secs.add(s); return paint(bg); }
  if (a === "more") { const m = b.dataset.m; S.more.has(m) ? S.more.delete(m) : S.more.add(m); return paint(bg); }
  if (a === "col") return colTip(bg, b);
  if (a === "w") return run((w) => w.openSession(b.dataset.w));
  if (a === "task") return openTask(b.dataset.t);
  if (a === "tasks") return run((w) => w.part("tasks").then(() => w.tasksOpen()));
  if (a === "spend") return run((w) => w.part("spend").then((m) => m.open("7d")));
  if (a === "go") return run((w) => w.go(b.dataset.g));
}
function colTip(bg, b) {                                  // столбик расхода: сумма за день — строкой под графиком
  bg.querySelectorAll(".ov-cols button.on").forEach((x) => x.classList.remove("on"));
  b.classList.add("on");
  const tip = bg.querySelector("#ovTip"); if (tip) tip.textContent = b.getAttribute("aria-label");
}
function hover(bg, e) {                                   // линия истории: перекрестие и значение ближайшей точки
  const col = e.target.closest?.(".ov-cols button");
  if (col && e.type === "focusin") return colTip(bg, col);
  const sp = e.target.closest?.(".ov-sp"), h = sp && HIST[sp.dataset.sp]; if (!h) return;
  const r = sp.getBoundingClientRect();
  const f = e.type === "focusin" ? 1 : Math.max(0, Math.min(1, (e.clientX - r.left) / (r.width || 1)));
  const ts = h[0][0] + f * (h[h.length - 1][0] - h[0][0]);
  const p = h.reduce((best, q) => (Math.abs(q[0] - ts) < Math.abs(best[0] - ts) ? q : best), h[0]);
  const x = ((p[0] - h[0][0]) / ((h[h.length - 1][0] - h[0][0]) || 1)) * 100;
  sp.querySelector(".x")?.remove(); sp.querySelector(".cur")?.remove();
  sp.insertAdjacentHTML("beforeend", `<i class="x" style="left:${x}%"></i>`);
  const tip = [...bg.querySelectorAll("[data-tip]")].find((x) => x.dataset.tip === sp.dataset.sp);
  if (tip) tip.textContent = t("d.at", { v: num(p[1]), at: exact(p[0]) });
}

// ---------- пункт меню и красная точка (только владельцу; опрос раз в 5 минут) ----------
let bad = 0;
function mark(d) {
  if (d?.counts) bad = d.counts.bad || 0;
  document.documentElement.dataset.ov = bad ? "bad" : "";
  const b = document.getElementById("navOv");
  if (b) { const l = t("title") + (bad ? " · " + t("s.bad") + ": " + bad : ""); b.title = l; b.setAttribute("aria-label", l); }
}
function poll() {
  if (SIM.on || document.hidden || Date.now() - polledAt < POLL) return;
  polledAt = Date.now();                                  // при сбое — следующая попытка через 5 минут
  api("/api/overview?brief=1").then(mark).catch(() => {});
}
export function init() {
  if (meta?.role !== "owner" || FOCUS || SLINK || POP_KIND) return;
  css();
  let b = document.getElementById("navOv");
  if (!b) {
    b = document.createElement("button"); b.type = "button"; b.id = "navOv"; b.className = "nav-new nav-row";
    document.getElementById("navToday").before(b);                       // первым пунктом меню владельца
    b.addEventListener("click", () => { navOpen(false); open(); });
    const away = (e) => {                                                  // переход из меню — «Обзор» уступает место
      if (document.querySelector(".ov-bg") && !POP_KIND && !e.target.closest("#navOv, [data-nmore], [data-npin]") && e.target.closest(GO_AWAY)) close();
    };
    document.getElementById("nav").addEventListener("click", away);
    document.getElementById("rail")?.addEventListener("click", away);
    setInterval(poll, 60000);
    document.addEventListener("visibilitychange", poll);
  }
  dictReady.then(() => { b.innerHTML = ic("pulse") + `<span>${esc(t("title"))}</span>`; mark(null); });
  poll();
}
