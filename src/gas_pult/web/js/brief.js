// Утренний брифинг первого лица (GAS-18) — часть интерфейса по требованию (#191): ядро держит кнопку «Брифинг»,
// пункт в «⋯» и в «Настройках»; этот код грузится при первом нажатии.
// Владелец 18.11: один экран телефона, у каждой строки — источник-ссылка. Первый вход — выбор источников и времени
// («что хотят подключить — всегда должна быть такая возможность»), потом — короткий тур (как в админке и сканере TGI).
// Владелец 21.11: «понятно с первого взгляда» (ориентиры — Things 3 «Today», Linear Inbox, «Напоминания»): сверху
// итог одной строкой, затем группы «Ждут вашего Да» → «Сегодня» → «Сделано» (свёрнуто) и «Не выполнено»;
// пустая группа не показывается, кроме «Ждут вашего Да»; длинное — «…», раскрывается нажатием.

const KIND_IC = { mail: "mail", calendar: "cal", github: "code", linear: "tasks", pult: "home", handoff: "book", msg: "chat" };
const DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
const EVERY_T = { workdays: "Рабочие дни", daily: "Каждый день", custom: "Выбрать дни" };
const BLOCKS = [["done", "Сделано", "check"], ["failed", "Не выполнено", "warn"]];   // идут после «Ждут вашего Да» и «Сегодня»
const TIME = /^((?:\d{1,2}:\d{2}(?:–\d{1,2}:\d{2})?)|весь день) · /;   // «10:00–10:30 · Планёрка» → время слева
let D = null;                                         // ответ /api/brief: {brief, sel, schedule, avail, tour, offer}
const dayWords = (s) => {                             // «2026-12-18» → «18 декабря»; год — если до даты больше полугода
  const d = /^\d{4}-\d{2}-\d{2}$/.test(s || "") ? new Date(s + "T12:00:00") : NaN; if (isNaN(d)) return String(s || "");
  return d.toLocaleDateString("ru-RU", { day: "numeric", month: "long" }) + (Math.abs(d - Date.now()) > 180 * 864e5 ? " " + d.getFullYear() : "");
};

const css = document.createElement("style");
css.textContent = `
body:has(.brief-bg) .notices { z-index: 61; }   /* сообщения («Сохранено») — поверх брифинга (Gemini 20.11) */
.brief-bg { position: fixed; inset: 0; z-index: 60; background: var(--bg-canvas); overflow-y: auto; overscroll-behavior: contain; }
.brief { max-width: 780px; margin: 0 auto; padding: 8px 16px calc(32px + env(safe-area-inset-bottom)); color: var(--text-primary); }   /* как абзацы ленты */
.brief .bh { display: flex; align-items: center; gap: 6px; }
.brief .bh h2 { flex: 1; margin: 0; font-size: 20px; }
.brief .bh small { color: var(--text-muted); font-weight: 400; font-size: 13px; margin-left: 6px; }
.brief .bl { margin: 10px 0 6px; font-size: 18px; font-weight: 600; line-height: 1.35; }   /* итог — крупно, без плашки */
.brief .bl small { display: block; margin-top: 2px; font-size: 13px; font-weight: 400; color: var(--text-muted); }
.brief .grp { margin-top: 22px; }
.brief .grp > h3[data-gf] { cursor: pointer; min-height: 32px; user-select: none; }
.brief .grp > h3[data-gf]::after { content: ""; flex: none; margin-left: auto; width: 7px; height: 7px; border-right: 2px solid var(--text-muted); border-bottom: 2px solid var(--text-muted); transform: rotate(45deg); transition: transform .15s; }
.brief .grp.gf-off > h3[data-gf]::after { transform: rotate(-45deg); }
.brief .grp.gf-off > :not(h3) { display: none; }
.brief h3 { display: flex; align-items: center; gap: 8px; margin: 0 0 6px; font-size: 15px; font-weight: 600; line-height: 22px; color: var(--text-primary); }
.brief h3 .i { width: 18px; height: 18px; color: var(--text-secondary); }
.brief h3 .n { font-weight: 400; color: var(--text-muted); }
.brief .grp.warn h3, .brief .grp.warn h3 .i { color: var(--status-approval); }
.brief ul { list-style: none; margin: 0; padding: 0; }
.brief li { display: flex; align-items: center; gap: 10px; min-height: 44px; padding: 4px 0; border-bottom: 1px solid var(--border-subtle); font-size: 15px; line-height: 22px; }
.brief li:last-child { border-bottom: 0; }
.brief .tm { flex: none; width: 52px; font-variant-numeric: tabular-nums; font-weight: 600; }
.brief .tm small { display: block; font-size: 13px; font-weight: 400; line-height: 16px; color: var(--text-muted); }
.brief .tx { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; cursor: pointer; }
.brief .tx.open { white-space: normal; }
.brief .why { color: var(--status-approval); }
.brief .src { flex: none; display: inline-flex; align-items: center; gap: 4px; max-width: 40%; font-size: 13px; color: var(--text-muted); text-decoration: none; }
.brief .src .lb { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.brief .src .i { width: 14px; height: 14px; flex: none; }
.brief a.src:hover { color: var(--accent-primary); }
.brief .tochat { flex: none; display: grid; place-items: center; width: 44px; height: 44px; border: 0; border-radius: var(--radius-sm); background: none; color: var(--text-muted); cursor: pointer; }
.brief .tochat:hover { color: var(--accent-primary); background: var(--bg-subtle); }
.brief .dec { border: 1px solid var(--border-subtle); border-radius: var(--radius-md); padding: 12px 14px 10px; margin-top: 8px; background: var(--bg-surface); }
.brief .dec.hot { border-color: color-mix(in srgb, var(--status-approval) 45%, var(--border-subtle)); }   /* Gemini №14: без грязной заливки */
.brief .dt { font-size: 15px; line-height: 22px; overflow-wrap: anywhere; }                       /* на пункт отвечают «Да» — он виден весь */
.brief .dt.clip { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 6; overflow: hidden; cursor: pointer; }
.brief .dec.open .dt.clip { display: block; }
.brief .dec .rd { display: inline-flex; align-items: center; min-height: 44px; padding: 0; border: 0; background: none; color: var(--accent-primary); font: inherit; font-size: 14px; cursor: pointer; }
.brief .tag { display: inline-block; margin-right: 6px; padding: 0 6px; border-radius: 6px; font-size: 12px; line-height: 20px; font-weight: 600; vertical-align: 1px;
  color: var(--status-approval); background: var(--status-approval-bg); }
.brief .meta { display: flex; align-items: center; gap: 4px; margin-top: 4px; font-size: 13px; color: var(--text-muted); min-width: 0; }
.brief .meta .src { max-width: none; }
.brief .dec .meta { flex-wrap: wrap; gap: 2px 12px; white-space: normal; }    /* что сделает «Да» — тоже без «…» */
.brief .acts { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 8px; }
.brief .acts .btn { flex: none; width: auto; min-height: 44px; padding: 6px 14px; }
.brief .dec .acts .btn.quiet { background: transparent; color: var(--text-secondary); font-weight: 500; }   /* «Нет / Позже / В чат» — тихие */
.brief .dec .acts .btn.quiet:hover { background: var(--bg-subtle); color: var(--text-primary); }
.brief .dec .acts [data-a=yes] { min-width: 72px; }
.brief .calm { display: flex; align-items: center; gap: 8px; min-height: 44px; color: var(--text-secondary); font-size: 15px; }
.brief .calm .i { width: 18px; height: 18px; color: var(--status-success); }
.brief details.fold > summary { list-style: none; cursor: pointer; }
.brief details.fold > summary::-webkit-details-marker { display: none; }
.brief details.fold > summary h3 { min-height: 44px; margin: 0; }
.brief details.fold > summary .chev { margin-left: auto; transition: transform .15s; }
.brief details.fold[open] > summary .chev { transform: rotate(180deg); }
.brief .more { font-size: 13px; color: var(--text-muted); margin-top: 6px; }
.brief summary.more { display: flex; align-items: center; min-height: 44px; margin: 0; color: var(--accent-primary); font-size: 14px; }   /* нажимается — видно */
.brief .off { margin-top: 24px; font-size: 13px; color: var(--text-muted); overflow: hidden; white-space: nowrap; text-overflow: ellipsis; cursor: pointer; }
.brief .off.open { white-space: normal; }
@media (max-width: 600px) {                          /* телефон: цели нажатия 44 px, источник — значком */
  .brief .acts .btn { min-height: 44px; }
  .brief .tochat { width: 44px; height: 44px; margin-right: -8px; }
  .brief li .src .lb { display: none; }
  .brief li .src { min-width: 28px; min-height: 44px; justify-content: center; }
}
.brief.bpick label { display: flex; align-items: center; gap: 10px; padding: 9px 0; border-bottom: 1px solid var(--border-subtle); font-size: 15px; }
.brief.bpick label small { display: block; color: var(--text-muted); font-size: 12px; }
.brief.bpick label.dis { color: var(--text-muted); }
.brief.bpick input[type=checkbox] { width: 20px; height: 20px; accent-color: var(--accent-primary); }
.brief.bpick .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 8px 0; }
.brief.bpick input[type=time] { font: inherit; padding: 8px 10px; border-radius: var(--radius-sm); border: 1px solid var(--border-subtle); background: var(--bg-surface); color: var(--text-primary); }
.brief .seg button { flex: 1; }
.brief .days button { min-width: 40px; }
.brief .empty { color: var(--text-muted); font-size: 14px; padding: 6px 0; }
`;
document.head.append(css);

const srcHtml = (s) => {
  const inner = ic(KIND_IC[s.kind] || "ext") + `<span class="lb">${esc(s.label)}</span>`, t = ` title="${esc(s.label)}"`;
  return s.url ? `<a class="src" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer"${t} aria-label="Источник: ${esc(s.label)}">${inner}</a>` : `<span class="src"${t}>${inner}</span>`;
};
// Строки разработки (PR GitHub, HANDOFF.md) — разработчику (Gemini №14 [У]); у остальных — письма, встречи, задачи
const devOnly = (r) => !dev() && ["github", "handoff"].includes(r.source?.kind);
// Каждый пункт — «В чат»: новый чат, пункт и источник уже в поле ввода (владелец 21.11: «сразу вход в чат»)
let ROWS = [];
// строка группы — одна строка: [время] текст (длинное — «…», нажатие раскрывает) · источник · «В чат»
const rowHtml = (r, timed) => {
  const m = timed && String(r.text).match(TIME), [a, z] = m ? m[1].split("–") : [];
  const tx = m ? r.text.slice(m[0].length) : r.text;
  return `<li>${m ? `<span class="tm">${esc(a)}${z ? `<small>${esc(z)}</small>` : ""}</span>` : ""}<span class="tx" data-more>${esc(tx)}${r.why ? `<span class="why"> · ${esc(r.why)}</span>` : ""}</span>${srcHtml(r.source)}<button class="tochat" data-chat="${ROWS.push(r) - 1}" title="Продолжить в чате" aria-label="Продолжить в чате">${ic("chat", "s16")}</button></li>`;
};
// решение — карточка: метка категории («[деньги] …») — плашкой, текст — весь, источник и что сделает «Да» — мелко. Длинный
// текст — первые строки и видимая кнопка «Прочитать полностью» (владелец 30.12: «иметь возможность его полностью прочитать»)
const FULL = 280, readLb = (tx, on) => (on ? "Свернуть" : `Прочитать полностью · ${tx.length.toLocaleString("ru")} зн.`);
const decHtml = (r, n) => {
  const m = String(r.text).match(/^\[([^\]]{1,20})\]\s*/), tx = m ? r.text.slice(m[0].length) : r.text, long = tx.length > FULL;
  return `<div class="dec${r.cat ? " hot" : ""}" data-n="${n}" data-k="${esc(r.key)}"${long ? " data-more" : ""}><div class="dt${long ? " clip" : ""}">${m ? `<span class="tag">${esc(m[1])}</span>` : ""}${esc(tx)}</div>
    ${long ? `<button type="button" class="rd" data-rd="${tx.length}" aria-expanded="false">${readLb(tx)}</button>` : ""}
    <div class="meta">${srcHtml(r.source)}${r.yes ? `<span class="yes">Да — ${esc(r.yes)}</span>` : ""}</div>
    <div class="acts">${r.act ? `<button class="btn sm" data-a="yes">Да</button>` : ""}<button class="btn quiet sm" data-a="no">Нет</button><button class="btn quiet sm" data-a="later">Позже</button><button class="btn quiet sm" data-a="chat">В чат</button></div></div>`;
};
// Календарь подключили уже после выбора источников: сам он не включается (события уйдут и в утреннюю сводку) — спрашиваем
// один раз, там же, где события и появятся (владелец 01.01: «подключение вроде бы есть», а здесь его не видно)
const offerHtml = () => {
  const t = (D.offer || []).map((c) => D.avail?.cal_titles?.[c] || c); if (!t.length) return "";
  return `<section class="grp" data-group="offer"><div class="dec"><div class="dt">${esc(t.length > 1 ? "Подключены календари: " + t.join(", ") : `Календарь ${t[0]} подключён`)}. Показывать события здесь и в утренней сводке?</div>
    <div class="acts"><button class="btn sm" data-of="yes">Показывать</button><button class="btn quiet sm" data-of="no">Не нужно</button></div></div></section>`;
};
const count = (b, k) => (b[k]?.length || 0) + (b.more?.[k] || 0);
const moreHtml = (b, k) => (b.more?.[k] ? `<div class="more">…и ещё ${b.more[k]}</div>` : "");
const chatText = (r) => [r.text, "Источник: " + (r.source?.label || "") + (r.source?.url ? " " + r.source.url : ""), r.why].filter(Boolean).join("\n") + "\n";

function frame() {
  document.querySelector(".brief-bg")?.remove();
  const bg = document.createElement("div"); bg.className = "brief-bg"; bg.setAttribute("role", "dialog"); bg.setAttribute("aria-label", "Сегодня");
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape" && !document.querySelector(".driver-popover")) close(); });
  document.body.append(bg);
  return bg;
}
function close() { document.querySelector(".brief-bg")?.remove(); }
const head = (title, sub, btns = "") => `<div class="bh"><h2>${esc(title)}${sub ? `<small>${esc(sub)}</small>` : ""}</h2>${btns}
  <button class="icon" data-bx aria-label="Закрыть «Сегодня»">${ic("x")}</button></div>`;

// «Сегодня» открывается сразу (владелец 21.11: «без ожидания — заранее загружен, потом обновляется»): панель
// заранее забирает брифинг (prefetch, ядро — через несколько секунд после загрузки); открыли — показываем готовый
// и тихо спрашиваем свежий: сервер отдаёт готовый сразу, а свежий собирает в фоне (webapp.brief_get).
let ready = null;                                     // идущий запрос prefetch
export function prefetch() {
  if (D || ready) return ready;
  return ready = api("/api/brief").then((d) => { D = d; }, () => {}).finally(() => { ready = null; });
}

export async function briefOpen(mode) {
  const bg = frame();
  if (ready && !D && mode !== "fresh") await ready;
  if (D?.sel?.chosen && D.brief && mode !== "fresh" && mode !== "prefs") {
    briefView(bg);
    return later(bg, 0);
  }
  bg.innerHTML = `<div class="brief">${head("Сегодня", "собираю…")}<div class="empty">Читаю почту, календарь и задачи — несколько секунд.</div></div>`;
  bg.querySelector("[data-bx]").onclick = close;
  try { D = await api("/api/brief" + (mode === "fresh" ? "?fresh=1" : "")); } catch (e) { close(); return toast("Сегодня: " + e.message, 4500); }
  if (mode === "prefs" || !D.sel?.chosen) return pickView(bg, !D.sel?.chosen);
  briefView(bg);
  if (D.stale) later(bg, 1);
}

// тихое обновление открытого экрана: перерисовываем, только если что-то изменилось и человек не в туре и не в
// настройке; сервер собирает свежий в фоне — второй вопрос через несколько секунд
function later(bg, n) {
  setTimeout(() => api("/api/brief").then((d) => {
    if (!bg.isConnected || !bg.querySelector(".bl")) return;
    const changed = JSON.stringify([d.brief, d.offer]) !== JSON.stringify([D.brief, D.offer]);
    D = d;
    if (changed && !document.querySelector(".driver-popover")) briefView(bg);
    if (d.stale && n < 3) later(bg, n + 1);
  }, () => {}), n ? 6000 : 300);
}

function briefView(bg) {
  const b = { ...D.brief }, at = (b.at || "").slice(11, 16); ROWS = [];
  const reading = new Set([...bg.querySelectorAll(".dec.open")].map((x) => x.dataset.k));   // раскрытый человеком пункт переживает тихое обновление
  for (const [k] of BLOCKS) if (b[k]) b[k] = b[k].filter((r) => !devOnly(r));
  b.decisions = (b.decisions || []).filter((r) => !devOnly(r)); if (b.today) b.today = b.today.filter((r) => !devOnly(r));
  const nd = b.decisions.length;                     // заголовок сервера считает и скрытые строки — число по видимым
  if (nd !== (D.brief.decisions || []).length) b.headline = String(b.headline || "").replace(/(\d+)\s+решени[а-я]*/, nd + " " + plural(nd, ["решение", "решения", "решений"]));
  const nt = count(b, "today"), ndone = count(b, "done"), nf = count(b, "failed");
  // итог: первое предложение — крупно, остальное — мелко; «Решений от вас не ждут» уже сказано в группе — не повторяем
  let [h1, ...h2] = String(b.headline || "").split(/(?<=\.)\s+/);
  if (!nd && /^(Решений от вас не ждут|Ждут вас 0 )/.test(h1) && h2.length) h1 = h2.shift();
  const off = (b.sources || []).filter((s) => s.state === "error" || s.state === "none");
  bg.innerHTML = `<div class="brief">${head("Сегодня", at && "на " + at,
      `<button class="icon" data-btour aria-label="Тур по брифингу">${ic("help")}</button><button class="icon" data-bprefs aria-label="Источники и время" data-tour="brief-prefs">${ic("settings")}</button><button class="icon" data-bfresh aria-label="Обновить">${ic("refresh")}</button>`)}
    <section class="grp att" id="attBox" data-group="att" hidden></section>
    <section class="grp decide" id="decideBox" data-group="decide" hidden></section>
    <div class="bl" data-tour="brief-head">${esc(h1)}${h2.length ? `<small>${esc(h2.join(" "))}</small>` : ""}</div>
    <section class="grp" data-group="decisions" data-tour="brief-decisions">${nd
      ? `<h3>${ic("help")}Ждут вашего Да <span class="n">${nd}</span></h3>${b.decisions.map(decHtml).join("")}`
      : `<div class="calm">${ic("check")}Решений от вас не ждут</div>`}</section>
    ${offerHtml()}
    ${nt ? `<section class="grp" data-group="today" data-tour="brief-today"><h3>${ic("cal")}Сегодня <span class="n">${nt}</span></h3><ul>${b.today.map((r) => rowHtml(r, true)).join("")}</ul>${moreHtml(b, "today")}</section>` : ""}
    ${ndone ? `<section class="grp" data-group="done"><details class="fold" data-tour="brief-done"><summary><h3>${ic("check")}Сделано <span class="n">${ndone}</span>${ic("chev", "chev")}</h3></summary>
      <ul>${b.done.map((r) => rowHtml(r)).join("")}</ul>${moreHtml(b, "done")}</details></section>` : ""}
    ${nf ? `<section class="grp warn" data-group="failed" data-tour="brief-failed"><h3>${ic("warn")}Не выполнено <span class="n">${nf}</span></h3><ul>${b.failed.map((r) => rowHtml(r)).join("")}</ul>${moreHtml(b, "failed")}</section>` : ""}
    <section class="grp subs" id="subsBox" data-group="subs"></section>
    ${off.length ? `<div class="off" data-more>Не подключено: ${off.map((s) => esc(s.label + (s.note ? " — " + s.note : ""))).join("; ")}</div>` : ""}
  </div>`;
  bg.querySelector("[data-bx]").onclick = close;
  bg.querySelector("[data-bprefs]").onclick = () => pickView(bg, false);
  bg.querySelector("[data-bfresh]").onclick = () => briefOpen("fresh");
  bg.querySelector("[data-btour]").onclick = () => briefTour();
  bg.querySelectorAll(".dec [data-a]").forEach((x) => { x.onclick = () => (x.dataset.a === "chat" ? (close(), chatWith(chatText(b.decisions[+x.closest(".dec").dataset.n])))
    : act(bg, b.decisions[+x.closest(".dec").dataset.n], x.dataset.a)); });
  bg.querySelectorAll("[data-of]").forEach((x) => { x.onclick = () => calOffer(bg, x.dataset.of); });
  bg.querySelectorAll("[data-chat]").forEach((x) => { x.onclick = () => { close(); chatWith(chatText(ROWS[+x.dataset.chat])); }; });
  bg.querySelectorAll("[data-more]").forEach((x) => { x.onclick = (e) => {
    const rd = x.querySelector("[data-rd]"); if (e.target.closest("a, button") && !e.target.closest("[data-rd]")) return;
    const on = x.classList.toggle("open"); if (rd) { rd.textContent = readLb({ length: +rd.dataset.rd }, on); rd.setAttribute("aria-expanded", on); }
  }; });
  bg.querySelectorAll(".dec .dt.clip").forEach((t) => {      // влез целиком (широкий экран) — кнопка не нужна
    const card = t.closest(".dec"), rd = card.querySelector(".rd");
    if (t.scrollHeight <= t.clientHeight + 1) { t.classList.remove("clip"); rd.remove(); } else if (reading.has(card.dataset.k)) rd.click();
  });
  if (!D.tour) briefTour();                            // первый брифинг — тур сам, дальше — по «?»
  gfWire(bg);
  subsLoad(bg);
  decideLoad(bg);
  attLoad(bg);
}

// «Показывать» — события собираются несколько секунд: экран остаётся на месте и дополняется сам
async function calOffer(bg, yes) {
  const box = bg.querySelector('[data-group="offer"]'), names = D.offer || [];
  box?.querySelectorAll("button").forEach((x) => { x.disabled = true; });
  try { await api("/api/brief/prefs", { offer: yes, names }); } catch (e) {
    box?.querySelectorAll("button").forEach((x) => { x.disabled = false; });
    return toast("Не сохранилось: " + e.message, 4500);
  }
  D.offer = [];
  if (yes !== "yes") { box?.remove(); return toast("Не показываю. Включить можно в настройках «Сегодня»", 4000); }
  if (box) box.innerHTML = `<div class="calm">${ic("cal")}Собираю события…</div>`;
  try { D = await api("/api/brief"); } catch (e) { box?.remove(); return toast("События пока не загрузились — обновите «Сегодня»", 4500); }
  if (bg.isConnected && bg.querySelector(".bl")) briefView(bg);
}

// «Решить сегодня» (владелец 27.11, GAS-60): первым — что ждёт владельца из поручений штаба (/api/tracks, owner):
// самые старые сверху, сколько ждёт; только чтение. Пусто — блока нет. Видны первые DEC_MAX, остальные — под «…и ещё N»
// (01.01: сотня строк закрывала весь экран); «готово» ждёт только приёмки — после того, что ждёт решения.
const DEC_CSS = `.brief .decide ol { list-style: none; margin: 0; padding: 0; }
.brief .decide li { display: flex; gap: 10px; align-items: baseline; padding: 6px 0; border-top: 1px solid var(--border-subtle); }
.brief .decide li b { flex: 1; min-width: 0; font-weight: 500; overflow-wrap: anywhere; }
.brief .decide li .a { flex: none; font-size: calc(13px * var(--fz, 1)); color: var(--text-secondary); }
.brief .decide li.old .a { color: var(--status-error, #C2361A); font-weight: 600; }`;
const DEC_MAX = 5;
const foldHtml = (n, rest) => (n > 0 ? `<details class="fold"><summary class="more">…и ещё ${n}${ic("chev", "chev")}</summary>${rest()}</details>` : "");   // длинный список — под нажатием
const decAge = (h) => (h < 1 ? "меньше часа" : h < 24 ? `${Math.floor(h)} ч` : `${Math.floor(h / 24)} дн.`);
async function decideLoad(bg) {
  const box = bg.querySelector("#decideBox"); if (!box) return;
  let d; try { d = await api("/api/tracks"); } catch (e) { return; }
  const made = (t) => t.state === "готово", list = (d.tasks || []).filter((t) => t.owner).sort((a, b) => made(a) - made(b) || b.age_h - a.age_h);
  if (!list.length) return;
  if (!document.getElementById("decCss")) document.head.insertAdjacentHTML("beforeend", `<style id="decCss">${DEC_CSS}</style>`);
  const ol = (xs) => `<ol>${xs.map((t) => `<li class="${t.age_h >= 24 ? "old" : ""}"><b>${esc(t.what)}</b><span class="a">ждёт ${esc(decAge(t.age_h))}</span></li>`).join("")}</ol>`;
  box.innerHTML = `<h3>${ic("warn")}Решить сегодня <span class="n">${list.length}</span></h3>${ol(list.slice(0, DEC_MAX))}${foldHtml(list.length - DEC_MAX, () => ol(list.slice(DEC_MAX)))}`;
  box.hidden = false;
}

// «Требует действия» (#1020, срез 21.12): только отклонения — просрочено, срок сегодня, примите результат, нет ответа
// дольше двух суток (/api/attention, attention.py). У пункта одно имя, срок или проверка и четыре действия; пусто —
// одна спокойная строка. «Напомнить» готовит текст — отправляет владелец сам; «Готово» и «Перенести» идут теми же
// адресами, что карточки «Поручений» и задач.
const ATT_CSS = `.brief .att ul { list-style: none; margin: 0; padding: 0; }
.brief .att li { display: block; min-height: 0; padding: 8px 0; border-top: 1px solid var(--border-subtle); }
.brief .att .ah { display: flex; gap: 8px; align-items: baseline; }
.brief .att .ah b { flex: 1; min-width: 0; font-weight: 500; overflow-wrap: anywhere; }
.brief .att .tag.overdue, .brief .att .tag.no_reply { color: var(--status-danger); background: var(--status-danger-bg, color-mix(in srgb, var(--status-danger) 12%, transparent)); }
.brief .att .acts .btn.sm { min-height: 44px; }
.brief .att .am { margin-top: 2px; font-size: calc(13px * var(--fz, 1)); color: var(--text-muted); }
.brief .att .am .who { color: var(--text-secondary); font-weight: 500; }
.brief .att .acts { margin-top: 6px; }
.brief .att .calm, .brief .att .sys { font-size: calc(13px * var(--fz, 1)); color: var(--text-muted); margin: 6px 0 0; }
.brief .att textarea { width: 100%; min-height: 96px; box-sizing: border-box; }`;
const ATT_MAX = 7;
const attWhen = (i) => (i.reason === "no_reply" ? `ответа нет ${i.silent_h >= 48 ? Math.floor(i.silent_h / 24) + " дн." : Math.round(i.silent_h) + " ч"}`
  : i.due ? "срок " + dayWords(i.due) : i.check ? "проверить " + dayWords(i.check) : "");
const attRow = (i) => `<li data-k="${esc(i.key)}"><div class="ah"><span class="tag ${esc(i.reason)}">${esc(i.label || "")}</span><b>${esc(i.title)}</b></div>
  <div class="am"><span class="who">${esc(i.who)}</span>${attWhen(i) ? " · " + esc(attWhen(i)) : ""}</div>
  <div class="acts"><button class="btn sm" data-aa="done">Готово</button><button class="btn quiet sm" data-aa="remind">Напомнить</button><button class="btn quiet sm" data-aa="move">Перенести</button>${i.chat ? `<button class="btn quiet sm" data-aa="chat">Открыть чат</button>` : ""}</div></li>`;
async function attLoad(bg) {
  const box = bg.querySelector("#attBox"); if (!box) return;
  if (!document.getElementById("attCss")) document.head.insertAdjacentHTML("beforeend", `<style id="attCss">${ATT_CSS}</style>`);
  let d; try { d = await api("/api/attention"); } catch (e) { return; }
  const list = d.deviations || [], sys = d.system || {}, by = (k) => list.find((x) => x.key === k), ul = (xs) => `<ul>${xs.map(attRow).join("")}</ul>`;
  box.innerHTML = `<h3>${ic("warn")}Требует действия${list.length ? ` <span class="n">${list.length}</span>` : ""}</h3>`
    + (list.length ? ul(list.slice(0, ATT_MAX)) + foldHtml(list.length - ATT_MAX, () => ul(list.slice(ATT_MAX)))
      : `<div class="calm">${ic("check")}Просрочек нет, ответов никто не задерживает</div>`)
    + (sys.bugs_stale ? `<p class="sys">Отчёты об ошибках без движения больше 3 суток: ${sys.bugs_stale} — в «Задачах»</p>` : "")
    + (sys.agent_silent ? `<p class="sys">Поручения агентам без движения: ${sys.agent_silent} из ${sys.agent_open} — в «Задачах» → «Поручения»</p>` : "");
  box.hidden = false;
  box.querySelectorAll("[data-aa]").forEach((x) => { x.onclick = () => attAct(bg, by(x.closest("li").dataset.k), x.dataset.aa); });
}
async function attDone(i, then) {
  try {
    if (i.src === "task") await api("/api/tasks/update", { id: i.id, rev: i.rev || 0, status: "done" });
    else await api("/api/tracks/act", { id: i.id, act: "done", text: "" });
    toast("Готово", 2000); then();
  } catch (e) { toast("Не вышло: " + e.message, 4500); }
}
async function attMove(i, day, then) {
  try {
    if (i.src === "task") await api("/api/tasks/update", { id: i.id, rev: i.rev || 0, due: day });
    else await api("/api/attention/snooze", { key: i.key, until: day });   // у поручения команды срока нет: прячем пункт до даты
    toast((i.src === "task" ? "Срок: " : "Не покажу до ") + dayWords(day), 2500); then();
  } catch (e) { toast("Не вышло: " + e.message, 4500); }
}
function attAct(bg, i, a) {
  if (!i) return;
  const again = () => attLoad(bg);
  if (a === "done") return attDone(i, again);
  if (a === "chat") { const w = i.src === "task" ? i.chat : (sessions.find((x) => (x.wname || x.name) === i.chat) || {}).id; if (!w) return toast("Чата уже нет", 3000); close(); return openSession(w); }
  const li = bg.querySelector(`#attBox li[data-k="${CSS.escape(i.key)}"]`); if (!li) return;
  li.querySelector(".att-more")?.remove();
  if (a === "move") {
    const t = new Date(Date.now() + 86400e3), v = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
    li.insertAdjacentHTML("beforeend", `<div class="acts att-more"><input type="date" value="${v}" aria-label="Новый срок"><button class="btn sm" data-ok>Перенести</button></div>`);
    li.querySelector("[data-ok]").onclick = () => attMove(i, li.querySelector("input").value, again);
  } else {
    li.insertAdjacentHTML("beforeend", `<div class="att-more"><textarea aria-label="Черновик напоминания">${esc(i.draft || "")}</textarea><div class="acts"><button class="btn sm" data-copy>Скопировать</button><span class="am">Пульт сам ничего не отправляет — вставьте текст в чат с ${esc(i.who)}</span></div></div>`);
    li.querySelector("[data-copy]").onclick = () => navigator.clipboard.writeText(li.querySelector("textarea").value).then(() => toast("Скопировано", 1800), () => toast("Не скопировалось — выделите текст", 3000));
  }
}
// «Подписки и балансы» (владелец 27.11, GAS-60): сроки из реестров, неделя Claude, расход за сутки — только чтение
// (/api/deadlines, deadlines.py). «Осталось N дней», пороги 14 / 3 / 1, просроченное — красным; без даты — тоже в списке.
const SUBS_CSS = `.brief .subs ul { list-style: none; margin: 0; padding: 0; }
.brief .subs li { display: flex; gap: 10px; align-items: baseline; padding: 6px 0; border-top: 1px solid var(--border-subtle); }
.brief .subs li b { flex: 1; min-width: 0; font-weight: 500; overflow-wrap: anywhere; }
.brief .subs li .d { flex: none; font-size: calc(13px * var(--fz, 1)); color: var(--text-secondary); }
.brief .subs li small { display: block; font-size: calc(12px * var(--fz, 1)); color: var(--text-muted); font-weight: 400; }
.brief .subs .over .d, .brief .subs .d1 .d, .brief .subs .hot { color: var(--status-error, #C2361A); font-weight: 600; }
.brief .subs .d3 .d { color: var(--status-warning, #B45309); font-weight: 600; } .brief .subs .d14 .d { color: var(--status-warning, #B45309); }
.brief .subs .none .d { color: var(--text-muted); } .brief .subs p { margin: 4px 0; font-size: calc(13px * var(--fz, 1)); }`;
const subsDays = (x) => x.days == null ? "без даты" : x.days < 0 ? `просрочено ${-x.days} дн.` : x.days === 0 ? "сегодня" : `осталось ${x.days} дн.`;
async function subsLoad(bg) {
  const box = bg.querySelector("#subsBox"); if (!box) return;
  if (!document.getElementById("subsCss")) document.head.insertAdjacentHTML("beforeend", `<style id="subsCss">${SUBS_CSS}</style>`);
  let d; try { d = await api("/api/deadlines"); } catch (e) { box.remove(); return; }
  const red = d.items.filter((x) => x.level === "over" || x.level === "d1").length, c = d.claude;
  const reset = c?.reset ? new Date(c.reset * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
  box.innerHTML = `<h3>${ic("coin")}Подписки и балансы${red ? ` <span class="n">${red}</span>` : ""}</h3>`
    + (c ? `<p class="${c.passed >= 85 ? "hot" : ""}">Неделя подписки Claude: ${c.passed ? `пройдено ${c.passed} %` : "меньше 70 %"}${reset ? " · сброс " + esc(reset) : ""}</p>` : "")
    + (d.cost ? `<p>Расход по ценам API: ${esc(d.cost)}</p>` : "")
    + (d.items.length ? `<ul>${d.items.map((x) => `<li class="${x.level}"><b>${esc(x.what)}${x.balance && x.balance !== "—" ? `<small>Баланс: ${esc(x.balance)}</small>` : ""}${x.days == null && x.when && x.when !== "—" ? `<small>${esc(x.when)}</small>` : ""}</b><span class="d">${esc(subsDays(x))}</span></li>`).join("")}</ul>`
      : `<p>${d.configured ? "В реестрах сроков нет строк." : "Реестр сроков не подключён: config.toml → deadlines."}</p>`);
}

async function act(bg, r, a, sure = false) {
  try {
    const out = await api("/api/brief/act", { key: r.key, act: a, confirm: sure });
    if (out.ask) return confirmDanger(out.ask, () => act(bg, r, a, true), { danger: false });      // «Да» с действием — только после подтверждения
    if (out.url) open(out.url, "_blank", "noopener");
    if (out.window) { close(); await openSession(out.window); }
    if (out.done) toast(out.done, 3000);
    D.brief.decisions = D.brief.decisions.filter((x) => x.key !== r.key);
    D.brief.headline = out.headline || D.brief.headline;
    if (document.body.contains(bg)) briefView(bg);
  } catch (e) { toast("Не вышло: " + e.message, 4500); }
}

// ---------- выбор источников и времени: первый вход и «Настройки» → «Брифинг» ----------
function pickView(bg, first) {
  const av = D.avail || {}, sel = D.sel || {}, sch = D.schedule || { time: "07:30", every: "workdays", days: [0, 1, 2, 3, 4] };
  const on = (s) => (sel.sources || []).includes(s), chk = (c) => (c ? " checked" : "");
  const box = (b) => `<label><input type="checkbox" data-box="${esc(b.id)}"${chk((sel.boxes || []).includes(b.id))}><span>${b.gmail ? "Gmail" : "Почта"} · ${esc(b.id)}</span></label>`;
  const cal = (c) => `<label><input type="checkbox" data-cal="${esc(c)}"${chk((sel.calendars || []).includes(c))}><span>Календарь · ${esc(av.cal_titles?.[c] || c)}</span></label>`;
  const opt = (id, t, sub, ok) => `<label class="${ok ? "" : "dis"}"><input type="checkbox" data-src="${id}"${chk(ok && on(id))}${ok ? "" : " disabled"}><span>${t}<small>${sub}</small></span></label>`;
  let every = sch.every || "workdays", days = [...(sch.days || [0, 1, 2, 3, 4])];
  bg.innerHTML = `<div class="brief bpick">${head(first ? "Что показывать в «Сегодня»?" : "«Сегодня»: что, во сколько, откуда")}
    <p class="more">${first ? "Выберите, что подключить. Поменять можно всегда: «Настройки» → «Брифинг». " : ""}Письма и события читает код, а не модель; ничего не отправляется без вашего «Да».</p>
    <h3>${ic("mail")}Почта</h3>${(av.boxes || []).map(box).join("") || '<div class="empty">Ящик не подключён — «Подключения» → «Почта».</div>'}
    <h3>${ic("cal")}Календарь</h3>${(av.calendars || []).map(cal).join("") || `<div class="empty">Календарь не подключён — «Подключения» → «Календари»${(av.calkeys || []).length ? ": " + av.calkeys.filter((k) => !k.on).map((k) => esc(k.title)).join(", ") : ""}.</div>`}
    <h3>${ic("tasks")}Задачи и работа</h3>
    ${opt("pult", "Пульт", "окна, где Claude ждёт ответа, задачи, «Ждут «да»» из HANDOFF", true)}
    ${opt("linear", "Задачи Linear", av.linear ? "закрытые вчера и просроченные" : "нет ключа Linear", av.linear)}
    ${opt("github", "GitHub", av.github ? "слитые PR, красный CI, PR ждут решения" : "не задан digest_github в настройках", av.github)}
    ${opt("messengers", "Мессенджеры", (av.messengers || []).length ? "входящие за сутки: " + av.messengers.map((m) => esc(m.title)).join(", ") : "не подключены — «Подключения» → «Мессенджеры»", (av.messengers || []).length)}
    <h3>${ic("wait")}Когда присылать</h3>
    <div class="row"><input type="time" data-time value="${esc(sch.time || "07:30")}" aria-label="Время брифинга"><span class="more">ваш пояс: ${esc(tzName())}</span></div>
    <div class="row seg" role="group" aria-label="Периодичность">${Object.entries(EVERY_T).map(([k, t]) => `<button class="btn quiet sm" data-every="${k}">${t}</button>`).join("")}</div>
    <div class="row days" role="group" aria-label="Дни недели">${DAYS.map((d, i) => `<button class="btn quiet sm" data-day="${i}">${d}</button>`).join("")}</div>
    <div class="acts"><button class="btn" data-bsave>${first ? "Готово — показать брифинг" : "Сохранить"}</button></div></div>`;
  const paint = () => {
    bg.querySelectorAll("[data-every]").forEach((x) => { const o = x.dataset.every === every; x.classList.toggle("on", o); x.setAttribute("aria-pressed", o); });
    bg.querySelector(".days").hidden = every !== "custom";
    bg.querySelectorAll("[data-day]").forEach((x) => { const o = days.includes(+x.dataset.day); x.classList.toggle("on", o); x.setAttribute("aria-pressed", o); });
  };
  paint();
  bg.querySelector("[data-bx]").onclick = close;
  bg.querySelectorAll("[data-every]").forEach((x) => { x.onclick = () => { every = x.dataset.every; paint(); }; });
  bg.querySelectorAll("[data-day]").forEach((x) => { x.onclick = () => { const d = +x.dataset.day; days = days.includes(d) ? days.filter((y) => y !== d) : [...days, d].sort(); paint(); }; });
  bg.querySelector("[data-bsave]").onclick = async () => {
    const pick = (a) => [...bg.querySelectorAll(`[data-${a}]:checked`)].map((x) => x.dataset[a]);
    const boxes = pick("box"), calendars = pick("cal");
    const sources = [...pick("src"), ...(boxes.length ? ["mail"] : []), ...(calendars.length ? ["calendar"] : [])];
    if (every === "custom" && !days.length) return toast("Выберите хотя бы один день", 3000);
    try {
      await api("/api/brief/prefs", { sources, boxes, calendars, time: bg.querySelector("[data-time]").value || "07:30", every, days, tz: tzName() });
    } catch (e) { return toast("Не сохранилось: " + e.message, 4500); }
    toast("Сохранено", 2000);
    briefOpen("fresh");
  };
}
const tzName = () => {          // пояс человека → пространства (effTz, 0015); пояс телефона — только если больше ничего нет
  if (typeof effTz === "function" && effTz()) return effTz();
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { return ""; }
};

// ---------- тур по брифингу: механизм тура пульта (driver.js, отметка на сервере — /api/tour, вид «brief») ----------
const STEPS = [
  { target: "brief-head", title: "Главное — одной строкой", text: "Сколько решений ждут вас и было ли ночью срочное. Ночью бот будит только по деньгам, безопасности и срокам." },
  { target: "brief-decisions", title: "Ждут вашего Да", text: "«Да» — сделать (что именно — написано под пунктом; слияние и «да» проекту — после второго подтверждения). «Нет» — убрать на месяц, «Позже» — вернётся в следующем брифинге." },
  { target: "brief-today", title: "Сегодня", text: "Встречи и дела дня: время слева. Длинная строка раскрывается нажатием." },
  { target: "brief-done", title: "Сделано и не выполнено", text: "«Сделано» свёрнуто — нажмите, чтобы раскрыть. У каждой строки — источник: письмо, событие, PR, задача; нажмите его — откроется оригинал." },
  { target: "brief-prefs", title: "Источники и время", text: "Что подключить, во сколько и по каким дням присылать — меняйте здесь в любой момент или в «Настройки» → «Брифинг»." },
];
async function briefTour() {
  D && (D.tour = "done");
  let drv;
  try { drv = await loadDriver(); } catch (e) { return toast("Тур недоступен — нет связи", 3500); }
  saveTour("brief", "done");
  const steps = STEPS.map((s) => (s.target === "brief-done" && !tourEl("brief-done") ? { ...s, target: "brief-failed" } : s)).filter((s) => tourEl(s.target));
  if (steps.length) await tourRun(drv, steps, "Брифинг", false);
}


// Любую группу брифинга можно свернуть нажатием на заголовок; выбор помнится (владелец 20.12: «всегда можно было сворачивать
// любые занимающие место поля»). «Сделано» — своя раскрывашка, её состояние тоже помним. Группы, что подгружаются позже
// («Решить сегодня», подписки), подхватываются сами.
const GF = "gp.fold.brief";
const gfGet = () => { try { return JSON.parse(localStorage.getItem(GF) || "{}") || {}; } catch (e) { return {}; } };
const gfSet = (k, v) => { const f = gfGet(); v ? (f[k] = 1) : delete f[k]; try { localStorage.setItem(GF, JSON.stringify(f)); } catch (e) { /* без памяти — на этот раз */ } };
function gfApply(bg) {
  const f = gfGet();
  bg.querySelectorAll(".grp[data-group] > h3:not([data-gf])").forEach((h) => {
    const g = h.parentElement.dataset.group; h.dataset.gf = g; h.setAttribute("role", "button"); h.tabIndex = 0;
    h.parentElement.classList.toggle("gf-off", !!f[g]); h.setAttribute("aria-expanded", String(!f[g]));
  });
  const d = bg.querySelector('.grp[data-group="done"] details.fold');
  if (d && !d.dataset.gf) { d.dataset.gf = "1"; d.open = !!f.done_open; d.addEventListener("toggle", () => gfSet("done_open", d.open)); }
}
export function gfWire(bg) {
  const toggle = (h) => { const g = h.dataset.gf, sec = h.parentElement, off = !sec.classList.contains("gf-off"); sec.classList.toggle("gf-off", off); h.setAttribute("aria-expanded", String(!off)); gfSet(g, off); };
  bg.addEventListener("click", (e) => { const h = e.target.closest("h3[data-gf]"); if (h && !e.target.closest("a, button")) toggle(h); });
  bg.addEventListener("keydown", (e) => { const h = e.target.closest?.("h3[data-gf]"); if (h && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(h); } });
  new MutationObserver(() => gfApply(bg)).observe(bg, { childList: true, subtree: true });
  gfApply(bg);
}
