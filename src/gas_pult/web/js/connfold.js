// «Подключения» без повторов (задание 28.12, T622): один сервис — одна плитка, способ выбирается внутри.
// Плитки каталога (MCP, коннекторы, мессенджеры, календари, Apple) остаются как есть и продолжают работать — мы их
// только прячем и ведём в них из листа выбора способа (нажатие на исходную плитку). Ничего не теряется: список
// «id → новое место» — в docs/CONNECTIONS-MAP.md. Часть по требованию (#191), зовётся из connections.js после отрисовки.

const CSS = `.cn-folded { display: none !important; }
.tile.cn-fam .cn-ways { display: block; }`;
if (typeof document !== "undefined" && !document.getElementById("connFoldCss")) document.head.insertAdjacentHTML("beforeend", `<style id="connFoldCss">${CSS}</style>`);

const ttl = (t) => (t.querySelector(".tl-title") || t.querySelector(".tl-head > span:not(.mono)"))?.textContent.trim() || "";
const is = (re) => (t) => re.test(ttl(t));
const attr = (a, v) => (t) => v == null ? t.hasAttribute(a) : t.getAttribute(a) === v;
const and = (...f) => (t) => f.every((x) => x(t));

// Способ: [название, подпись «что получит человек», выбор плитки, рекомендуем?]. Последний флаг «недоступно» — внизу, с причиной.
export const FAMILIES = [
  { id: "whatsapp", title: "WhatsApp", ways: [
    ["Мой аккаунт", "ваш номер: читать и отвечать из пульта", is(/^WhatsApp \(личный/), true],
    ["Для бизнеса", "официальный номер компании (Cloud API от Meta)", is(/^WhatsApp Business/)]] },
  { id: "max", title: "MAX", ways: [
    ["Мой аккаунт", "личный MAX как веб-устройство (по QR)", is(/^MAX \(личный/), true],
    ["Бот организации", "бот по официальному Bot API", is(/^MAX \(бот/)]] },
  { id: "vk", title: "VK", ways: [
    ["Сообщество", "сообщения сообщества по официальному ключу", is(/^VK \(сообщество/), true],
    ["Личный аккаунт", "", is(/^VK \(личный/), false, true]] },
  { id: "mail", title: "Почта", ways: [
    ["Подключить почту", "Gmail, Яндекс, Mail.ru, iCloud, Yahoo, Outlook или свой домен — адрес и пароль приложения",
      (t) => /^Почта по паролю приложения|^Почта: Gmail/.test(ttl(t)) || /^Почта iCloud/.test(ttl(t)), true],
    ["Gmail через Claude", "только для Claude, через ваш аккаунт claude.ai", and(is(/^Gmail$/), attr("data-c"))],
    ["Для входа и оповещений", "код входа и письма о важном — не почта помощника", is(/^Почта для входа/)]] },
  { id: "google", title: "Google", ways: [
    ["Диск", "найти и прочитать файлы", is(/^Google Диск$/), true],
    ["Диск для разработчика (rclone)", "список и копирование на сервере", is(/^Google Диск \(rclone/)],
    ["Календарь по ссылке", "события за период, только чтение", and(is(/^(Google )?Календарь( Google)?$/), (t) => t.hasAttribute("data-calkey") || t.dataset.go === "gcal"), true],
    ["Календарь через Claude", "только для Claude, через claude.ai", and(is(/^Google Календарь$/), attr("data-c"))]] },
  { id: "apple", title: "Apple", ways: [
    ["Календарь iCloud", "Apple ID и пароль приложения — только чтение", is(/^Календарь iCloud/), true],
    ["Напоминания, заметки, календарь Mac", "через ваш Mac с мостом «Компьютеры»", is(/^(Напоминания|Заметки|Календарь Mac)$/)]] },
  { id: "claude", title: "Claude", ways: [
    ["Claude Code на сервере", "агент в окнах пульта", is(/^Claude Code/), true],
    ["Подписка Claude", "вход в ваш аккаунт claude.ai", is(/^Claude \(подписка\)/)]] },
];

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function members(box, fam) {
  const out = [];
  for (const [i, w] of fam.ways.entries()) {
    const t = [...box.querySelectorAll(".tile:not(.cn-fam)")].filter((x) => !out.some((o) => o.t === x) && w[2](x));
    for (const x of t) out.push({ t: x, way: i });
  }
  return out;
}

function build(box, fam, ms) {
  const first = ms[0].t, mono = first.querySelector(".mono")?.outerHTML || "";
  const on = ms.some((m) => m.t.classList.contains("on") || m.t.querySelector(".cn-st.ok"));
  const names = [...new Set(ms.map((m) => fam.ways[m.way]).filter((w) => !w[4]).map((w) => w[0]))];
  const el = document.createElement("button");
  el.type = "button"; el.className = "tile cn-fam" + (on ? " on" : ""); el.dataset.fam = fam.id; el.dataset.n = String(ms.length);
  el.dataset.s = ms.map((m) => m.t.dataset.s || "").join(" ") + " " + fam.title.toLowerCase();
  el.innerHTML = `<div class="tl-head">${mono}<span class="tl-title">${esc(fam.title)}</span>${on ? '<small class="chip ok cn-st">подключено</small>' : ""}</div>`
    + `<small>${esc(names.length > 1 ? names.join(" · ") : fam.ways[ms[0].way][1])}</small>`;
  el.__ms = ms;
  return el;
}

export function sheetOf(fam, ms) {
  const ways = fam.ways.map((w, i) => ({ w, i, list: ms.filter((m) => m.way === i) })).filter((x) => x.list.length);
  const rows = (arr) => arr.flatMap(({ w, list }) => list.slice(0, 1).map((m) => ({
    label: w[0] + (w[3] ? " — рекомендуем" : ""), sub: w[1] || m.t.querySelector("small")?.textContent.trim() || "", icon: "chev",
    run: () => m.t.click() })));
  const ok = ways.filter((x) => !x.w[4]), no = ways.filter((x) => x.w[4]);
  return [...rows(ok),
    ...(no.length ? [{ head: "Недоступно" }, ...no.flatMap(({ w, list }) => list.map((m) => ({ info: true, icon: "warn", label: w[0],
      sub: m.t.querySelector("small")?.textContent.trim() || "сервис не даёт подключить" })))] : [])];
}

export function fold(box) {
  if (!box || box.__folding) return;
  box.__folding = true;
  try {
    for (const fam of FAMILIES) {
      const ms = members(box, fam);
      const old = box.querySelector(`.cn-fam[data-fam="${fam.id}"]`);
      if (ms.length < 2 && !(old && ms.length)) { if (old && !ms.length) old.remove(); continue; }
      if (old && old.dataset.n === String(ms.length)) continue;
      const el = build(box, fam, ms);
      if (old) old.replaceWith(el); else ms[0].t.before(el);
      for (const m of ms) m.t.classList.add("cn-folded");
    }
    for (const sec of box.querySelectorAll(".cn-sub, .cn-cat")) {      // группа без видимых плиток — прячем
      if (sec.querySelector(".tile")) sec.classList.toggle("cn-folded", !sec.querySelector(".tile:not(.cn-folded)"));
    }
  } finally { box.__folding = false; }
}

export function wire(box) {
  if (box.__foldWired) return fold(box);
  box.__foldWired = true;
  let t = 0;
  new MutationObserver(() => { clearTimeout(t); t = setTimeout(() => fold(box), 60); }).observe(box, { childList: true, subtree: true });
  box.addEventListener("click", (e) => {
    const el = e.target.closest(".cn-fam"); if (!el) return;
    const fam = FAMILIES.find((f) => f.id === el.dataset.fam);
    helpSheet("int.family");
    sheet(fam.title, sheetOf(fam, el.__ms));
  });
  fold(box);
}
