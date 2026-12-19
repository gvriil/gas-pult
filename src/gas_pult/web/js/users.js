// Страница «Люди» /users (владелец 18.12: «отдельная страница со списком пользователей в виде таблицы… не в попапе,
// а постоянной ссылкой; доступ — только у администраторов»). Таблица всех людей пульта: поиск, отбор по роли,
// сортировка по столбцу; строка — та же карточка человека (people.js: роль, доступ, пользователь Linux, отключить),
// поверх таблицы. Ссылка на человека — /users?id=<ID>. Открывают владелец и админы; данные отдаёт /api/people, права
// проверяет сервер (у участника и наблюдателя — 403), страница лишь не рисует таблицу без прав.
// Часть по требованию (#191): ядро зовёт open() на адресе /users (POP_KIND "users"); из «Команда и права» — usersGo():
// на компьютере — новым окном, на телефоне и в Telegram — на весь экран здесь же.

import { LEVEL, PROV, personRename, personSheet } from "./people.js";

const ADMINS = ["owner", "admin"];
const ROLES = [["", "Все"], ["member", "Участники"], ["viewer", "Наблюдатели"], ["admin", "Админы"], ["guest", "Гости"], ["never", "Не входили"]];
const RELOAD = 60000;
const S = { q: "", f: "", sort: "last", desc: true };       // поиск, отбор и сортировка — переживают перерисовку
let D = null, err = "", SESS = {};

const STYLE = `body:has(.us-bg) .notices { z-index: 63; } body:has(.us-bg) .sheet-bg { z-index: 62; }
.us-bg { position: fixed; inset: 0; z-index: 60; background: var(--bg-canvas); overflow-y: auto; overscroll-behavior: contain; }
body.split .us-bg { left: var(--side); } html.popwin .us-bg { left: 0; }
.us { max-width: 1480px; margin: 0 auto; padding: calc(6px + env(safe-area-inset-top)) 16px calc(32px + env(safe-area-inset-bottom));
  color: var(--text-primary); font-size: calc(15px * var(--fz, 1)); line-height: 1.45; }
.us-h { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 4px; min-height: 52px; margin: 0 -16px; padding: 0 12px 0 16px; background: var(--bg-canvas); }
.us-h h2 { margin: 0; font-size: calc(22px * var(--fz, 1)); font-weight: 600; } .us-h h2:focus { outline: none; }
.us-h .n { flex: 1; margin-left: 8px; color: var(--text-muted); font-size: calc(14px * var(--fz, 1)); font-variant-numeric: tabular-nums; }
.us-h a.back { display: inline-flex; align-items: center; gap: 4px; margin-right: 6px; color: var(--accent, inherit); text-decoration: none; }
.us-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 4px 0 12px; }
.us-bar input { flex: 1 1 240px; min-width: 0; min-height: 40px; margin: 0; }
.us-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.us-chips button { width: auto; min-height: 36px; margin: 0; padding: 0 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-pill);
  background: var(--bg-surface); color: var(--text-secondary); font: inherit; font-size: calc(14px * var(--fz, 1)); cursor: pointer; }
.us-chips button[aria-pressed="true"] { border-color: var(--border-focus); color: var(--text-primary); box-shadow: inset 0 0 0 1px var(--border-focus); }
.us-chips b { margin-left: 4px; font-weight: 600; font-variant-numeric: tabular-nums; }
.us-err { margin: 4px 0 8px; padding: 8px 12px; border-radius: var(--radius-sm); background: var(--status-approval-bg); }
.us-t { width: 100%; border-collapse: collapse; }
.us-t th { position: sticky; top: 52px; z-index: 1; padding: 0; background: var(--bg-canvas); border-bottom: 1px solid var(--border-subtle); text-align: left; white-space: nowrap; }
.us-t th button { width: 100%; min-height: 40px; margin: 0; padding: 0 10px; border: 0; background: none; color: var(--text-secondary);
  font: inherit; font-size: calc(13px * var(--fz, 1)); font-weight: 600; text-align: left; cursor: pointer; }
.us-t th[aria-sort] button { color: var(--text-primary); }
.us-t td { padding: 10px; border-bottom: 1px solid var(--border-subtle); vertical-align: top; overflow-wrap: break-word; }
@media (min-width: 761px) { .us-t td[data-k="email"], .us-t .nm { white-space: nowrap; } }   /* слова и адреса — не рвать посередине */
.us-t tr[data-id] { cursor: pointer; } .us-t tr[data-id]:hover td, .us-t tr[data-id]:focus-visible td { background: var(--bg-surface); }
.us-t tr[data-id]:focus-visible { outline: 2px solid var(--border-focus); outline-offset: -2px; }
.us-t td small, .us .m { display: block; color: var(--text-muted); font-size: calc(13px * var(--fz, 1)); }
.us-t .warn { color: var(--status-danger); }
.us-t small.amb { color: var(--accent-primary); font-weight: 600; }
.us-t code { font-size: calc(13px * var(--fz, 1)); }
.us-ed { width: 32px; height: 32px; min-width: 32px; margin: -6px 0 -6px 4px; vertical-align: middle; color: var(--text-muted); }
.us .empty { padding: 24px 0; color: var(--text-muted); }
@media (max-width: 760px) {
  .us-t thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  .us-t, .us-t tbody, .us-t tr, .us-t td { display: block; width: auto; }
  .us-t tr { padding: 10px 2px; border-bottom: 1px solid var(--border-subtle); }
  .us-t td { padding: 1px 0; border: 0; } .us-t td[data-l]:not(:first-child)::before { content: attr(data-l) ": "; color: var(--text-muted); }
  .us-t td:first-child { font-weight: 600; } .us-t td:first-child small { font-weight: 400; }
  .us-t td.z, .us-t td.opt { display: none; }        /* на телефоне — только то, что отличает человека; всё — в карточке */
  .us-t td:not(:first-child) small, .us-t td .m { display: inline; margin-left: 6px; }
}`;
function css() {
  if (document.getElementById("usCss")) return;
  const s = document.createElement("style"); s.id = "usCss"; s.textContent = STYLE; document.head.append(s);
}

const may = () => ADMINS.includes(meta?.role) && !FOCUS && !SLINK;
const wide = () => meta?.role === "owner" || dev();          // ID, страна, пользователь Linux — как в карточке человека
const nameOf = (p) => p.name || (p.username ? "@" + p.username : p.role === "owner" ? "Вы" : "Без имени");
const day = (t) => new Date(t * 1000).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric" });
const when = (t) => new Date(t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const ended = (p) => p.access_until && p.access_until * 1000 < Date.now();
const editable = (p) => p.role !== "owner" && (meta?.role === "owner" || ["member", "viewer"].includes(p.role));
const terms = (p) => p.role === "owner" || (p.terms && p.terms.version === meta?.terms?.version);

function cols() {
  return [
    { k: "name", l: "Человек", v: (p) => nameOf(p).toLowerCase(),
      td: (p) => `<span class="nm">${esc(nameOf(p))}` + (editable(p) ? `<button class="icon-btn us-ed" type="button" data-a="name" data-id="${esc(String(p.id))}" aria-label="${esc("Изменить имя: " + nameOf(p))}" title="Изменить имя">${ic("edit", "s16")}</button>` : "") + "</span>"
        + (p.name && p.username ? `<small>@${esc(p.username)}</small>` : "") + (p.kind === "guest" ? "<small>без Telegram</small>" : "") },
    ...(wide() ? [{ k: "email", l: "Email", v: (p) => p.email?.address || "", z: (p) => !p.email?.address,
      td: (p) => (p.email?.address ? esc(p.email.address) + (p.email.second_factor ? "<small>второй фактор входа</small>" : "")
        : `<span class="m" title="человек привязывает почту сам: «Настройки» → «Почта для входа и оповещений»">нет</span>`) }] : []),
    { k: "role", l: "Роль", v: (p) => ["owner", "admin", "member", "viewer"].indexOf(p.role),
      td: (p) => esc(ROLE[p.role] || p.role) + (ended(p) ? `<small class="warn">доступ закончился</small>` : "") },
    { k: "tenant", l: "Пространство", v: (p) => p.tenant || "", z: (p) => !p.tenant,
      td: (p) => (p.tenant ? esc(p.tenant) + `<small${p.level === "ambassador" ? ' class="amb"' : ""}>${esc(LEVEL[p.level] || LEVEL.tester)}</small>` : "—") },
    { k: "prov", l: "Поставщики", v: (p) => (p.providers || []).length, z: (p) => p.role === "owner",
      td: (p) => { const have = p.providers || Object.keys(PROV);
        return p.role === "owner" || have.length === Object.keys(PROV).length ? "все" : have.length ? esc(have.map((x) => PROV[x] || x).join(", ")) : `<span class="warn">ни одного</span>`; } },
    ...(wide() ? [{ k: "linux", l: "Пользователь Linux", v: (p) => p.linux_user?.name || "", z: (p) => !p.linux_user?.name,
      td: (p) => (p.linux_user?.name ? `<code>${esc(p.linux_user.name)}</code>` + (p.linux_user.via === "panel" ? "<small>ваши окна</small>" : "") : "—") }] : []),
    { k: "sess", l: "Сеансы", v: (p) => SESS[String(p.id)] || 0, z: (p) => p.role === "owner",
      td: (p) => (p.role === "owner" ? "—" : `<button class="us-ed us-n" type="button" data-a="sess" data-id="${esc(String(p.id))}" aria-label="${esc("Сеансы: " + nameOf(p))}" title="Где вошёл — завершить сеансы">${SESS[String(p.id)] || 0}${ic("phone", "s16")}</button>`) },
    { k: "last", l: "Последний вход", v: (p) => p.last?.at || 0, z: (p) => p.role === "owner",
      td: (p) => (p.last?.at ? esc(when(p.last.at)) + (p.last.device ? `<small>${esc(p.last.device)}</small>` : "")
        : p.role === "owner" ? "—" : `<span class="m">ещё не входил</span>`) },
    { k: "access", l: "Доступ", v: (p) => p.access_until || Infinity, z: (p) => p.role === "owner",
      td: (p) => (p.role === "owner" ? "—" : p.access_until ? (ended(p) ? `<span class="warn">закончился ${esc(day(p.access_until))}</span>` : "до " + esc(day(p.access_until))) : "бессрочно") },
    { k: "terms", l: "Условия", v: (p) => (terms(p) ? 1 : 0), z: terms, td: (p) => (terms(p) ? "приняты" : `<span class="warn">не приняты</span>`) },
    ...(wide() ? [{ k: "country", l: "Страна", opt: true, v: (p) => p.country?.chosen || "",
      td: (p) => esc(p.country?.chosen || "—") + (p.country?.mismatch ? `<small class="warn">признаки расходятся</small>` : "") },
    { k: "id", l: "ID", opt: true, v: (p) => p.id, td: (p) => `<span class="m">${esc(String(p.id))}</span>` }] : []),
  ];
}

function rows() {
  const q = S.q.trim().toLowerCase();
  const hit = (p) => !q || [nameOf(p), p.username, p.tenant, p.tenant && LEVEL[p.level || "tester"], p.linux_user?.name, p.email?.address, String(p.id), ROLE[p.role]].some((x) => x && String(x).toLowerCase().includes(q));
  const by = (p) => !S.f || (S.f === "guest" ? p.kind === "guest" : S.f === "never" ? !p.last?.at && p.role !== "owner" : p.role === S.f);
  const col = cols().find((c) => c.k === S.sort) || cols()[0];
  return (D?.people || []).filter((p) => hit(p) && by(p)).sort((a, b) => {
    if (a.role === "owner" !== (b.role === "owner")) return a.role === "owner" ? -1 : 1;     // владелец — всегда первым
    const x = col.v(a), y = col.v(b), r = x < y ? -1 : x > y ? 1 : 0;
    return S.desc ? -r : r;
  });
}

function count(f) {
  return (D?.people || []).filter((p) => !f || (f === "guest" ? p.kind === "guest" : f === "never" ? !p.last?.at && p.role !== "owner" : p.role === f)).length;
}

function paint(bg) {
  const box = bg.querySelector("#usBody"); if (!box) return;
  bg.querySelector("#usErr").hidden = !err; bg.querySelector("#usErr").textContent = err;
  bg.querySelector(".us-h .n").textContent = D ? count("") + " чел." : "";
  bg.querySelector(".us-chips").innerHTML = ROLES.map(([f, l]) => {
    const n = count(f);
    return !f || n ? `<button type="button" data-a="f" data-f="${f}" aria-pressed="${S.f === f}">${esc(l)}<b>${n}</b></button>` : "";
  }).join("");
  if (!D) { box.innerHTML = err ? "" : `<p class="empty">Загружаю…</p>`; return; }
  const list = rows(), cs = cols();
  if (!list.length) {
    box.innerHTML = `<p class="empty">${S.q || S.f ? "Никого не нашлось — измените поиск или отбор." : "Пока здесь только вы. Пригласите человека: «Пространства» → «Пригласить» или бот → «Войти через Telegram»."}</p>`;
    return;
  }
  box.innerHTML = `<table class="us-t"><thead><tr>${cs.map((c) => `<th scope="col"${c.k === S.sort ? ` aria-sort="${S.desc ? "descending" : "ascending"}"` : ""}>`
      + `<button type="button" data-a="sort" data-k="${c.k}">${esc(c.l)}${c.k === S.sort ? (S.desc ? " ↓" : " ↑") : ""}</button></th>`).join("")}</tr></thead>
    <tbody>${list.map((p) => `<tr${p.role === "owner" ? "" : ` data-id="${esc(String(p.id))}" tabindex="0" aria-label="${esc(nameOf(p) + ": открыть карточку")}"`}>`
      + cs.map((c) => `<td data-k="${c.k}" data-l="${esc(c.l)}"${c.opt || c.z?.(p) ? ` class="${c.opt ? "opt" : "z"}"` : ""}>${c.td(p)}</td>`).join("")
      + "</tr>").join("")}</tbody></table>`;
}

async function load(bg) {
  try { D = await api("/api/people"); err = ""; } catch (e) { err = e.message; }
  try { SESS = (await api("/api/devices/counts")).counts || {}; } catch { SESS = {}; }     // «Сеансы» — не мешает таблице
  paint(bg);
}

function card(bg, id) {
  const p = D?.people.find((x) => String(x.id) === String(id));
  if (!p || p.role === "owner") return toast("Такого человека нет в списке", 3500);
  if (POP_KIND === "users") history.replaceState(null, "", "/users?id=" + encodeURIComponent(p.id));
  personSheet({ ...p, geoip: D.geoip, attribution: D.attribution });
}

function stop(bg) { (bg?._timers || []).forEach((x) => clearInterval(x)); bg?._off?.(); }
export function close() {
  const bg = document.querySelector(".us-bg"); if (!bg) return;
  stop(bg); bg.remove();
}

export async function open() {
  close(); css();
  const bg = document.createElement("div"); bg.className = "us-bg"; bg.setAttribute("role", "dialog"); bg.setAttribute("aria-label", "Люди");
  document.body.append(bg);
  if (POP_KIND === "users") document.title = "Люди — пульт";
  const head = `<div class="us-h">${POP_KIND === "users" ? `<a class="back" href="/">${ic("back")}<span>В пульт</span></a>` : ""}<h2>Люди</h2><span class="n"></span>`;
  if (!may()) {
    bg.innerHTML = `<div class="us">${head}${POP_KIND ? "" : `<button class="icon" type="button" data-a="x" aria-label="Закрыть">${ic("x")}</button>`}</div>
      <p class="empty">Эта страница — для владельца и админов пульта. <a href="/">Открыть пульт</a></p></div>`;
    bg.addEventListener("click", (e) => e.target.closest("[data-a=x]") && close());
    return;
  }
  const pop = !POP_KIND && split() && !tg?.initData;      // вынос в окно — на компьютере, не в Telegram
  bg.innerHTML = `<div class="us">${head}
      <button class="icon" type="button" data-a="re" aria-label="Обновить" title="Обновить">${ic("refresh")}</button>
      ${pop ? `<button class="icon" type="button" data-a="pop" aria-label="Открыть отдельной страницей" title="Открыть отдельной страницей">${ic("ext")}</button>` : ""}
      ${POP_KIND ? "" : `<button class="icon" type="button" data-a="x" aria-label="Закрыть" title="Закрыть">${ic("x")}</button>`}</div>
    <div class="us-bar"><input type="search" id="usQ" placeholder="Поиск: имя, @имя, email, пространство, ID" aria-label="Поиск людей" autocomplete="off">
      <div class="us-chips" role="group" aria-label="Отбор по роли"></div></div>
    <div class="us-err" id="usErr" role="alert" hidden></div>
    <div id="usBody"></div></div>`;
  const q = bg.querySelector("#usQ"); q.value = S.q;
  q.addEventListener("input", () => { S.q = q.value; paint(bg); });
  bg.addEventListener("click", (e) => click(bg, e));
  bg.addEventListener("keydown", (e) => {                     // Enter и пробел на строке — карточка; на кнопке в ней — сама кнопка
    const tr = e.target.closest?.("tr[data-id]");
    if (tr && !e.target.closest("button") && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); card(bg, tr.dataset.id); }
  });
  const onKey = (e) => { if (e.key === "Escape" && !POP_KIND && !document.querySelector(".sheet-bg") && bg.isConnected) close(); };
  document.addEventListener("keydown", onKey);
  // карточка человека закрылась — в таблице свежие роль, доступ и пользователь Linux; ссылка — снова на всю страницу
  let had = false;
  const mo = new MutationObserver(() => {
    const has = !!document.querySelector(".sheet-bg");
    if (had && !has) { if (POP_KIND === "users") history.replaceState(null, "", "/users"); load(bg); }
    had = has;
  });
  mo.observe(document.body, { childList: true });
  bg._off = () => { document.removeEventListener("keydown", onKey); mo.disconnect(); };
  paint(bg);
  bg.querySelector("h2").tabIndex = -1; bg.querySelector("h2").focus({ preventScroll: true });
  await load(bg);
  bg._timers = [setInterval(() => document.hidden || document.querySelector(".sheet-bg") || load(bg), RELOAD)];
  const id = new URLSearchParams(location.search).get("id");
  if (POP_KIND === "users" && id) card(bg, id);
}

function click(bg, e) {
  const b = e.target.closest("[data-a]");
  if (!b) { const tr = e.target.closest("tr[data-id]"); return tr && card(bg, tr.dataset.id); }
  const a = b.dataset.a;
  if (a === "x") return close();
  if (a === "name") { const p = D?.people.find((x) => String(x.id) === b.dataset.id); return p && personRename(p, () => load(bg)); }
  if (a === "sess") { const p = D?.people.find((x) => String(x.id) === b.dataset.id); return p && part("devices").then((m) => m.open({ uid: p.id, name: nameOf(p) })); }
  if (a === "re") return load(bg);
  if (a === "pop") { window.open("/users", "_blank"); return close(); }
  if (a === "f") { S.f = S.f === b.dataset.f ? "" : b.dataset.f; return paint(bg); }
  if (a === "sort") { if (S.sort === b.dataset.k) S.desc = !S.desc; else { S.sort = b.dataset.k; S.desc = b.dataset.k === "last"; } return paint(bg); }
}

// «Команда и права» → «Таблица людей»: на компьютере — отдельной страницей /users (чат остаётся рабочим), на телефоне и
// в Telegram — на весь экран здесь же
export function usersGo() {
  if (!POP_KIND && split() && !tg?.initData) window.open("/users", "_blank");
  else open();
}
