// Панель чатов (как в ChatGPT / Claude.ai) — вынесена из index.html (потолок размера ядра, T755).
// Тела — без изменений; общие имена ядра (NAV, DRAFT, popMenu, undoBar, closePop…) берутся из глобальной области страницы.
// Грузится заранее при старте; заглушки navOpen/renderNav/… в ядре ждут её.

function navTime(ts) {  // сегодня — время, вчера — «вчера», раньше — дата
  if (!ts) return "";
  const d = new Date(ts * 1000), now = new Date(), p = (x) => String(x).padStart(2, "0");
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(), diff = Math.round((day(now) - day(d)) / 864e5);
  return diff <= 0 ? `${p(d.getHours())}:${p(d.getMinutes())}` : diff === 1 ? "вчера" : `${p(d.getDate())}.${p(d.getMonth() + 1)}`;
}
const navBtns = (x, pinOk) => (pinOk ? `<button class="nb npin" type="button" data-npin aria-label="${x.pinned ? "Открепить" : "Закрепить"}" title="${x.pinned ? "Открепить" : "Закрепить"}">${ic("pin")}</button>` : "")
  + `<button class="nb nmore" type="button" data-nmore aria-label="Действия" title="Действия" aria-haspopup="menu">${ic("more")}</button>`;
// строка под названием (#189): модель · усилия · контекст; точка справа — новый ответ, который вы не открывали
const navMeta = (s) => [s.model, s.effort && "усилия " + (EFFORT_RU[s.effort] || s.effort), ctxUsed(s) == null ? "" : "контекст " + ctxUsed(s) + "%"].filter(Boolean).join(" · ");
const ordBy = (grp, list, key) => { const o = projData?.order?.[grp]; if (!o?.length) return list; const ix = new Map(o.map((k, i) => [k, i]));
  return [...list].sort((a, b) => (ix.get(key(a)) ?? 1e9) - (ix.get(key(b)) ?? 1e9)); };
const og = (grp, k) => ` data-og="${esc(grp + "|" + k)}"`;
function navRow(s, sub, grp) {
  const st = ST[s.status] || ST.idle, name = dn(s), nw = isNew(s), mt = navMeta(s), tip = name + (s.title && s.title !== name ? " — «" + s.title + "»" : "") + " — " + st.label + (nw ? " · новый ответ" : "") + (mt ? " · " + mt : "");   // модель, контекст — в подсказке
  return `<div class="nrow${s.id === current && view === "session" ? " on" : ""}${s.pinned ? " pinned" : ""}${sub ? " sub" : ""}${nw ? " new" : ""}" data-nw="${esc(s.id)}"${grp ? og(grp, skey(s)) : ""} role="listitem" tabindex="0" title="${esc(tip)}">`
    + `<span class="sdot ${st.cls}" title="${esc(st.label)}"></span><span class="ntx"><span class="nm">${esc(name)}</span></span>${nw ? '<span class="nnew" title="Новый ответ"></span>' : ""}<span class="tm">${esc(navTime(lastMsg(s)))}</span>${navBtns(s, canPin(s))}</div>`;
}
function navProj(p, list, open, grp) {
  const n = p.waiting ? p.waiting + (p.waiting % 10 === 1 && p.waiting % 100 !== 11 ? " ждёт" : " ждут") : String(p.chats || list.length || "");   // число чатов — то же, что на карточке проекта (T351)
  const add = meta?.role !== "viewer" ? `<button class="nb nadd" type="button" data-nnew aria-label="Новый чат в проекте" title="Новый чат в проекте">${ic("plus")}</button>` : "";
  return `<div class="nrow proj${p.pinned ? " pinned" : ""}" data-np="${esc(p.id)}"${og(grp || "proj", "P" + p.id)} role="listitem" tabindex="0" aria-expanded="${open}" title="${esc(p.name)}">${ic("chevron", "nchev")}<span class="nm">${esc(p.name)}</span><span class="tm">${esc(n)}</span>${add}${navBtns(p, canPin(p))}</div>`
    + (open ? ordBy("p:" + p.id, list, skey).map((s) => navRow(s, true, "p:" + p.id)).join("") + `<div class="nrow sub all" data-nall="${esc(p.id)}" role="listitem" tabindex="0"><span class="nm">Все чаты проекта${p.chats ? " · " + p.chats : ""}</span></div>` : "");
}
// FINDER:begin — поиск чатов и окон (GAS-123 У4): латиница и кириллица — одно и то же («газ пульт» = gas-pult), «гп»/«gp» —
// первые буквы слов, число находит окна, где оно есть в имени. Порядок: слово целиком → начало слова → вхождение.
const FOLD_MAP = { а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "e", э: "e", ж: "j", з: "s", и: "i", й: "i", ы: "i", к: "k",
  л: "l", м: "m", н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ф: "f", х: "h", ц: "k", ч: "c", ш: "h", щ: "h",
  ъ: "", ь: "", ю: "u", я: "a", z: "s", c: "k", q: "k", w: "v", y: "i", x: "ks" };
function foldText(s) {                                    // нижний регистр, одна «азбука», слова через пробел
  return String(s || "").toLowerCase().replace(/[^a-zа-яё0-9]+/g, " ").replace(/[а-яё]|[zcqwyx]/g, (c) => FOLD_MAP[c] ?? c).replace(/\s+/g, " ").trim();
}
function finderScore(query, fields) {                 // 0 — лучше всего; Infinity — не подходит. Все слова запроса — в одном поле
  const qs = foldText(query).split(" ").filter(Boolean);
  if (!qs.length) return 0;
  let best = Infinity;
  for (const raw of fields) {
    const text = foldText(raw), words = text.split(" ").filter(Boolean);
    if (!words.length) continue;
    const initials = words.filter((w) => /^[a-z]/.test(w)).map((w) => w[0]).join("");
    let sum = 0;
    for (const q of qs) {
      const s = words.includes(q) ? 0 : words.some((w) => w.startsWith(q)) ? 1 : /^[a-z]{2,}$/.test(q) && initials.startsWith(q) ? 1 : text.includes(q) ? 2 : Infinity;
      sum += s;
      if (s === Infinity) break;
    }
    best = Math.min(best, sum - (sum < Infinity && text === qs.join(" ") ? 0.5 : 0));        // имя целиком совпало — выше всех
  }
  return best;
}
const sessionFields = (x) => [x.name, x.wname, x.title, x.path ? String(x.path).split("/").pop() : "", [x.name, x.wname, x.title].filter(Boolean).join(" ")];
// FINDER:end
function renderNav() {
  if (NAV.drag) return;                               // тянут строку — список не трогаем (js/order.js)
  const on = navOn();
  document.body.classList.toggle("has-nav", on);
  const two = split();
  setHidden($("navBtn"), !on || two || (view !== "home" && view !== "session"));          // на ПК — ⇥ и ✎ в полосе
  setHidden($("composeBtn"), !on || meta?.role === "viewer" || two || view !== "home");
  setHidden($("navCloseBtn"), two); syncBack(); $("nav").inert = !on || (!two && !NAV.open) || (two && sideMini);
  if (!on) { if (NAV.open) navOpen(false); return; }
  const q = NAV.q.trim().toLowerCase(), hit = (t) => !q || finderScore(q, [t]) < Infinity;
  const ss = sessions.filter((x) => !NAV.gone.has(x.id)), nm = (x) => x.name + " " + (x.wname || "");
  const sc = (x) => (q ? finderScore(q, sessionFields(x)) : 0), shit = (x) => sc(x) < Infinity;      // чат найден по имени, окну, названию
  const byFound = (a, b) => sc(a) - sc(b) || lastMsg(b) - lastMsg(a);
  const projs = projOn() ? projData?.projects || [] : [];
  const ofProj = (p) => ss.filter((x) => x.project === p.id).sort((a, b) => lastMsg(b) - lastMsg(a));
  const pv = (p, grp) => { const l = ofProj(p).filter((x) => !q || shit(x) || hit(p.name)); return (hit(p.name) || l.length) ? navProj(p, l, !!q || NAV.exp.has(p.id), grp) : ""; };
  const sec = (t) => `<div class="nav-sec" role="presentation">${t}</div>`;
  const shut = (k) => !q && NAV.shut.has(k);
  const fold = (k, t) => `<button type="button" class="nav-sec fold" data-nsec="${k}" aria-expanded="${!shut(k)}">${ic("chevron", "nchev")}<span>${t}</span></button>`;
  const pins = ordBy("pins", [...projs.filter((p) => p.pinned).map((p) => ({ k: "P" + p.id, h: () => pv(p, "pins") })),
    ...ss.filter((x) => x.pinned && shit(x)).sort(byFound).map((x) => ({ k: skey(x), h: () => navRow(x, false, "pins") }))], (x) => x.k).map((x) => x.h()).join("");
  const groups = ordBy("proj", projs.filter((p) => !p.pinned), (p) => "P" + p.id).map((p) => pv(p)).join("");
  const recent = ordBy("chats", ss.filter((x) => !x.pinned && shit(x)).sort(byFound), skey);
  const cmds = q ? palCmds().filter((c) => hit(c.label + " " + (c.kw || ""))) : [];   // палитра: при поиске — и команды
  const orphN = (projData?.orphans || []).reduce((n, x) => n + (x.chats || 0), 0);
  const orph = orphN && !q ? `<div class="nrow" role="listitem" tabindex="0" data-norph>${ic("chat", "ncmd")}<span class="nm">Чаты без проекта</span><span class="tm">${orphN}</span></div>` : "";
  const canNewP = projOn() && meta?.role !== "viewer" && !q;           // «+» — «Новый проект» (и когда проектов ещё нет)
  const secP = `<div class="nav-sec has-add" role="presentation">${fold("proj", "Проекты")}<button type="button" class="nav-add" data-nnewp aria-label="Новый проект" title="Новый проект">${ic("plus")}</button></div>`;
  const h = (pins ? fold("pins", "Закреплённые") + (shut("pins") ? "" : pins) : "")
    + (groups ? (canNewP ? secP : fold("proj", "Проекты")) + (shut("proj") ? "" : groups) : canNewP ? secP : "")
    + (recent.length || !cmds.length || orph ? fold("chats", "Чаты") : "")
    + (shut("chats") ? ""
    : orph + (recent.length ? recent.map((x) => navRow(x, false, "chats")).join("") : cmds.length || orph ? "" : `<p class="nav-empty">${q ? "Ничего не нашлось" : "Чатов пока нет — «Новый чат» вверху"}</p>`))
    + (cmds.length ? sec("Команды") + cmds.map((c) => `<div class="nrow cmd" data-ncmd="${c.id}" role="listitem" tabindex="0">${ic(c.icon, "ncmd")}<span class="nm">${esc(c.label)}</span></div>`).join("") : "");
  if (NAV.html !== h) { NAV.html = h; $("navList").innerHTML = h; }   // опрос раз в 3–10 с — DOM только при изменении
  const allShut = !NAV.exp.size && [...$("navList").querySelectorAll("[data-nsec]")].every((b) => NAV.shut.has(b.dataset.nsec));
  $("navFoldBtn").setAttribute("aria-label", allShut ? "Развернуть всё" : "Свернуть всё"); $("navFoldBtn").title = allShut ? "Развернуть всё" : "Свернуть всё";
  $("navFoldBtn").classList.toggle("shut", allShut); $("navSet").hidden = $("settingsBtn").hidden;
  $("navSpend").hidden = $("settingsBtn").hidden || !spendOn(); if (!$("navSpend").hidden) spendLabel();
  renderRail();
}
// Палитра команд (план UX, пункт 5): Ctrl+K / ⌘K — тот же поиск панели чатов (#149), только в выдаче, кроме чатов и
// проектов, — действия. Переходы — через HELP_GO (те же, что у «Перейти» в справке), без отдельного окна.
function palCmds() {
  const rw = meta?.role !== "viewer", own = meta?.role === "owner";
  return [                                             // over: 1 — окно поверх того, где человек сейчас; остальное — переход
    rw && { id: "new", label: "Начать новый чат", icon: "compose", kw: "сессия создать", run: () => newChat() },
    { id: "feedback", label: "Отзыв", icon: "chat", kw: "ошибка жалоба идея улучшить", over: 1, run: () => part("feedback").then((m) => m.open()) },
    rw && { id: "folder", label: "Создать папку", icon: "plus", kw: "проект новая", run: () => go("go:new-folder") },
    rw && !meta?.space && { id: "modules", label: "Создать из модуля", icon: "puzzle", kw: "агент модули", run: () => go("go:modules") },
    { id: "home", label: "Открыть главную: сессии", icon: "chat", kw: "список", run: () => go("go:sessions") },
    { id: "commands", label: "Открыть команды из ответов", icon: "term", kw: "код блоки", run: () => go("go:commands") },
    rw && { id: "integrations", label: "Открыть подключения", icon: "puzzle", kw: "модели голос подключения mcp", run: () => go("go:integrations") },
    view === "session" && current && { id: "screen", label: "Показать экран терминала", icon: "monitor", kw: "tmux", run: () => go("go:session.screen") },
    view === "session" && current && { id: "chat", label: "Показать переписку", icon: "chat", run: () => go("go:session.chat") },
    { id: "settings", label: "Открыть настройки", icon: "settings", kw: "тема шрифт язык", run: () => go("go:settings") },
    own && { id: "cost", label: "Показать расход", icon: "coin", kw: "деньги бюджет лимит", run: () => go("go:settings.cost") },
    (own || rw && !FOCUS) && { id: "trash", label: "Корзина чатов", icon: "trash", kw: "корзина удалённые удалённый вернуть восстановить", over: 1, run: () => chatTrash() },
    { id: "legend", label: "Показать обозначения", icon: "eye", kw: "значки цвета", run: () => go("go:settings.legend") },
    { id: "help", label: "Открыть подсказки", icon: "help", kw: "справка помощь", over: 1, run: () => $("helpBtn").click() },
  ].filter(Boolean);
}
function navOpen(on) {
  if (split() || !document.body.classList.contains("has-nav")) on = false;
  if (NAV.open === on && document.body.classList.contains("nav-open") === on) return;
  NAV.open = on; document.body.classList.toggle("nav-open", on);
  $("nav").inert = !on && !split();
  if (on) { renderNav(); haptic("impactOccurred", "light"); } else closePop();
}
function navSearch(on = true) {
  if (split() && sideMini) setMini(false);
  if (!split()) navOpen(true);
  $("navQBox").hidden = !on; $("navSearchBtn").setAttribute("aria-expanded", String(on));
  if (on) setTimeout(() => $("navQ").focus(), split() ? 0 : 220);
  else if (NAV.q) { NAV.q = ""; $("navQ").value = ""; renderNav(); }
}
$("navQ").oninput = (e) => { NAV.q = e.target.value; renderNav(); };
$("navQ").onkeydown = (e) => {
  if (e.key === "Escape") { e.preventDefault(); navSearch(false); }
  if (e.key === "Enter") { e.preventDefault(); ($("navList").querySelector("[data-nw]") || $("navList").querySelector("[data-ncmd]"))?.click(); }
  if (e.key === "ArrowDown") { e.preventDefault(); $("navList").querySelector(".nrow")?.focus(); }
};
// ПК — палитра ⌘K по центру (js/palette.js, Gemini №15); телефон — поиск в панели, как было
const palOpen = () => split() ? part("palette").then((m) => m.open()) : navSearch(true);
$("navSearchBtn").onclick = () => split() ? palOpen() : navSearch($("navQBox").hidden);
$("navBtn").onclick = () => (split() ? setMini(false) : navOpen(true));
$("navCloseBtn").onclick = () => navOpen(false);
$("navBg").onclick = () => navOpen(false);
$("navNew").onclick = () => newChat();
$("navToday").onclick = () => { navOpen(false); briefGo(); };              // «Сегодня» — брифинг (Gemini №8)
$("navTasks").onclick = () => { navOpen(false); part("tasks").then(() => tasksOpen()); };
// «Разделы» (Сегодня, Задачи, Штаб…) сворачиваются одной группой со стрелкой; выбор помнится на этом устройстве
const navRowsFold = (off) => { document.body.classList.toggle("nav-rows-off", off); $("navGrp").setAttribute("aria-expanded", String(!off)); };
navRowsFold(store("navRowsOff") === "1");
$("navGrp").onclick = () => { const off = !document.body.classList.contains("nav-rows-off"); store("navRowsOff", off ? "1" : "0"); navRowsFold(off); };
$("navBoard").onclick = () => { navOpen(false); part("board").then((m) => m.open(), (e) => toast(e.message)); };   // «Штаб» (29.11)
$("navMeet").onclick = () => { navOpen(false); part("meeting").then((m) => m.open()); };   // протоколы встреч (22.11)
$("navSys").onclick = () => { navOpen(false); part("system").then((m) => m.open(), (e) => toast(e.message)); };   // «Система» (0012, п. 5.4)
function navSave() { store("navShut", JSON.stringify([...NAV.shut])); store("navExp", JSON.stringify([...NAV.exp])); renderNav(); }
$("navFoldBtn").onclick = () => {                     // «Свернуть всё / Развернуть всё»: секции и раскрытые проекты
  const k = ["pins", "proj", "chats"];
  if ($("navFoldBtn").classList.contains("shut")) NAV.shut.clear(); else { k.forEach((x) => NAV.shut.add(x)); NAV.exp.clear(); }
  navSave();
};
$("navSet").onclick = () => { navOpen(false); $("settingsBtn").click(); };
$("navSpend").onclick = spendOpen;
$("navHome").onclick = () => { navOpen(false); current = null; show("home"); setHome("sessions"); };
$("subtitle")?.addEventListener("click", (e) => { const b = e.target.closest("[data-open-proj]"); if (b) navProject(b.dataset.openProj); });
$("composeBtn").onclick = () => newChat();
// Проект: название и архив (GAS-24) — только projects.json; удаление папки отсюда не делаем (необратимо).
async function projUpdate(id, body, done) {
  try { await api("/api/project/update", { id, ...body }); toast(done, 3000); projData = null; await refresh(); }
  catch (e) { toast("Не вышло: " + e.message, 4500); }
}
function projRename(p) {
  const bg = sSheet(hv("sheet.project-rename"), "Переименовать проект", `<div class="field"><input id="prName" maxlength="60" autocomplete="off" value="${esc(p.name)}"></div>
    <p class="note">До 60 знаков. Папка на диске не меняется.</p><button class="btn" type="button" data-prok="1">Сохранить</button>`, (b) => {
    const name = $("prName").value.trim().replace(/\s+/g, " ");
    if (b.dataset.prok && name) { bg.remove(); projUpdate(p.id, { name }, "Теперь: " + name); }
  });
  $("prName").onkeydown = (e) => { if (e.key === "Enter") bg.querySelector("[data-prok]").click(); };
  setTimeout(() => $("prName").select(), 60);
}
async function projArchive() {                       // «⋯» → «Архив и корзина проектов»: вернуть в список
  let d; try { d = await api("/api/projects?archived=1"); } catch (e) { return toast(e.message, 4000); }
  const ps = (d.projects || []).filter((p) => p.archived || p.deleted);
  helpSheet("sheet.project-archive");
  sheet("Архив и корзина проектов", ps.length ? ps.map((p) => ({
    label: p.name,
    icon: p.deleted ? "trash" : "folder",
    sub: p.deleted ? "в корзине — вернуть в список (папка на диске цела)" : "в архиве — вернуть в список",
    run: () => projUpdate(p.id, { archived: false, deleted: false }, "«" + p.name + "» — снова в списке (чаты из корзины вернулись)"),
  })).flatMap((x, i) => ps[i].deleted ? [x, { label: "Стереть переписку «" + ps[i].name + "» навсегда", icon: "trash", danger: true, sub: "только чаты из корзины; папка цела", run: () => part("projdelete").then((m) => m.purge(ps[i])) }] : [x])
    : [{ info: true, icon: "archive", label: "Архив и корзина пусты", sub: "убрать проект — «⋯» у проекта в панели чатов" }]);
}
const projDelete = (p) => String(p.id).startsWith("s:") ? part("spacedel").then((m) => m.project(p)) : part("projdelete").then((m) => m.del(p));   // js/spacedel.js, js/projdelete.js
const orphanChats = () => part("projdelete").then((m) => m.orphans());       // «Чаты без проекта» (после «чаты оставить»)
$("navMoreBtn").onclick = (e) => popMenu(e.currentTarget, [
  ...(meta?.role !== "viewer" ? [{ label: "Создать проект", icon: "plus", run: () => newProject() }] : []),
  ...(meta?.role !== "viewer" && !meta?.space ? [{ label: "Создать из модуля", icon: "puzzle", run: () => modulesView() }] : []),
  ...(meta?.role === "owner" ? [{ label: "Начать сессию в фокусе", icon: "qr", run: () => { focusNext = true; newSession(); } }] : []),
  ...(isBoss() ? [{ label: "Пригласить человека", icon: "mail", run: spaceInvite }] : []),
  ...(meta?.role === "owner" && projOn() ? [{ label: "Открыть архив и корзину проектов", icon: "archive", run: projArchive }] : []),
  ...(!document.body.classList.contains("nocap-dev_terminal") && meta?.role !== "viewer" ? [{ label: "Показать команды из ответов", icon: "bolt", run: () => go("go:commands") }] : []),
], { key: "nav.more", title: "Меню «Ещё»" });
addEventListener("pointerdown", (e) => { if (!e.target.closest(".pop, [data-nmore], [data-rp], #navMoreBtn, [data-dfold], [data-dmodel], [data-dmcp], [data-dmode]")) closePop(); }, true);
$("navList").addEventListener("scroll", closePop, { passive: true });
const ogRows = (grp) => [...$("navList").querySelectorAll(".nrow[data-og]")].filter((r) => r.dataset.og.split("|")[0] === grp);
function saveOrder(grp, keys) {  // свой порядок группы: сразу на экране, потом на сервер
  if (projData) projData.order = { ...(projData.order || {}), [grp]: keys };
  NAV.html = ""; renderNav();
  api("/api/order", { grp, ids: keys }).catch((e) => toast("Порядок не сохранился: " + e.message, 4000));
}
function orderMove(row, d) {
  const [grp] = row.dataset.og.split("|"), keys = ogRows(grp).map((r) => r.dataset.og.slice(grp.length + 1)), i = keys.indexOf(row.dataset.og.slice(grp.length + 1));
  if (i < 0 || i + d < 0 || i + d >= keys.length) return;
  [keys[i], keys[i + d]] = [keys[i + d], keys[i]]; saveOrder(grp, keys);
}
const moveItems = (row) => { if (!row.dataset.og || meta?.role === "viewer" || FOCUS) return []; const rs = ogRows(row.dataset.og.split("|")[0]), i = rs.indexOf(row);
  return [...(i > 0 ? [{ label: "Поднять выше", icon: "up", run: () => orderMove(row, -1) }] : []), ...(i >= 0 && i < rs.length - 1 ? [{ label: "Опустить ниже", icon: "down", run: () => orderMove(row, 1) }] : [])]; };
// красные пункты — строго в конце меню, после разделителя (Apple HIG; UX-обзор T321)
const dangerLast = (xs) => { const d = xs.filter((x) => x.danger); return d.length ? [...xs.filter((x) => !x.danger), { sep: true }, ...d] : xs; };
const navItems = (row) => { const a = dangerLast(navItems0(row)), m = moveItems(row); if (!m.length) return a; const k = a.findIndex((x) => x.sep); return k < 0 ? [...a, ...m] : [...a.slice(0, k), ...m, ...a.slice(k)]; };
function navItems0(row) {
  if (row.dataset.np) {
    const p = projOf(row.dataset.np); if (!p) return [];
    return [...(canPin() ? [{ label: p.pinned ? "Открепить" : "Закрепить", icon: "pin", on: !!p.pinned, run: () => pinSet({ project: p.id }, !p.pinned, p.name) }] : []),
      ...(meta?.role !== "viewer" ? [{ label: "Создать чат в проекте", icon: "compose", run: () => newChat(p.id) }] : []),
      { label: "Показать чаты проекта", icon: "folder", run: () => navProject(p.id) },
      ...(String(p.id).startsWith("s:") && meta?.role !== "owner" && meta?.role !== "viewer" && !FOCUS ? [{ label: "Удалить проект…", icon: "trash", danger: true, sub: "со всеми чатами; в корзину на 30 дней", run: () => projDelete(p) }] : []),
      ...(projMine(p) ? [{ label: "Описание и инструкции проекта…", icon: "edit", run: () => part("projabout").then((m) => m.open(p)) }] : []),
      ...(String(p.id).startsWith("s:") && meta?.role !== "viewer" && !FOCUS ? [{ label: "Инструкции проекта…", icon: "edit", sub: "описание и файлы для агента", run: () => part("instr").then((m) => m.open({ level: "project", id: p.id, title: p.name })) }] : []),
      ...(meta?.role === "owner" && !FOCUS ? [
        { label: p.no_folder ? "Привязать к папке…" : "Изменить папку проекта…", icon: "folder", sub: p.no_folder ? "у проекта пока нет папки" : "сменить или отвязать; чаты и id остаются", run: () => part("projbind").then((m) => m.open(p)) }] : []),
      ...(projMine(p) ? [{ label: "Переименовать", icon: "edit", sub: "название в списке; папка на диске не меняется", run: () => projRename(p) }] : []),
      ...(meta?.role === "owner" && !FOCUS ? [
        { label: "Убрать в архив", icon: "archive", sub: "скрыть из списка; папка и чаты не меняются", run: () => projUpdate(p.id, { archived: true }, "«" + p.name + "» — в архиве") },
        { label: "Удалить проект…", icon: "trash", danger: true, sub: "в корзину; папка на диске цела", run: () => projDelete(p) }] : []),
      ...(projMine(p) ? [{ label: "Создать фокус-ссылку на проект", icon: "qr", run: () => focusLink(null, p.id) },
        { label: "Создать демо-ссылку", icon: "eye", sub: "несколько устройств, только просмотр и выбор вариантов", run: () => focusLink(null, p.id, "demo") }] : [])];
  }
  const s = sessions.find((x) => x.id === row.dataset.nw); if (!s) return [];
  if (FOCUS) return [{ label: "Переименовать", icon: "edit", run: () => renameSession(s) }, ...(s.title_own ? [{ label: "Сбросить название", icon: "refresh", run: () => api("/api/title", { w: s.id, title: "" }).then(refresh) }] : []),
    { label: "Тема, размер текста…", icon: "settings", run: () => ACTIONS.ease() }];   // фокус: своё (владелец 19.11)
  const name = s.title || s.name;
  return [...(canPin(s) ? [{ label: s.pinned ? "Открепить" : "Закрепить", icon: "pin", on: !!s.pinned, run: () => pinSet({ w: s.id }, !s.pinned, name) }] : []),
    ...(meta?.role !== "viewer" && !FOCUS ? [{ label: "Переименовать", icon: "edit", run: () => renameSession(s) }] : []),
    ...((meta?.role === "owner" || (meta?.role !== "viewer" && (s.own || s.space))) && !FOCUS && (s.harness || "claude") === "claude" && projOn() ? [{ label: "Перенести в проект…", icon: "folder", sub: "переписка та же — чат продолжится в папке другого проекта", run: () => part("chatmove").then((m) => m.open(s)) }] : []),
    ...((meta?.role === "owner" || (meta?.role !== "viewer" && s.own)) && !s.space && !s.schedule ? [{ label: "Удалить", icon: "trash", danger: true, run: () => navDelete(s) }] : []),
    ...(meta?.role === "owner" && s.schedule && !s.space ? [{ label: "Удалить", icon: "trash", danger: true, sub: "расписание выключится, папка — в корзину", run: () => moduleDelete(s) }] : []),
    ...(s.space && meta?.role !== "viewer" ? [{ label: T("ss.del.item"), icon: "trash", danger: true, run: () => part("spacedel").then((m) => m.chat(s)) }] : []),
    ...(meta?.role === "owner" && s.status === "stopped" ? [stoppedItem()] : []),
    ...(dev() ? [{ label: "Показать подробности", icon: "eye", run: () => chatDetails(s.id) }] : []),   // телеметрия [У] (Gemini №1)
    { sep: true }, { label: "Показать все действия…", icon: "more", run: () => sessionSheet(s.id) }];
}
function navProject(id) {  // «Все чаты проекта» — страница проекта на главной
  navOpen(false); current = null; show("home"); setMode("projects"); setHome("sessions"); openProject(id);
}
// «Удалить» в меню строки — та же плашка «Отменить» (chatDelete).
function navDelete(s) { chatDelete({ w: s.id }, s.title || s.name); }
// «Убрать все остановленные»: окна, где Claude уже вышел, закрываются; переписка остаётся в «Завершённых» проекта.
function stoppedItem() {
  const n = sessions.filter((x) => x.status === "stopped" && !x.space).length;
  return { label: `Убрать все спящие (${n})`, icon: "x", sub: "окна закроются, переписка останется в «Завершённых» проекта",
    run: () => api("/api/stopped/clear", {}).then((d) => { toast(`Убрано окон: ${d.closed}`); refresh(); }, (e) => toast("Не вышло: " + e.message, 4500)) };
}
$("navList").addEventListener("click", (e) => {
  if (NAV.held) { NAV.held = false; return; }          // долгое нажатие уже открыло меню
  if (e.target.closest("[data-nnewp]")) return newProject();
  if (e.target.closest("[data-norph]")) { navOpen(false); return orphanChats(); }
  const sb = e.target.closest("[data-nsec]");
  if (sb) { const k = sb.dataset.nsec; NAV.shut.has(k) ? NAV.shut.delete(k) : NAV.shut.add(k); navSave(); return $("navList").querySelector(`[data-nsec=${k}]`)?.focus(); }
  const row = e.target.closest(".nrow"); if (!row) return;
  if (e.target.closest("[data-nmore]")) return popMenu(e.target.closest("[data-nmore]"), navItems(row), { key: "nav.row", title: "Меню чата в списке" });
  if (e.target.closest("[data-nnew]")) { navOpen(false); return newChat(row.dataset.np); }   // «+» у проекта — новый чат в нём
  if (e.target.closest("[data-npin]")) {
    const p = row.dataset.np && projOf(row.dataset.np), s = sessions.find((x) => x.id === row.dataset.nw);
    return p ? pinSet({ project: p.id }, !p.pinned, p.name) : s && pinSet({ w: s.id }, !s.pinned, s.title || s.name);
  }
  if (row.dataset.ncmd) { const c = palCmds().find((x) => x.id === row.dataset.ncmd); navSearch(false); navOpen(false); return c?.run(); }
  if (row.dataset.nall) return navProject(row.dataset.nall);
  if (row.dataset.np) {
    const id = row.dataset.np; NAV.exp.has(id) ? NAV.exp.delete(id) : NAV.exp.add(id);
    store("navExp", JSON.stringify([...NAV.exp])); renderNav(); return;
  }
  if (row.dataset.nw) { navOpen(false); if (row.dataset.nw !== current || view !== "session") openSession(row.dataset.nw); }
});
$("navList").addEventListener("keydown", (e) => {
  const row = e.target.closest(".nrow"); if (!row || e.target !== row) return;
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); row.click(); }
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); const rs = [...$("navList").querySelectorAll(".nrow")], k = rs.indexOf(row);
    rs[k + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
  }
  if ((e.key === "F10" && e.shiftKey) || e.key === "ContextMenu") { e.preventDefault(); popMenu(row, navItems(row), { key: "nav.row", title: "Меню чата в списке" }); }
});
$("navList").addEventListener("contextmenu", (e) => {   // правая кнопка — то же меню
  const row = e.target.closest(".nrow[data-nw], .nrow[data-np]"); if (!row) return;
  e.preventDefault(); popMenu(row, navItems(row), { key: "nav.row", title: "Меню чата в списке" });
});
{ // долгое нажатие (телефон) — меню у строки; повели пальцем после него — перетаскивание (js/order.js)
  let lp = null, held = null;
  $("navList").addEventListener("pointerdown", (e) => {
    const row = e.target.closest(".nrow[data-nw], .nrow[data-np]");
    if (row?.dataset.og && e.pointerType === "mouse" && e.button === 0 && !e.target.closest(".nb") && meta?.role !== "viewer") part("order").then((m) => m.arm(e, row));
    if (!row || e.pointerType === "mouse" || e.target.closest(".nb")) return;
    const key = row.dataset.nw ? `[data-nw="${CSS.escape(row.dataset.nw)}"]` : `[data-np="${CSS.escape(row.dataset.np)}"]`;
    lp = { x: e.clientX, y: e.clientY, t: setTimeout(() => {                 // строку могли перерисовать — берём живую
      lp = null; const r = row.isConnected ? row : $("navList").querySelector(".nrow" + key); if (!r) return;
      NAV.held = true; haptic("impactOccurred", "medium"); popMenu(r, navItems(r), { key: "nav.row", title: "Меню чата в списке" }); held = r.dataset.og && meta?.role !== "viewer" ? { r, y: e.clientY } : null;
    }, 480) };
  });
  const stop = () => { if (lp) clearTimeout(lp.t); lp = null; };
  $("navList").addEventListener("pointermove", (e) => {
    if (lp && Math.hypot(e.clientX - lp.x, e.clientY - lp.y) > 10) stop();
    if (held && !NAV.drag && Math.abs(e.clientY - held.y) > 10) { const r = held.r; held = null; closePop(); part("order").then((m) => m.drag(e, r)); }
  });
  $("navList").addEventListener("pointerup", () => { stop(); held = null; }); $("navList").addEventListener("pointercancel", () => { stop(); held = null; });
  $("navList").addEventListener("touchmove", (e) => { if (NAV.drag || held) e.preventDefault(); }, { passive: false });   // не прокручивать, пока тянем
}
function navMove(e) {
  const d = navDrag; if (!d) return;
  const t = e.touches[0], dx = t.clientX - d.x, dy = t.clientY - d.y;
  if (!d.live) {
    if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
    if (Math.abs(dy) > Math.abs(dx) || (d.open ? dx > 0 : dx < 0)) return navEnd();
    d.live = true; document.body.classList.add("nav-drag"); swipe = null; $("nav").inert = false;
  }
  e.preventDefault(); d.dx = dx; d.v = (dx - d.px) / Math.max(1, e.timeStamp - d.pt); d.px = dx; d.pt = e.timeStamp;
  if (!d.raf) d.raf = requestAnimationFrame(() => {
    d.raf = 0; const x = Math.max(-d.w, Math.min(0, (d.open ? 0 : -d.w) + d.dx));
    $("nav").style.transform = `translateX(${x}px)`; $("navBg").style.opacity = String(1 + x / d.w);
  });
}
function navEnd() {
  const d = navDrag; navDrag = null;
  removeEventListener("touchmove", navMove); removeEventListener("touchend", navEnd); removeEventListener("touchcancel", navEnd);
  if (!d?.live) return;
  cancelAnimationFrame(d.raf); document.body.classList.remove("nav-drag");
  $("nav").style.transform = ""; $("navBg").style.opacity = "";
  const open = d.open ? !(d.dx < -d.w / 3 || d.v < -0.4) : d.dx > d.w / 3 || d.v > 0.4;
  NAV.open = !open; navOpen(open);
}
addEventListener("touchstart", (e) => {
  if (navDrag || !document.body.classList.contains("has-nav") || split() || e.touches.length !== 1 || overTop() || document.querySelector(".pop")) return;
  const t = e.touches[0];
  // в сессии край экрана — «назад» (backDrag); панель там — по ☰
  if (NAV.open ? !e.target.closest?.("#nav, #navBg") : t.clientX > 24 || view === "session") return;
  navDrag = { x: t.clientX, y: t.clientY, w: $("nav").offsetWidth || 300, live: false, open: NAV.open, dx: 0, px: 0, pt: e.timeStamp, v: 0, raf: 0 };
  addEventListener("touchmove", navMove, { passive: false }); addEventListener("touchend", navEnd); addEventListener("touchcancel", navEnd);
}, { passive: true });
// Ctrl+K / ⌘K — палитра: поиск по чатам, проектам и командам (palCmds); Esc — закрыть меню и панель
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.code === "KeyK" || e.key.toLowerCase() === "k") && document.body.classList.contains("has-nav")) { e.preventDefault(); if (!document.querySelector("body > .ask-bg")) palOpen(); }
  else if (e.key === "Escape" && document.querySelector(".pop")) closePop();
  else if (e.key === "Escape" && NAV.open && !escTop) navOpen(false);
});

Object.assign(window, { FOLD_MAP, dangerLast, finderScore, foldText, moveItems, navBtns, navDelete, navEnd, navItems, navItems0, navMeta, navMove, navOpen, navProj, navProject, navRow, navRowsFold, navSave, navSearch, navTime, og, ogRows, ordBy, orderMove, orphanChats, palCmds, palOpen, projArchive, projDelete, projRename, projUpdate, renderNav, saveOrder, sessionFields, stoppedItem });
