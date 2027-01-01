// «Подключения» без повторов (задание 28.12, T622): один сервис — одна плитка, способ выбирается внутри.
// Плитки каталога остаются и работают: мы их прячем и открываем из листа выбора способа. Ищем по коду плитки (data-cn), а
// не по названию: в демо и на сервере названия разные. Коды: p — шаблон, c — коннектор claude.ai, msg — мессенджер,
// cal — календарь, go — вход, card — карточка, ex — исполнитель или поставщик, apple — через Mac. У плитки с двумя
// способами второй код — data-cnw. Что где лежит — docs/CONNECTIONS-MAP.md. Зовётся из connections.js после отрисовки.

const CSS = ".cn-folded { display: none !important; }";
if (typeof document !== "undefined" && !document.getElementById("connFoldCss")) document.head.insertAdjacentHTML("beforeend", `<style id="connFoldCss">${CSS}</style>`);

// logo — логотип сервиса (logos.js), не значок ic(). home — раздел общей плитки (нет — рядом с первым живым способом).
// Способ: t — название, s — что получит человек, cn — коды плиток (откроется первая живая), rec — рекомендуем,
// aside — не влияет на «подключено» у сервиса, i — свой значок (нет — как у плитки).
export const FAMILIES = [
  { id: "whatsapp", title: "WhatsApp", logo: "whatsapp", ways: [
    { t: "Мой аккаунт", s: "ваш номер: читать и отвечать из пульта", cn: ["msg:whatsapp", "card:whatsapp"], rec: 1 },
    { t: "Для бизнеса", s: "официальный номер компании (Cloud API от Meta)", cn: ["card:whatsapp-business"] }] },
  { id: "max", title: "MAX", logo: "max", ways: [
    { t: "Мой аккаунт", s: "личный MAX как веб-устройство (по QR)", cn: ["msg:maxweb"], rec: 1 },
    { t: "Бот организации", s: "бот по официальному Bot API", cn: ["msg:max", "card:max"] }] },
  { id: "vk", title: "VK", logo: "vk", ways: [
    { t: "Сообщество", s: "сообщения сообщества по официальному ключу", cn: ["msg:vk", "card:vk"], rec: 1 },
    { t: "Личный аккаунт", s: "", cn: ["msg:vk-personal"] }] },
  { id: "mail", title: "Почта", logo: "mail", home: "link", ways: [
    { t: "Почтовый ящик", s: "Gmail, Яндекс, Mail.ru, iCloud, Yahoo, Outlook или свой домен: адрес и пароль приложения",
      cn: ["go:mailbox", "go:mailicloud", "p:mail", "card:mail"], rec: 1, i: "mail" },
    { t: "Gmail через Claude", s: "работает только в Claude — через ваш аккаунт claude.ai", cn: ["c:gmail"] },
    { t: "Для входа и оповещений", s: "код входа и письма о важном — не почта помощника", cn: ["go:email"], aside: 1 }] },
  { id: "google", title: "Google", logo: "google", home: "data", ways: [
    { t: "Диск", s: "найти, скачать и загрузить файлы — с любым агентом", cn: ["p:drive"], rec: 1 },
    { t: "Календарь по ссылке", s: "события за период, только чтение", cn: ["cal:google", "go:gcal", "p:gcal"], rec: 1 },
    { t: "Диск через Claude", s: "работает только в Claude — через ваш аккаунт claude.ai", cn: ["c:gdrive"] },
    { t: "Календарь через Claude", s: "работает только в Claude — через ваш аккаунт claude.ai", cn: ["c:gcal"] },
    { t: "Диск: официальный сервер Google", s: "для разработчика: нужен свой проект в Google Cloud", cn: ["p:gdrive"] }] },
  { id: "apple", title: "Apple", logo: "icloud", home: "data", ways: [
    { t: "Календарь iCloud", s: "Apple ID и пароль приложения — только чтение", cn: ["go:icloud", "p:icloud"], rec: 1 },
    { t: "Почта iCloud", s: "адрес и пароль приложения; отправка — после «Да»", cn: ["go:mailicloud"] },
    { t: "Напоминания, заметки, календарь Mac", s: "через ваш Mac с мостом «Компьютеры»", cn: ["apple:reminders", "apple:notes", "apple:cal"] }] },
  { id: "claude", title: "Claude", logo: "claude", ways: [
    { t: "Claude Code на сервере", s: "агент в окнах пульта", cn: ["ex:executor:claude", "card:claude"], rec: 1 },
    { t: "Подписка Claude", s: "вход в ваш аккаунт claude.ai", cn: ["ex:provider:claude"] }] },
  { id: "notion", title: "Notion", logo: "notion", home: "data", ways: [
    { t: "По ключу интеграции", s: "с любым агентом; видны только страницы, открытые интеграции", cn: ["p:notion-key"], rec: 1 },
    { t: "Через вход Notion", s: "вход в ваш аккаунт Notion, без ключа", cn: ["p:notion"] },
    { t: "Через Claude", s: "работает только в Claude — через ваш аккаунт claude.ai", cn: ["c:notion"] }] },
];

const low = (s) => String(s || "").toLowerCase().replace(/ё/g, "е");
const dead = (t) => t.getAttribute("aria-disabled") === "true";
const text = (t, sel) => t?.querySelector(sel)?.textContent.trim() || "";
const cur = (box) => (box.isConnected ? box : document.getElementById("mcpBox") || box);   // loadMcp создаёт #mcpBox заново
const tilesOf = (box, cn) => [...box.querySelectorAll(`.tile[data-cn="${cn}"], .tile[data-cnw="${cn}"]`)];

// Состояние: on — работает, act — нужен человек (вход, лимит), err — ошибка, wait — проверяю, off — не подключено,
// info — «официальный путь», no — недоступно. У способа важнее «работает», у сервиса — то, что требует внимания.
const LAMP = { login: "act", attention: "act", off: "off" }, WORD = { act: "нужен вход", err: "ошибка" };
const WAY = ["on", "act", "err", "wait", "off", "info", "no"], FAM = ["err", "act", "on", "wait", "off", "info", "no"];
const top = (order, list) => order.find((s) => list.some((x) => x.st === s)) || "off";
function stateOf(t, cn) {
  if (dead(t)) return "no";
  const own = cn === t.dataset.cnw ? t.dataset.cnwst : t.dataset.cnst; if (own) return own === "auth" ? "act" : own;
  const lamp = t.querySelector(".lamp"); if (lamp) return LAMP[[...lamp.classList].find((c) => LAMP[c])] || "on";
  if (t.querySelector(".cn-st.s-approval")) return "act";
  if (t.classList.contains("cn-off")) return "no";
  if (t.classList.contains("cn-err") || t.querySelector(".cn-st.bad")) return "err";
  return t.classList.contains("on") || t.querySelector(".cn-st.ok") ? "on" : "off";
}
export function waysOf(box, fam) {                     // каждый раз по живым плиткам: разделы перерисовываются сами
  return fam.ways.map((w) => {
    const list = w.cn.flatMap((cn) => tilesOf(box, cn).map((t) => ({ t, cn, st: stateOf(t, cn) }))); if (!list.length) return null;
    const live = list.filter((x) => !dead(x.t));
    return { w, list, main: live[0] || list[0], no: !live.length, st: top(WAY, list) };
  }).filter(Boolean);
}
function why(x) {                                      // словами самой плитки; у второго способа плитки своих слов нет
  const y = x.list.find((z) => z.st === x.st), t = y && y.cn !== y.t.dataset.cnw ? y.t : null;
  return text(t, ".cn-st.s-approval") || text(t, ".lamp") || WORD[x.st];
}

function draw(el, fam, ways, chip) {
  const main = ways.filter((x) => !x.w.aside), list = main.length ? main : ways, st = top(FAM, list);
  const names = (a) => a.map((x) => x.w.t).join(", "), live = list.filter((x) => !x.no), one = live[0] || list[0];
  const on = list.filter((x) => x.st === "on"), bad = ["err", "act"].includes(st) ? list.filter((x) => x.st === st) : [];
  const lamp = on.length === 1 && on[0].list.find((y) => y.st === "on" && y.t.querySelector(".lamp"))?.t;
  const sub = bad.length ? names(bad) + (on.length ? " · работает: " + names(on) : "")                  // что случилось — на чипе
    : lamp ? text(lamp, "small") : on.length ? names(on)
    : live.length > 1 ? live.map((x) => x.w.t).join(" · ") : one.w.s || text(one.main.t, "small");
  const mark = st === "act" ? `<small class="chip s-approval cn-st">${esc(why(bad[0]))}</small>` : chip(st) || "";
  const words = new Set(ways.flatMap((x) => x.list.map((y) => y.t.dataset.s || "")));
  const hay = low([fam.title, ...ways.map((x) => x.w.t + " " + x.w.s), ...words].join(" "));
  const sig = [st, sub, mark, hay].join("\n"); if (el.__sig === sig) return; el.__sig = sig;      // в DOM — только при отличии
  el.className = `tile cn-fam ${{ on: "on", err: "cn-err", no: "cn-off" }[st] || ""}`; el.dataset.s = hay;
  el.innerHTML = `<div class="tl-head">${mono(fam.title, fam.logo)}<span class="tl-title">${esc(fam.title)}</span></div><small>${esc(sub)}</small>${mark}`;
}
function place(box, fam, el, tiles) {
  const home = fam.home && box.querySelector(`.cn-cat[data-cat="${fam.home}"] > .tiles`);
  if (home) {
    if (el.parentNode === home) return;                // уже на месте: иначе две общие плитки менялись бы местами на каждом проходе
    const own = [...home.children].find((t) => tiles.includes(t) && !dead(t)), more = home.querySelector(":scope > [data-more]");
    return own ? own.before(el) : more ? more.before(el) : home.append(el);
  }
  const first = tiles.find((t) => !dead(t) && !t.closest(".cn-harness")) || tiles[0];
  if (el.parentNode !== first.parentNode) first.before(el);
}

export function fold(box, chip = () => "") {
  const hide = new Set();                              // «Почта iCloud» — способ двух сервисов: сначала собираем, потом прячем
  for (const fam of FAMILIES) {
    const ways = waysOf(box, fam), tiles = [...new Set(ways.flatMap((x) => x.list.map((y) => y.t)))];
    let el = box.querySelector(`.cn-fam[data-fam="${fam.id}"]`);
    if (tiles.length < 2) { el?.remove(); continue; }  // способ один — плитка остаётся как есть
    if (!el) { el = document.createElement("button"); el.type = "button"; el.dataset.fam = fam.id; }
    draw(el, fam, ways, chip); place(box, fam, el, tiles); tiles.forEach((t) => hide.add(t));
  }
  box.querySelectorAll(".tile:not(.cn-fam)").forEach((t) => t.classList.toggle("cn-folded", hide.has(t)));
  const empty = (s) => !!s.querySelector(".tile") && !s.querySelector(".tile:not(.cn-folded)");   // разделы вовсе без плиток не трогаем
  for (const s of box.querySelectorAll(".cn-sub, .cn-cat")) s.classList.toggle("cn-folded", empty(s));
  const jump = (cat) => box.querySelector(`.cn-jump [data-jump="${cat}"]`);
  for (const s of box.querySelectorAll(".cn-cat")) jump(s.dataset.cat)?.classList.toggle("cn-folded", s.classList.contains("cn-folded"));
  const only = box.querySelector("details.cn-harness"), n = only?.querySelectorAll(".tile:not(.cn-folded)").length;
  for (const x of only ? [only.querySelector("summary"), jump("harness")] : []) {                 // «Только в Claude · N» — сколько видно
    const v = x?.textContent.replace(/· \d+$/, "· " + n); if (x && v !== x.textContent) x.textContent = v;
  }
}

async function openWay(box, cn, fam) {                 // плитку ищем заново: пока лист открыт, раздел мог перерисоваться
  const t = tilesOf(cur(box), cn).find((x) => !dead(x)); if (!t) return;
  if (cn === "go:mailicloud") return (await part("mailbox")).open(fam.id === "apple" ? "icloud" : "");   // одна плитка — способ двух сервисов
  const { p, c, ways } = t.dataset, conn = cn === t.dataset.cnw ? +ways - 1 : c;
  if (p === undefined && c === undefined) return t.click();
  if (mcpData?.needs_space) return toast(mcpData.needs_space, 6000);
  await (conn === undefined ? presetOpen(mcpData.presets[+p]) : connectorView(mcpData.connectors[+conn]));
  if (view === "mcpForm") formBack = Object.assign(() => again(fam), { fam: fam.id });
}
async function again(fam) {                            // «‹ Назад» с экрана формы — в лист сервиса, когда список уже перерисован: состояние свежее
  const now = () => document.getElementById("mcpBox"), was = now(), sel = `.cn-fam[data-fam="${fam.id}"]`;
  show("home"); setHome("integrations");
  for (let i = 0; i < 60 && (now() === was || !now()?.querySelector(sel)); i++) await new Promise((r) => setTimeout(r, 50));
  if (view === "home" && homeView === "integrations" && now()?.querySelector(sel) && !document.querySelector(".sheet-bg")) openFam(now(), fam);
}
export function sheetOf(box, fam, ask) {
  const ways = waysOf(box, fam), ok = ways.filter((x) => !x.no), no = ways.filter((x) => x.no), used = ok.some((x) => x.st === "on" && !x.w.aside);
  const go = (x) => () => {                            // «Назад» из способа — в свежий лист: состояние могло поменяться
    if (sheetFrom) { const up = sheetFrom.parent; sheetFrom.open = () => { sheetFrom = up && { ...up, t: Date.now() }; openFam(cur(box), fam); }; }
    openWay(box, x.main.cn, fam);
  };
  const sub = (x) => {
    if (x.st === "err" || x.st === "act") return why(x) + " — нажмите, чтобы исправить";
    const y = x.list.find((z) => z.st === "on"), s = y ? (y.t.querySelector(".lamp") ? text(y.t, "small") : "подключено") : x.w.s || text(x.main.t, "small");
    return s + (x.main.t.querySelector(".msg-un") ? " · неофициальный способ" : "");
  };
  const asks = no.filter((x) => x.main.t.querySelector("[data-askadm]"));
  return [
    ...ok.map((x) => ({ label: x.w.t + (x.w.rec && !used && !["err", "act"].includes(x.st) ? " — рекомендуем" : ""), sub: sub(x), on: x.st === "on", run: go(x),
      vis: x.w.i ? mono(x.w.t, x.w.i) : x.main.t.querySelector(".mono")?.outerHTML || "" })),
    ...(no.length ? [{ head: "Недоступно" }] : []),
    ...no.map((x) => ({ info: true, icon: "warn", label: x.w.t, sub: text(x.main.t, "small") || "сервис не даёт подключить" })),
    ...(asks.length && ask ? [{ icon: "mail", label: "Попросить администратора", run: () => ask(`${fam.title} — ${asks.map((x) => x.w.t).join(", ")}`) }] : [])];
}
export function openFam(box, fam) {
  const ways = waysOf(box, fam);
  if (ways.length === 1 && !ways[0].no) return openWay(box, ways[0].main.cn, fam);                   // способ один — сразу открываем
  sheet(fam.title, sheetOf(box, fam, box.__fold?.ask));
}

function pass(box) {                                   // свои правки из очереди наблюдателя убираем — иначе проход звал бы сам себя
  fold(box, box.__fold.chip); if (box.querySelector("#connQ")?.value) box.__fold.filter?.(box);
  box.__foldObs.takeRecords();
}
export function wire(box, o = {}) {
  box.__fold = o;
  if (box.__foldObs) return pass(box);
  box.__foldObs = new MutationObserver(() => pass(box)); box.__foldObs.observe(box, { childList: true, subtree: true });
  box.addEventListener("click", (e) => { const el = e.target.closest(".cn-fam"); if (el) openFam(box, FAMILIES.find((f) => f.id === el.dataset.fam)); });
  pass(box);
}
