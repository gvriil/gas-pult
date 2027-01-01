// «Подключения»: каталог по разделам, поиск и экран согласия (владелец 23.11: «пусть пользователь сам решает»).
// Часть по требованию (#191). Окно открывается сразу: каталог — из кэша браузера (последний ответ /api/mcp), статусы
// подключений догружаются вторым запросом — до тех пор у плитки «проверяю…». Поиск — по названию и назначению, на
// клиенте, без задержки. Согласие — перед каждым подключением: без галочки «Подключить» неактивна; сервер тоже
// проверяет (409 code=consent, consents.py). Логотипы — только официальные знаки (js/logos.js) или нейтральная буква.

const css = typeof document === "undefined" ? null : document.createElement("style");   // node (тесты) — без стилей
const CSS = `
.cn-search { position: sticky; top: max(0px, calc(var(--nz-top, 8px) - 8px)); z-index: 2; transition: top .2s var(--ease-out); background: var(--bg-canvas); padding: 4px 0 8px; }
.cn-search .inp { display: flex; align-items: center; gap: 8px; }
.cn-search input { flex: 1; min-width: 0; }
.cn-cat { margin-top: 4px; scroll-margin-top: calc(max(0px, var(--nz-top, 8px) - 8px) + 104px); }
.cn-jump { display: flex; gap: 6px; overflow-x: auto; padding: 8px 0 2px; scrollbar-width: none; -webkit-mask-image: linear-gradient(90deg, #000 calc(100% - 28px), transparent); mask-image: linear-gradient(90deg, #000 calc(100% - 28px), transparent); padding-right: 28px; }   /* T719: край полосы тает — видно, что можно листать */
.cn-jump::-webkit-scrollbar { display: none; }
.cn-jump button { flex: none; min-height: 44px; padding: 4px 12px; border-radius: var(--radius-pill); border: 1px solid var(--border-subtle); background: var(--bg-surface); color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.cn-jump button[hidden] { display: none; }
/* компактные строки: значок, название, одна строка пояснения, статус справа */
.cn-cat .tiles { grid-template-columns: 1fr; gap: 6px; }
@media (min-width: 900px) { .cn-cat .tiles { grid-template-columns: repeat(2, 1fr); } }
.cn-cat .tile { display: grid; grid-template-columns: minmax(0, 1fr) auto; column-gap: 10px; row-gap: 0; align-items: center; min-height: 0; padding: 8px 12px; }
.cn-cat .tile .tl-head { grid-column: 1; grid-row: 1; min-width: 0; }
.cn-cat .tile .tl-head .tl-title { overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow-wrap: anywhere; }   /* T719: название — до двух строк, не «Почта для входа и о…» */
.cn-cat .tile > small:not(.chip) { grid-column: 1; grid-row: 2; padding-left: 46px; margin-top: -4px; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }   /* T584: пояснение — до двух строк, не обрезается на полуслове */
.cn-cat .tile .chip, .cn-cat .tile small.chip { grid-column: 2; margin: 0; align-self: center; justify-self: end; }
.cn-cat .tile .cn-st { margin-top: 0; }
.cn-cat .tile[data-more] { display: flex; align-items: center; gap: 10px; }   /* группа — под липким поиском и шапкой не прячется */
.cn-intro { position: relative; padding-right: 44px; } .cn-x { position: absolute; top: -2px; right: 0; border: 0; background: none; color: var(--text-muted); padding: 4px; min-width: 44px; min-height: 44px; }
.cn-fold { display: flex; align-items: center; gap: 6px; width: 100%; border: 0; background: none; padding-left: 0; text-align: left; cursor: pointer; }
.cn-fold .i { transition: transform .15s; } .cn-fold.off .i { transform: rotate(-90deg); }
.cn-cat[hidden], .tile[hidden], .cn-conn .chip[hidden] { display: none !important; }
.tile .cn-st { align-self: flex-start; margin-top: auto; }
.tile.cn-err { border-color: color-mix(in srgb, var(--status-danger) 45%, var(--border-subtle)); }
.tile.cn-off { background: var(--bg-subtle); box-shadow: none; }
.tile.cn-off .mono { opacity: .7; }
.cn-empty { text-align: center; padding: 18px 8px; color: var(--text-secondary); }
.cn-empty .btn { width: auto; margin-top: 10px; }
.tile.skel { min-height: 112px; }
.tile.skel i { width: 36px; height: 36px; border-radius: 10px; } .tile.skel i + i { width: 70%; height: 12px; } .tile.skel i + i + i { width: 50%; }
.cn-consent .cn-what { margin: 0 0 10px; }
.cn-consent ul { margin: 8px 0 12px; padding-left: 20px; }
.cn-consent ul li { margin: 0 0 6px; }
.cn-consent .cn-mine { font-weight: 600; }
.cn-check { display: flex; gap: 10px; align-items: flex-start; min-height: 44px; padding: 10px 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md); margin: 10px 0; cursor: pointer; }
.cn-check input { width: 20px; height: 20px; margin: 1px 0 0; flex: none; accent-color: var(--accent-primary); }
.cn-ver { color: var(--text-muted); font-size: calc(12px * var(--fz, 1)); margin-top: 8px; }
`;
if (css) { css.textContent = CSS; document.head.append(css); }

// ---------- кэш каталога: окно «Подключения» — сразу, без ожидания `claude mcp list` ----------
const KEY = () => "gp.conn.catalog.v1:" + (meta?.role || "") + ":" + (meta?.uid ?? "") + (FOCUS ? ":focus" : "");
export function cached() {
  try { const d = JSON.parse(localStorage.getItem(KEY()) || "null"); return d && Array.isArray(d.presets) ? { ...d, servers: null } : null; }
  catch (e) { return null; }
}
export function remember(d) {
  try {
    const { presets, connectors, connectors_url, personal, cats, cards, focus, shared, needs_space } = d;
    localStorage.setItem(KEY(), JSON.stringify({ presets, connectors, connectors_url, personal, cats, cards, focus, shared, needs_space }));
  } catch (e) { /* приватное окно — без кэша */ }
}

// ---------- каталог ----------
// Сегменты (владелец 19.12): что человеку нужно, а не как устроен каталог. Раздел каталога (cat) → сегмент; неизвестный → «Данные»
export const SEGS = [["link", "Связь", ["messengers", "mail"]], ["models", "Модели и подписки", ["ai"]],   // «Связь» — первой (T575)
  ["data", "Данные", ["docs", "research", "other"]], ["pc", "Компьютеры", []], ["biz", "Для бизнеса", []], ["dev", "Для работы с кодом", []],
  ["harness", "Только в Claude", []]];     // только в Claude (аккаунт claude.ai) — свёрнутый блок внизу
// Разработческое — отдельная группа (решение 0015): серверы MCP, трекеры и репозитории, свой сервер; видна в режиме разработчика
const DEV_IDS = new Set(["github", "linear", "atlassian", "context7", "http", "stdio"]);
export const segOf = (cat, id = "") => DEV_IDS.has(id) ? "dev" : (SEGS.find((s) => s[2].includes(cat)) || SEGS[2])[0];
export const devOn = () => typeof dev !== "function" || dev("dev_models_mcp");
const low = (s) => String(s || "").toLowerCase().replace(/ё/g, "е");
// Поиск без задержки: все слова запроса — в названии, назначении (описании), id или названии раздела.
export const hay = (x, catTitle = "") => low([x.title, x.about, x.id, catTitle].join(" "));
export const words = (q) => low(q).trim().split(/\s+/).filter(Boolean);
export const hit = (ws, s) => ws.every((w) => s.includes(w));
export const pick = (list, q, catTitle = () => "") => { const ws = words(q); return list.filter((x) => hit(ws, hay(x, catTitle(x.cat)))); };
const pname = (s) => s.name.replace(/^claude\.ai /, "").replace(/^plugin:[^:]+:/, "");
const chip = (st) => ({
  on: `<small class="chip ok cn-st">${ic("check", "s16")}подключено</small>`,
  err: '<small class="chip bad cn-st">ошибка</small>',
  auth: '<small class="chip s-approval cn-st">нужен вход</small>',
  off: '<small class="chip cn-st">не подключено</small>',
  wait: '<small class="chip cn-st">проверяю…</small>',
  info: '<small class="chip cn-st">официальный путь</small>',
  no: '<small class="chip bad cn-st">не поддерживается</small>',
}[st]);

// «Подключено владельцем» (T358): только названия и состояние, без кнопок — это не ваши подключения, а общие
function sharedBlock(d) {
  const xs = d.shared || []; if (!xs.length) return "";
  const kind = { agent: "агент", model: "модель" };
  return `<div class="section">Подключено владельцем</div><div class="conn cn-conn cn-shared">${xs.map((x) =>
    `<span class="chip" title="${esc(kind[x.kind] || "")}">${ic("check", "s16")}${esc(x.title || x.id)}${kind[x.kind] ? ` · ${esc(kind[x.kind])}` : ""}</span>`).join("")}</div>
    <p class="note">Это настроил владелец — вам оно доступно, менять нельзя.</p>`;
}
// Сервер шаблона: по любому известному имени (mcp.py SAME), работающий — первым. Копия каталога из кэша имён не знает — по id
export function serverOf(p, srv) {
  const xs = (srv || []).filter((s) => (p.names || [p.id]).includes(s.name));
  return xs.find((s) => s.ok) || xs[0] || null;
}
const down = (s) => /auth/i.test(s.state || "") ? "auth" : "err";   // «нужен вход» — не «ошибка»: человеку делать разное
function items(d) {
  const srv = d.servers, out = [];
  const presetSt = (p) => { const s = serverOf(p, srv); return !srv ? "wait" : !s ? "off" : s.ok ? "on" : down(s); };
  const connSt = (c) => {
    if (!srv) return "wait";
    const s = srv.filter((x) => x.name.startsWith("claude.ai ") && low(x.name).includes(low(c.match)));
    return s.some((x) => x.ok) ? "on" : s.length ? down(s[0]) : "off";
  };
  const ex = meta?.role === "owner" && !FOCUS ? exReg() : null;
  if (ex) for (const x of [...ex.executors, ...ex.providers]) {   // единый реестр (GAS-79): все исполнители и поставщики со статусом
    // поставщик по ключу — форма ключа (нет ключа, доступен, не проверен); остальное — «Как включить» с нужным действием
    const keyed = x.kind === "provider" && x.key !== undefined && ["available", "not_connected", "unknown"].includes(x.status);
    out.push({ cat: "ai", attr: keyed ? `data-prof="${esc(x.id)}"` : `data-ex="${esc(x.kind + ":" + x.id)}"`, id: x.id, cn: "ex:" + x.kind + ":" + x.id, title: x.title, about: exWhy(x), st: "x", ex: x.status });
  } else if (meta?.role === "owner" && !FOCUS) for (const p of (meta?.profiles || []).filter((x) => x.needs_key)) {
    const no = p.allowed === false;                    // недоступен в стране по условиям поставщика
    out.push({ cat: "ai", attr: `data-prof="${esc(p.id)}"`, id: p.id, cn: "prof:" + p.id, title: p.title, about: no ? p.denied || DENY : p.about || "", st: no ? "no" : p.key ? (p.not_ready ? "err" : "on") : "off" });
  }
  // Один сервис — одна строка. Где у сервиса несколько способов (сервер пульта и коннектор claude.ai), строка одна, а способ
  // выбирается в карточке (рекомендуемый — сервер пульта: работает с любым агентом). Коннекторы, у которых другого способа нет,
  // — отдельный свёрнутый блок «Только в Claude»: они работают только в Claude и не мешают основному списку.
  const wayOf = {};
  (d.connectors || []).forEach((c, i) => { const k = c.alt ? (d.presets || []).findIndex((p) => p.id === c.alt) : -1; if (k >= 0) wayOf[k] = i; });
  (d.presets || []).forEach((p, i) => {
    if (p.id === "stdio" || p.id === "http" || p.id === "icloud") return;      // iCloud — своя карточка (calkeys.js)
    const way = wayOf[i], ci = way === undefined ? null : d.connectors[way];
    const st = presetSt(p), viaClaude = ci && connSt(ci) === "on";
    out.push({ cat: p.cat || "other", attr: `data-p="${i}"${way === undefined ? "" : ` data-ways="${way + 1}"`}`, id: p.id, title: p.title, about: p.about,
      cn: "p:" + p.id, own: st, cnw: ci ? "c:" + ci.id : "", wst: ci ? connSt(ci) : "",
      st: st !== "on" && viaClaude ? "on" : st, any: p.providers === "all", ways: way !== undefined });   // работает хотя бы один способ — подключено
  });
  (d.connectors || []).forEach((c, i) => { if (!Object.values(wayOf).includes(i)) out.push({ cat: c.cat || "other", attr: `data-c="${i}"`, id: c.id, cn: "c:" + c.id, title: c.title, about: c.about, st: connSt(c), claude: true, harness: true }); });
  const msgSection = CHAN();   // у владельца Telegram, WhatsApp и MAX — в «Мессенджерах» (js/messengers.js)
  for (const c of d.cards || []) if (!(msgSection && ["telegram", "whatsapp", "max"].includes(c.id)) && !(ex && ["claude", "openai"].includes(c.id))) out.push({ cat: c.cat || "other", attr: `data-card="${esc(c.id)}"`, id: c.id, cn: "card:" + c.id, title: c.title, about: c.about, st: c.state === "off" ? "no" : "info" });
  return out;
}
const short = (s) => String(s || "").split(":")[0].split(" — ")[0];
// Реестр исполнителей и поставщиков (js/executors.js, GET /api/executors): грузится один раз за ttl, потом — перерисовка
let EX = null, EXQ = false;
function exReg() {
  if (!EXQ && typeof part === "function") {
    EXQ = true;
    part("executors").then((m) => m.load()).then((r) => { if (r !== EX) { EX = r; if (typeof renderMcp === "function") renderMcp(true); } })
      .catch(() => {}).finally(() => { EXQ = false; });
  }
  return EX;
}
const exWhy = (x) => (typeof DICT !== "undefined" && DICT["ex.why." + x.why] != null ? T("ex.why." + x.why, x.vars || {}) : x.reason || "");
const EX_CLS = { available: "on", temporarily_unavailable: "cn-err", connection_error: "cn-err", blocked_by_policy: "cn-off" };
const exChip = (st) => `<small class="chip cn-st${st === "available" ? " ok" : ["temporarily_unavailable", "connection_error"].includes(st) ? " bad" : ["needs_auth", "limit_exhausted"].includes(st) ? " s-approval" : ""}">${st === "available" ? ic("check", "s16") : ""}${esc(T("ex.st." + st))}</small>`;
// Код плитки и состояние способа — для складывания (js/connfold.js); у плитки с двумя способами второй — data-cnw
const code = (x) => ` data-cn="${esc(x.cn || "")}"${x.ex ? "" : ` data-cnst="${x.own || x.st}"`}${x.cnw ? ` data-cnw="${esc(x.cnw)}" data-cnwst="${x.wst}"` : ""}`;
function tile(x) {
  const head = `<div class="tl-head">${mono(x.title, x.id)}<span class="tl-title">${esc(x.title)}</span></div>`;
  if (x.ex) return `<button class="tile ${EX_CLS[x.ex] || ""}" ${x.attr}${code(x)} data-s="${esc(hay(x))}">${head}<small>${esc(x.about)}</small>${exChip(x.ex)}</button>`;
  const cls = x.st === "on" ? "on" : x.st === "err" ? "cn-err" : x.st === "no" ? "cn-off" : "";
  return `<button class="tile ${cls}" ${x.attr}${code(x)} data-s="${esc(hay(x))}">${head}
    <small>${esc(short(x.about))}</small>${x.claude && dev() ? `<small class="chip space">${esc(T("int.claude.chip"))}</small>` : ""}${x.any && dev() ? `<small class="chip" title="${esc(T("int.any.note"))}">${esc(T("int.any.chip"))}</small>` : ""}${chip(x.st)}</button>`;
}
const NOTE_KEY = "gp.hide.connNote", ON_KEY = "gp.fold.connOn";
const hideNote = () => { try { return localStorage.getItem(NOTE_KEY) === "1"; } catch (e) { return false; } };
const foldOn = () => { try { return localStorage.getItem(ON_KEY) === "1"; } catch (e) { return false; } };
const memo = (k, v) => { try { v ? localStorage.setItem(k, "1") : localStorage.removeItem(k); } catch (e) { /* без памяти — на этот раз */ } };

export function skeleton() {
  const sk = '<div class="tile skel"><i></i><i></i><i></i></div>';
  return `<div class="cn-search"><div class="inp"><input type="search" placeholder="Найти сервис" disabled aria-label="Найти сервис"></div></div>
    <div class="section">Подключено</div><div class="card skel"><i class="sk-name"></i><i class="sk-meta"></i></div>
    <div class="section">${SEGS[0][1]}</div><div class="tiles">${sk.repeat(4)}</div>`;
}

// Плитки-входы в «Компьютеры» и «Для бизнеса»: те же условия, что у прежних пунктов настроек (settings.js) — одна логика
// для владельца, участника и пространства, разница только в правах
const entry = (go, title, about, hay, cn = "go:" + go) => `<button class="tile" data-go="${go}" data-cn="${esc(cn)}" data-s="${esc(low(title + " " + about + " " + hay))}"><div class="tl-head">${mono(title, go)}<span class="tl-title">${esc(title)}</span></div><small>${esc(about)}</small></button>`;
// Группа «Apple» внутри «Данных» (T297): что и как подключается — честно. Календарь и почта iCloud — сервером, паролем
// приложения; Напоминания, Заметки и Календарь Мака открытого серверного протокола не имеют — только через Мак человека
// (мост «Компьютеры», пока у владельца). Нет доступа — неактивная плитка с причиной, а не кнопка-пустышка.
// Недоступная плитка человеку (не владельцу): «Попросить администратора» — запрос уходит владельцу через отзыв (T547)
const askBtn = (title) => meta?.role && !["owner", "viewer"].includes(meta.role) && !FOCUS
  ? `<button class="btn ghost sm" type="button" data-askadm="${esc(title)}">${LANG === "en" ? "Ask the administrator" : "Попросить администратора"}</button>` : "";
const off = (title, about, hay, id, cn = "") => `<div class="tile cn-off" aria-disabled="true" data-cn="${esc(cn)}" data-s="${esc(low(title + " " + about + " " + hay))}"><div class="tl-head">${mono(title, id)}<span class="tl-title">${esc(title)}</span></div><small>${esc(about)}</small>${askBtn(title)}</div>`;
export function appleGroup(d) {
  if (d.focus || meta?.role === "viewer") return "";
  const owner = meta?.role === "owner" && !meta?.space, mac = (title, about, hay, id) => owner
    ? entry("bridge", title, about, hay + " apple мак mac мост", "apple:" + id)
    : off(title, "Нужен ваш Mac с мостом «Компьютеры» — пока только у владельца", hay + " apple мак mac", id, "apple:" + id);
  const tiles = [
    entry("icloud", "Календарь iCloud", meta?.space ? "Apple ID и пароль приложения — только чтение; хранится у вашего пространства" : "Apple ID и пароль приложения — только чтение; пароль хранится у вас", "календарь icloud apple события"),
    CHAN() ? entry("mailicloud", "Почта iCloud", "адрес и пароль приложения; письма читаются, отправка — после «Да»", "почта icloud apple письма mail")
      : off("Почта iCloud", "Почту подключает владелец пульта", "почта icloud apple письма mail", "mail", "go:mailicloud"),
    mac("Напоминания", "через ваш Mac: читать списки, новое — после «Да»", "напоминания reminders задачи", "reminders"),
    mac("Заметки", "через ваш Mac: читать, новая — после «Да»", "заметки notes", "notes"),
    mac("Календарь Mac", "через ваш Mac: события за период", "календарь mac события", "cal")].join("");
  return `<div class="cn-sub cn-apple"><div class="s-lbl">Apple</div><div class="tiles">${tiles}</div></div>`;
}

export function goTiles(id, d) {
  if (d.focus) return "";
  if (id === "link" && meta?.role !== "viewer") return [
    typeof isGuest === "function" && isGuest() ? entry("tg", "Telegram", "ответы помощника — в телефон, даже когда страница закрыта", "бот уведомления") : "",
    entry("email", "Почта для входа и оповещений", "вход по коду из письма, второй фактор, письма о важном", "email письмо вход"),
    entry("push", "Уведомления на телефон", "когда помощник ответил или ждёт вас", "пуш уведомления телефон"),
    meta?.space && CHAN() ? entry("mailbox", "Почта: Gmail, Яндекс, Mail.ru", "адрес и пароль приложения; помощник читает письма, отправка — после «Да»", "почта gmail google яндекс yandex mail.ru мейл письма ящик") : ""].join("");
  if (id === "data" && meta?.space && ["member", "admin"].includes(meta?.role)) return [   // «Данные» человека пространства (0015)
    entry("gcal", "Календарь Google", "по ссылке iCal — только чтение; ссылка хранится у вашего пространства", "календарь google ical события встречи"),
    `<div class="tile cn-off" aria-disabled="true" data-s="диск документы файлы"><div class="tl-head">${mono("Диск", "drive")}<span class="tl-title">Диск и документы</span></div><small>В пространстве их подключает владелец</small>${askBtn("Диск и документы")}</div>`].join("");
  if (id === "dev" && meta?.space && meta?.role !== "viewer") return entry("smcp", "Серверы пространства", "GitHub, Linear, поиск, свой сервер — ключи хранятся у пространства", "mcp github linear сервер");
  if (id === "pc" && meta?.role === "owner") return entry("bridge", "Компьютеры — ваш браузер", "пульт управляет Chrome на вашем компьютере", "мост chrome браузер компьютер");
  if (id === "biz" && ((meta?.role === "owner" && !meta?.space) || (meta?.space && ["member", "admin"].includes(meta?.role))))
    return entry("apitokens", "Токены для 1С и CRM", "доступ к задачам и чатам по API; по умолчанию только чтение", "токен api 1с crm ключ доступа");
  return "";
}

export async function askAdmin(title) {                 // просьба уходит владельцу через отзыв (T547)
  try { await api("/api/feedback", { text: (LANG === "en" ? "Please connect: " : "Прошу подключить: ") + title, screen: "подключения" }); toast(LANG === "en" ? "Request sent" : "Запрос отправлен", 3500); }
  catch (err) { toast(errText(err, LANG === "en" ? "Could not send the request" : "Не получилось отправить просьбу"), 4000); }
}
export function render(box, d, keep) {
  if (!box.__go) {                                     // входы в «Компьютеры» и «Токены» — свои листы
    box.__go = 1;
    box.addEventListener("click", (e) => {
      const ask = e.target.closest("[data-askadm]");
      if (ask) return busy(ask, "…", () => askAdmin(ask.dataset.askadm));
      const g = e.target.closest("[data-go]"); if (!g) return;
      if (g.dataset.go === "bridge") part("bridge").then(() => bridgeSheet());
      else if (g.dataset.go === "apitokens") part("apitokens").then((m) => m.open());
      else if (g.dataset.go === "email") part("email").then(() => emailSheet());
      else if (g.dataset.go === "push") part("push").then((m) => m.open());
      else if (g.dataset.go === "tg") part("invite").then((m) => m.tgConnect());
      else if (g.dataset.go === "smcp") part("spacemcp").then((m) => m.open());
      else if (g.dataset.go === "icloud") part("calkeys").then((m) => m.icloudSheet(() => typeof loadMcp === "function" && loadMcp(true), { space: !!meta?.space }));
      else if (g.dataset.go === "mailicloud" || g.dataset.go === "mailbox") part("mailbox").then((m) => m.open(g.dataset.go === "mailicloud" ? "icloud" : ""));
      else if (g.dataset.go === "gcal") part("spacemcp").then((m) => m.open("", "gcal"));
    });
  }
  if (!box.__ex) {                                     // «Как включить» у исполнителя или поставщика без ключа
    box.__ex = 1;
    box.addEventListener("click", (e) => { const x = e.target.closest("[data-ex]"); if (x) part("executors").then((m) => m.how(x.dataset.ex)); });
  }
  const q = keep ? box.querySelector("#connQ")?.value || "" : "";
  const srv = d.servers || [], ok = srv.filter((s) => s.ok), bad = srv.filter((s) => !s.ok && s.removable);
  const all = items(d).map((x) => ({ ...x, seg: x.harness ? "harness" : segOf(x.cat, x.id) }));
  const note = d.focus ? (d.space ? "Здесь — подключения вашего пространства. Ресурсы владельца пульта по этой ссылке не видны."
      : "По этой ссылке видны только ваши подключения. Своё пространство с подключениями выдаёт владелец пульта.")
    : d.personal ? "Подключения у каждого свои: здесь — ваши, они работают в сессиях, которые открыли вы. Аккаунт и правила сервиса — на вас."
    : "Подключения у каждого человека пульта свои — здесь ваши. Аккаунт и правила сервиса — на вас.";
  const connected = !d.servers ? '<p class="note">Проверяю, что подключено…</p>'
    : ok.length ? `<div class="conn cn-conn">${ok.map((s) => `<span class="chip ok" data-s="${esc(low(s.name))}">${LOGOS?.byName(s.name) || ic("check", "s16")}${esc(pname(s))}</span>`).join("")}</div>`
    : '<p class="note">Пока ничего. Выберите сервис ниже.</p>';
  box.innerHTML = `<div class="cn-search"><div class="inp">${ic("search")}<input id="connQ" type="search" placeholder="Найти сервис: название или для чего" aria-label="Найти сервис" autocomplete="off" value="${esc(q)}"></div></div>
    ${hideNote() ? "" : `<p class="note cn-intro">${note} <button type="button" class="cn-x" data-hide-note aria-label="Скрыть подсказку" title="Скрыть (вернуть — «Настройки» → «Вернуть скрытые подсказки»)">${ic("x", "s16")}</button></p>`}
    <button type="button" class="section cn-fold${foldOn() ? " off" : ""}" data-fold-on aria-expanded="${!foldOn()}">${ic("chev", "s16")}Подключено</button>
    ${foldOn() ? "" : connected}
    ${sharedBlock(d)}
    ${d.needs_space ? `<p class="note cn-needs">${esc(d.needs_space)}</p>` : ""}
    ${bad.map((s) => `<div class="card cn-bad" data-s="${esc(low(s.name))}" style="margin-top:8px;cursor:default"><div class="row">${LOGOS?.byName(s.name) || ""}<span class="name" style="flex:1">${esc(pname(s))}</span><span class="chip bad">${/auth/i.test(s.state) ? "нужен вход" : "ошибка"}</span>
      <button class="btn ghost sm" type="button" data-recheck="1" style="width:auto">Проверить</button>
      <button class="btn danger sm rm-inline" data-rm="${srv.indexOf(s)}">Отключить</button></div>
      <p class="note" style="margin:6px 0 0" data-why>${/auth/i.test(s.state) ? "Нужно войти заново: откройте сервис и подтвердите вход, затем нажмите «Проверить все»." : "Не удалось связаться с сервисом. Проверьте ключ или адрес и нажмите «Проверить все»; если не помогает — «Отключить» и подключите заново."}</p></div>`).join("")}
    ${SEGS.map(([id, title]) => {
      const mine = all.filter((x) => x.seg === id);
      const go = goTiles(id, d);
      const extra = id === "link" ? '<div id="msgKeys" class="cn-sub"></div>' : id === "data" ? appleGroup(d) + '<div id="calKeys" class="cn-sub"></div>' : "";
      const more = id === "data" && !d.focus ? `<button class="tile" data-more="1" data-s="другой сервис каталог вручную адрес программа mcp"><span class="mono">${ic("plus")}</span><span>Другой сервис</span><small>каталог claude.ai или вручную</small></button>` : "";
      if (!mine.length && !extra && !more && !go) return "";
      if (id === "dev" && !devOn()) return "";          // режим разработчика выключен — группы нет
      const models = id === "models" && meta?.role === "owner" && !FOCUS;   // ключи моделей — здесь (бывший блок «Модели»)
      if (id === "harness") return mine.length ? `<section class="cn-cat" data-cat="harness" data-t="${esc(low(title + " claude claude.ai коннекторы harness"))}"><details class="cn-harness"><summary class="section">${esc(title)} · ${mine.length}</summary>
        <p class="note">Работают только в Claude — через ваш аккаунт на claude.ai. Подключения пульта выше работают с любым агентом.</p><div class="tiles">${mine.map(tile).join("")}</div></details></section>` : "";
      return `<section class="cn-cat" data-cat="${esc(id)}" data-t="${esc(low(title))}"${models ? ' id="modelsBox" data-tour="models"' : ""}><div class="section">${esc(title)}</div>
        ${models ? `<p class="note">${EX ? esc(T("ex.conn.note")) : "Кроме Claude сессия может работать на моделях других поставщиков — по их ключу. Поставщик выбирается при «Новой сессии»."}</p>` : ""}
        ${mine.length || more || go ? `<div class="tiles">${id === "link" ? go : ""}${mine.filter((x) => x.st !== "no").map(tile).join("")}${id === "link" ? "" : go}${mine.filter((x) => x.st === "no").map(tile).join("")}${more}</div>` : ""}${extra}</section>`;
    }).join("")}
    <div class="cn-empty" id="connNone" hidden>Ничего не нашлось<br><button class="btn ghost sm" id="connReset">${ic("x")}Сбросить поиск</button></div>
    ${d.focus ? "" : `<button class="btn ghost" id="mcpRefresh" style="margin-top:12px">${ic("refresh")}Обновить список</button>`}`;
  const secs = [...box.querySelectorAll(".cn-cat")];
  if (secs.length > 2) {                                  // быстрый переход по группам: чипы под поиском
    box.querySelector(".cn-search").insertAdjacentHTML("beforeend", `<nav class="cn-jump" aria-label="Группы">${secs.map((x) => `<button type="button" data-jump="${esc(x.dataset.cat)}">${esc(x.querySelector(".section").textContent)}</button>`).join("")}</nav>`);
    box.querySelector(".cn-jump").onclick = (e) => { const b = e.target.closest("[data-jump]"); if (b) box.querySelector(`.cn-cat[data-cat="${b.dataset.jump}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" }); };
  }
  box.querySelector("[data-hide-note]")?.addEventListener("click", () => { memo(NOTE_KEY, true); box.querySelector(".cn-intro")?.remove(); });
  box.querySelector("[data-fold-on]")?.addEventListener("click", () => { memo(ON_KEY, !foldOn()); render(box, d, true); });
  const inp = box.querySelector("#connQ");
  inp.oninput = () => filter(box);
  box.querySelector("#connReset").onclick = () => { inp.value = ""; filter(box); inp.focus(); };
  if (q) filter(box);
  tileStatus(box, d);
  part("connfold").then((m) => m.wire(box, { filter, chip, ask: askAdmin })).catch(() => {});   // один сервис — одна плитка (T622)
}

// Статус на плитках-входах: почта для входа, уведомления, ящики, календари — подключено, ошибка или нет (T547). Не знаем — не пишем
async function tileStatus(box, d) {
  const cc = await part("connectcard"), srv = d.servers, at = (go) => box.querySelector(`.tile[data-go="${go}"]`);
  const put = (go, st) => {
    const t = at(go); if (!t || !st) return;
    t.querySelector(".cn-st")?.remove(); t.dataset.cnst = st;
    t.querySelector(".tl-head")?.insertAdjacentHTML("beforeend", st === "auth" ? chip(st) : cc.status(st));
  };
  if (at("email")) api("/api/email").then((i) => put("email", i?.address ? "on" : "off")).catch(() => {});
  if (at("push")) api("/api/push/devices").then((i) => put("push", (i?.devices || []).length ? "on" : "off")).catch(() => {});
  if (CHAN() && (at("mailbox") || at("mailicloud"))) api("/api/mailbox").then((i) => {
    const st = (xs) => !xs.length ? "off" : xs.some((x) => x.state === "error") ? "err" : xs.some((x) => x.state === "connected") ? "on" : "";
    const all = i?.boxes || []; put("mailbox", st(all)); put("mailicloud", st(all.filter((x) => /(^|\.)(me|icloud|mac)\.com$/i.test(x.host || ""))));
  }).catch(() => {});
  if (srv) for (const id of ["icloud", "gcal"]) {        // у владельца iCloud может жить внутри сервера «calendar» — тогда не знаем
    const s = serverOf((d.presets || []).find((p) => p.id === id) || { id }, srv);
    put(id, s ? (s.ok ? "on" : down(s)) : meta?.space ? "off" : "");
  }
}

// Поиск: по названию, назначению и разделу; подразделы (мессенджеры, календари) — по их тексту.
export function filter(box) {
  const ws = words(box.querySelector("#connQ")?.value || ""), ok = (s) => hit(ws, s);
  let any = false;
  box.querySelectorAll(".cn-cat").forEach((sec) => {
    const inCat = ws.length && ok(sec.dataset.t);
    let n = 0;
    // сложенные плитки (js/connfold.js) человеку не видны: за них отвечает общая плитка сервиса
    sec.querySelectorAll(".tile[data-s]").forEach((t) => { const on = !ws.length || inCat || ok(t.dataset.s); t.hidden = !on; n += on && !t.classList.contains("cn-folded"); });
    sec.querySelectorAll(".cn-sub:not(.cn-folded)").forEach((x) => {
      const ts = [...x.querySelectorAll(".tile[data-s]:not(.cn-folded)")];
      const on = !ws.length || inCat || (ts.length ? ts.some((t) => !t.hidden) : ok(low(x.textContent)));
      x.hidden = !on; n += on && !!x.textContent.trim();
    });
    sec.hidden = ws.length > 0 && !n; any ||= n > 0;
    const dt = sec.querySelector("details.cn-harness"); if (dt) dt.open = ws.length > 0 && n > 0;      // поиск раскрывает свёрнутый блок
    const jb = box.querySelector(`.cn-jump [data-jump="${sec.dataset.cat}"]`); if (jb) jb.hidden = sec.hidden;
  });
  box.querySelectorAll(".cn-conn .chip[data-s], .cn-bad").forEach((c) => { c.hidden = ws.length > 0 && !ok(c.dataset.s); });
  box.querySelector("#connNone").hidden = !ws.length || any;
}

// Карточка без кнопки «Подключить»: официальный путь или «не поддерживается» — и почему.
export function card(d, id) {
  const c = (d.cards || []).find((x) => x.id === id); if (!c) return;
  if (id === "mail" && CHAN()) return part("mailbox").then((m) => m.open());   // ящик подключается здесь
  sSheet("int.card", c.title, `<div class="hero">${mono(c.title, c.id)}<h2 class="serif">${esc(c.title)}</h2></div>
    <div class="result ${c.state === "off" ? "bad" : "wait"}">${ic(c.state === "off" ? "warn" : "info")}<span>${esc(c.about)}</span></div>
    <p class="note">Пульт подключает сервисы только официальными способами — по правилам самого сервиса.</p>
    ${!PERS() && !FOCUS ? `<div class="scn-opts"><button class="btn" type="button" data-ask="1" style="min-height:44px">${ic("mail")}<span>Попросить администратора</span></button></div>` : ""}`,
  async (b, bg) => {                                   // не владелец: не тупик, а просьба администратору (UX-обзор T327)
    if (!b?.dataset?.ask) return;
    b.disabled = true;
    try { await api("/api/feedback", { text: `Прошу подключить: ${c.title}`, screen: "подключения · " + c.title }); bg.remove(); toast("Просьба отправлена администратору", 3500); }
    catch (e) { b.disabled = false; toast(errText(e, "Не получилось подключить"), 4000); }
  });
}

// ---------- согласие перед подключением ----------
// Права до подключения (штаб 26.11, аудит Atoms п. 3): только то, что знает каталог пульта (mcp.py / routes/integrations):
// куда идут данные — адрес сервера MCP из шаблона, программа на сервере пульта или коннектор аккаунта Claude; что
// понадобится — поля шаблона. Ничего не додумываем: нет сведений — строки нет.
function facts(it) {
  const cat = typeof mcpData !== "undefined" ? mcpData : null, id = String(it.what || "");
  const p = id.startsWith("mcp:") ? cat?.presets?.find((x) => "mcp:" + x.id === id) : null;
  const rows = [];
  if (id.startsWith("connector:")) rows.push(["Куда идут данные", "через ваш аккаунт Claude (коннектор claude.ai) — пульт ключей не хранит"]);
  if (p?.url) {
    let host = ""; try { host = new URL(p.url).host; } catch (e) { /* адрес с {base} — его вписывает человек */ }
    rows.push(["Куда идут данные", host ? "сервер " + host + " (" + p.title + ")" : "ваш сервер " + p.title + " — адрес, который вы впишете"]);
  } else if (p) rows.push(["Где работает", "программа на сервере пульта, не у стороннего MCP-сервера"]);
  if (p) {
    const need = (p.fields || []).filter((f) => !f.optional).map((f) => f.label), opt = (p.fields || []).filter((f) => f.optional).map((f) => f.label);
    rows.push(["Что понадобится", need.length ? need.join(", ") : opt.length ? "ничего обязательного; по желанию — " + opt.join(", ") : "ключ не нужен"]);
  }
  return rows.map(([k, v]) => `<p class="cn-what"><b>${esc(k)}:</b> ${esc(v)}.</p>`).join("");
}
let C = null;
export function reset() { C = null; }
export async function given(what) { try { C ||= await api("/api/consent"); return C.given.includes(what); } catch (e) { return false; } }
// Согласие без отдельного листа: человек поставил галочку в карточке (js/connectcard.js) — записываем то же, что и лист
export async function consentLine() { C ||= await api("/api/consent"); return { check: C.check, points: C.points, given: C.given }; }
export async function agree(it) {
  C ||= await api("/api/consent");
  if (!C.given.includes(it.what)) { await api("/api/consent", { what: it.what, title: it.title, accepted: true }); C.given.push(it.what); }
  return true;
}
export async function ask(it) {
  try { C ||= await api("/api/consent"); } catch (e) { toast(errText(e, "Условия не загрузились"), 4500); return false; }
  if (C.given.includes(it.what)) return true;
  return new Promise((res) => {
    let done = false;
    const html = `<div class="cn-consent">${it.id ? `<div class="hero">${mono(it.title, it.id)}<h2 class="serif">${esc(it.title)}</h2></div>` : ""}
      <p class="cn-what"><b>Что подключается:</b> ${esc(it.title)}${it.kind ? " — " + esc(it.kind) : ""}.</p>
      <p class="cn-what"><b>Что сможет агент:</b> ${esc(it.can || it.about || "читать и делать в сервисе то, что разрешает подключение")}.</p>
      ${facts(it)}
      <ul class="note">${C.points.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>
      <p class="cn-mine">Аккаунт и соблюдение правил сервиса — на вас.</p>
      <label class="cn-check"><input type="checkbox" data-agree><span>${esc(C.check)}</span></label>
      <button class="btn wide" type="button" data-ok disabled>${ic("check")}Подключить</button>
      <div class="cn-ver">Версия текста ${esc(C.v)} — дата и версия сохранятся на сервере пульта.</div></div>`;
    const bg = sSheet("int.consent", "Подключение: " + it.title, html, async (b) => {
      if (!b.hasAttribute("data-ok")) return;
      b.disabled = true;
      try {
        await api("/api/consent", { what: it.what, title: it.title, accepted: true });
        C.given.push(it.what); done = true; bg.remove(); res(true);
      } catch (e) { toast(errText(e, "Не получилось подключить"), 4500); b.disabled = false; }
    }, "Отмена");
    const box = bg.querySelector("[data-agree]"), ok = bg.querySelector("[data-ok]");
    box.onchange = () => { ok.disabled = !box.checked; };
    new MutationObserver((_, o) => { if (!bg.isConnected) { o.disconnect(); if (!done) res(false); } }).observe(document.body, { childList: true });
  });
}


// Несколько способов у одного сервиса: выбор в карточке, рекомендуемый — первым (сервер пульта: с любым агентом)
export function ways(d, pi, ci, openPreset, openConnector) {
  const p = d.presets[pi], c = d.connectors[ci];
  const bg = sSheet("int.ways", p.title, `<div class="hero">${mono(p.title, p.id)}<h2 class="serif">${esc(p.title)}</h2></div>
    <p class="note">Как подключить ${esc(p.title)}? Выберите способ.</p>
    <button class="btn cc-main" type="button" data-way="p">${ic("puzzle")}Через пульт — рекомендуем</button>
    <p class="note">Ключ или вход — у вас, работает с любым агентом: Claude, Codex, Hermes и другими.</p>
    <button class="btn ghost" type="button" data-way="c">${ic("ext")}Через аккаунт Claude (claude.ai)</button>
    <p class="note">Коннектор вашего аккаунта на claude.ai — работает только в Claude.</p>`,
    (b) => { if (!b.dataset.way) return; bg.remove(); b.dataset.way === "p" ? openPreset(p) : openConnector(c); }, "Отмена");
}
