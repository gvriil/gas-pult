// Новый чат (владелец 19.11: «новая сессия по сути — это новый чат… вместо „новой сессии“ должно быть просто поле для
// ввода текста и выбора каких-то настроек; мне очень нравится, как у Claude это сделано»). Одно поле, под ним —
// бейджики-сценарии; в поле — строка настроек: папка (проект), модель или другой агент, усилие, интеграции. Значения
// по умолчанию — последние использованные; обязательного нет. Первая отправка создаёт чат и отправляет сообщение —
// без отдельного шага «создать сессию». Название чат получит по смыслу (projects.title_of, js/nametip.js).

const EFFORT = [["", "Авто", "автоматически"], ["auto", "Авто", "Claude сам решает"], ["low", "Низкие", "быстро и дёшево"], ["medium", "Средние", "обычные задачи"],
  ["high", "Высокие", "сложные задачи"], ["xhigh", "Очень высокие", "архитектура, сложный разбор"], ["max", "Максимальные", "дольше и дороже всего"]];
let MCP = null, LG = null;                                // LG — логотипы сервисов (js/logos.js)                                         // подключённые интеграции — один раз за показ
const lastOff = () => { try { return JSON.parse(store("lastMcpOff") || "[]"); } catch (e) { return []; } };

const agents = () => meta?.agents || [];
const choices = () => readyProfiles().length + agents().length;
// В пространстве у человека нет ни своих поставщиков, ни агентов владельца (meta.agents и profiles пусты): выбор берётся из
// реестра «Чем работать» (js/executors.js, GET /api/executors → профили пространства), иначе paint() сбрасывал бы любой
// выбор в «по умолчанию» (Н2, 19.12: Antigravity не доходил до /api/new).
let EX = null;                                            // null — не грузили, false — грузится, иначе модуль executors.js
const spaceRows = () => { const r = EX ? EX.cached() : null; return r ? [...(r.providers || []), ...(r.executors || [])] : []; };
const profTitle = (id) => agents().find((a) => a.id === id)?.title || spaceRows().find((x) => x.id === id)?.title || profileOf(id || "claude")?.title || "Claude";
const okProfile = (id) => !id || agents().some((a) => a.id === id) || readyProfiles().some((p) => p.id === id)
  || (!!meta?.space && spaceRows().some((x) => x.id === id && x.usable));
// По умолчанию в пространстве — первый разрешённый профиль из реестра, а не пустой (пустой — Claude, его запуск отклонит
// проверка платных моделей)
function spaceDefault() {
  if (!meta?.space || !DRAFT || DRAFT.profile) return;
  const r = EX ? EX.cached() : null; if (!r) return;
  const first = (r.providers || []).find((x) => x.usable) || (r.executors || []).find((x) => x.usable && x.id !== "claude");
  if (first) DRAFT.profile = first.id;
}
// три режима (Gemini №7; соответствие — MODES в js/picker.js; здесь — только подпись чипа)
const modeKey = (e) => (e === "low" ? "low" : /^(high|xhigh|max)$/.test(e || "") ? "high" : "medium");
const MODE_T = { low: "Быстро", medium: "Обычно", high: "Глубоко" }, MODE_IC = { low: "bolt", medium: "chat", high: "spark" };
const chip = (attr, icon, text, title, on) => `<button class="dchip${on ? " on" : ""}" type="button" ${attr} title="${esc(title)}">${ic(icon)}<span>${esc(text)}</span>${ic("chev", "s16")}</button>`;

export function paint() {
  if (!DRAFT) return;
  if (meta?.space && EX === null) {
    EX = false;
    part("executors").then((m) => m.load().then(() => { EX = m; spaceDefault(); paint(); })).catch(() => { EX = 0; });
  }
  spaceDefault();
  DRAFT.mcpOff ??= lastOff();                          // интеграции, выключенные для нового чата (по умолчанию — как в прошлый раз)
  if (!okProfile(DRAFT.profile)) DRAFT.profile = "";    // прежний выбор больше недоступен — по умолчанию проекта
  const p = projOf(DRAFT.proj), prof = DRAFT.profile || (!DRAFT.place && p?.profile) || "claude", claude = !agents().some((a) => a.id === prof) && prof === "claude";
  $("title").textContent = "Новый чат"; $("title").classList.remove("sw");
  setSub(`<span>${esc([!DRAFT.place && p?.name, profTitle(prof)].filter(Boolean).join(" · "))}</span>`);
  if ($("draftNote")) $("draftNote").textContent = "Напишите, что нужно, — чат начнётся с первого сообщения. Настройки — в поле ввода, их можно не трогать.";
  const eff = EFFORT.find(([v]) => v === (DRAFT.effort || "")) || EFFORT[0];
  const autoEff = !DRAFT.effort || DRAFT.effort === "auto";
  const mIcon = DRAFT.auto || (claude && autoEff) ? "spark" : claude && !dev() ? MODE_IC[modeKey(DRAFT.effort)] : "chip";
  const mText = claude && !dev() && !DRAFT.auto && !DRAFT.model          // выбрана модель — её и показываем, а не слово «Обычно» (T370)
    ? (autoEff ? "Авто" : MODE_T[modeKey(DRAFT.effort)])
    : (DRAFT.auto ? T("ex.auto.short") + " · " : "") + (claude ? (DRAFT.model || profTitle(prof))
      : [profTitle(prof), DRAFT.mname || DRAFT.model].filter(Boolean).join(" · "))
      + (claude ? " · усилия: " + eff[1].toLowerCase() : "");
  // чип папки — всегда, даже без проектов: в его меню есть «Без проекта» (T370)
  $("draftBar").innerHTML = chip("data-dfold", "folder", DRAFT.place ? "Проект: подберу" : p ? "Проект: " + p.name + (DRAFT.projAuto && DRAFT.projAuto === p.id ? " (по умолчанию)" : "") + " · сменить" : "Без проекта · выбрать", DRAFT.place ? "Проект и чат предложу по тексту — отправите вы" : "Проект: куда положить чат")
    + (DRAFT.route ? `<button class="dchip${DRAFT.model ? " on" : ""}" type="button" data-droute aria-pressed="${!!DRAFT.model}" title="${esc("Почему: " + DRAFT.route.why)}">${ic(DRAFT.model ? "check" : "spark")}<span>${esc((DRAFT.model ? "" : "Подходит: ") + DRAFT.route.label)}</span></button>` : "")
    + chip("data-dmodel", mIcon, mText, claude && !dev() ? "Авто, быстро, обычно или глубоко; «Точнее…» — модель и усилие" : "Модель и усилие — один выбор", !!(DRAFT.model || DRAFT.effort || DRAFT.auto))
    + chip("data-dmode", MODE_ICON[DRAFT.mode || "normal"], "Режим: " + (MODES[DRAFT.mode || "normal"]?.label || "Обычный").toLowerCase(),
      "Память, инструкции и подключения этого чата", !!DRAFT.mode)
    + (MCP?.length ? chip("data-dmcp", "puzzle", "Подключения: " + onCount(DRAFT.mcpOff) + (DRAFT.mcpOff.length ? " из " + okCount() : ""),
      claude ? "Какие подключения доступны этому чату" : "У другого агента подключения — в его настройках", DRAFT.mcpOff.length > 0) : "");
  $("input").placeholder = "Напишите, что нужно…";
  if (MCP === null) { MCP = []; Promise.all([api("/api/mcp"), part("logos").catch(() => null)]).then(([d, l]) => { MCP = d.servers || []; LG = l; if (DRAFT) paint(); }).catch(() => {}); }
}

// Режимы чата (GAS-122): подписи — с сервера (chatmode.py); у агента без режимов — так и написано, не молча.
const MODE_ICON = { normal: "chat", temporary: "wait", project_only: "folder", isolated: "lock", text_only: "eye" };
let MODES = { normal: { label: "Обычный" } }, MODES_NOTE = "";
const loadModes = (profile) => api("/api/chat/modes?profile=" + encodeURIComponent(profile || "claude")).then((d) => {
  MODES = Object.fromEntries((d.modes || []).map((m) => [m.id, m])); MODES_NOTE = d.supported ? "" : d.note || "этот агент не поддерживает режим чата — выберите Claude"; return d;
});
const draftProfile = () => DRAFT?.profile || projOf(DRAFT?.proj)?.profile || "claude";
function modeMenu(anchor) {
  loadModes(draftProfile()).then(() => {
    const off = !!MODES_NOTE;
    popMenu(anchor, [...Object.values(MODES).map((m) => ({ icon: MODE_ICON[m.id] || "chat", label: m.label, on: (DRAFT.mode || "normal") === m.id,
      sub: off && m.id !== "normal" ? MODES_NOTE : m.about,
      run: () => { if (off && m.id !== "normal") return toast(MODES_NOTE, 4500); DRAFT.mode = m.id === "normal" ? "" : m.id; paint(); } }))]);
  }).catch((e) => toast("Режимы: " + e.message, 4000));
}

const okCount = () => (MCP || []).filter((x) => x.ok).length;
const onCount = (off) => (MCP || []).filter((x) => x.ok && !off.includes(x.name)).length;
const isClaude = () => { const prof = DRAFT?.profile || projOf(DRAFT?.proj)?.profile || "claude"; return prof === "claude" || !agents().some((a) => a.id === prof); };
// Переключатели: нажатие — включить или выключить для этого чата, меню остаётся открытым (после действия — на месте)
function mcpMenu(anchor) {
  const claude = isClaude();
  popMenu(anchor, [...MCP.map((x) => {
    const on = x.ok && !DRAFT.mcpOff.includes(x.name);
    return { icon: !x.ok ? "warn" : on ? "check" : "x", vis: LG?.byName(x.name), on, label: x.name,
      sub: !x.ok ? "не отвечает" : !claude ? "у другого агента — в его настройках" : on ? "включена — нажмите, чтобы выключить в этом чате" : "выключена в этом чате — нажмите, чтобы включить",
      run: () => { if (x.ok && claude) { DRAFT.mcpOff = on ? [...DRAFT.mcpOff, x.name] : DRAFT.mcpOff.filter((n) => n !== x.name); paint(); } mcpMenu($("draftBar").querySelector("[data-dmcp]") || anchor); } };
  }), { sep: true }, { label: "Подключить новую или настроить…", icon: "puzzle", run: () => setHome("integrations") }]);
}

$("draftBar").onclick = (e) => {
  if (!DRAFT) return;
  const f = e.target.closest("[data-dfold]"), m = e.target.closest("[data-dmodel]"), r = e.target.closest("[data-droute]");
  const mc = e.target.closest("[data-dmcp]"), md = e.target.closest("[data-dmode]");
  if (md) return modeMenu(md);
  const back = () => { paint(); $("input").focus(); };
  if (r && DRAFT.route) {                              // роутер (router.py): подсказка — нажал, чат запустится с этой моделью
    const on = !DRAFT.model; Object.assign(DRAFT, on ? { profile: DRAFT.route.profile, model: DRAFT.route.model } : { profile: "", model: "" });
    return back();
  }
  if (f) return popMenu(f, [...(meta?.role === "owner" ? [{ label: "Подобрать по смыслу", icon: "spark", on: !!DRAFT.place, run: () => { DRAFT.place = true; back(); } }, { sep: true }] : []), ...(projData?.projects || []).filter((p) => !p.archived).map((p) => ({ label: p.name, icon: "folder", on: !DRAFT.place && p.id === DRAFT.proj, run: () => { DRAFT.proj = p.id; DRAFT.place = false; back(); } })),
    { sep: true }, { label: "Без проекта", sub: "личное или разовое дело", icon: "chat", on: !DRAFT.place && !projOf(DRAFT.proj), run: () => { Object.assign(DRAFT, { proj: "", place: false }); back(); } },
    { label: "Новый проект…", sub: "название можно по-русски", icon: "plus", run: () => newProject() }]);
  if (m) return part("picker").then((x) => x.open());                 // модель и усилие — одно окно (js/picker.js)
  if (mc) return mcpMenu(mc);
};

let routeT = 0;                                         // подсказка модели по первому сообщению — после паузы в наборе
$("input").addEventListener("input", () => {
  if (!DRAFT) return;
  clearTimeout(routeT);
  routeT = setTimeout(async () => {
    const text = $("input").value.trim(); if (!DRAFT || text.length < 12) return;
    try { const r = (await api("/api/route", { text })).route; if (DRAFT && !DRAFT.model && r?.type !== DRAFT.route?.type) { DRAFT.route = r; paint(); } } catch (e) { /* без подсказки */ }
  }, 700);
});

// Keep the draft visible until the newly created agent is discoverable in the session list.
export async function waitForDraftWindow(id, stillEditing, refreshList, isListed, sleep) {
  for (const delay of [0, 250, 500, 1000, 1500, 2500, 3500]) {
    if (delay) await sleep(delay);
    if (!stillEditing()) return false;
    await refreshList();
    if (!stillEditing()) return false;
    if (isListed(id)) return true;
  }
  throw new Error("Чат создан, но окно ещё не готово. Нажмите «Отправить» ещё раз, чтобы продолжить в нём.");
}

// «Одно окно», шаг 1 (владелец 15.12): проект не выбран — пульт предлагает до трёх мест, отправляет человек.
// Закрыли карточку — текст остаётся в поле. Сбой подсказки — недавние проекты, поручение не теряется.
const whereOn = (dr, text) => !!dr && !!dr.place && !dr.opened && !!text && meta?.role === "owner";
const exeText = (r) => (r ? [profTitle(r.profile), r.name, r.effort && "усилия: " + (EFFORT.find(([v]) => v === r.effort)?.[1] || "").toLowerCase()].filter(Boolean).join(" · ") : "исполнитель и модель — по умолчанию проекта");
async function where(dr, text) {
  dr.opening = true; $("send").disabled = true; toast("Подбираю проект и чат…", 2500);
  let d;
  try { d = await api("/api/place", { text }); }
  catch (e) { d = { options: [], new: "", by: "recent", route: null }; }
  finally { dr.opening = false; $("send").disabled = false; }
  if (DRAFT !== dr || $("input").value.trim() !== text) return;      // ушли или дописали — не мешаем
  const fresh = (pid) => { Object.assign(dr, { proj: pid, place: false }, pid && d.route && !dr.model && !dr.profile ? { profile: d.route.profile, model: d.route.model, effort: dr.effort || d.route.effort } : {}); paint(); send(); };
  const live = async (w) => {
    const keep = files;
    await openSession(w);
    if (current !== w) return toast("Чат не открылся — текст остался в «Новом чате»", 5000);
    $("input").value = text; files = keep; renderFiles(); grow(); await sendText();
  };
  const items = [];
  for (const o of d.options) {
    if (o.w && sessions.some((s) => s.id === o.w)) items.push({ label: o.name + " → " + o.title, sub: "Продолжить этот чат", icon: "chat", run: () => live(o.w) });
    else items.push({ label: o.name + " → новый чат", sub: exeText(d.route), icon: "folder", run: () => fresh(o.project) });
  }
  const other = () => sheet("Выберите проект", (projData?.projects || []).filter((p) => !p.archived).map((p) => ({ label: p.name, icon: "folder", run: () => fresh(p.id) })));
  if (d.new) items.push({ label: "Создать проект «" + d.new + "»", sub: "Подходящего проекта нет", icon: "plus", run: async () => {
    try { const n = await api("/api/project/new", { name: d.new, folder: "", instructions: "", model: "" }); projData = await api("/api/projects").catch(() => projData); if (DRAFT === dr) fresh(n.id); }
    catch (e) { toast("Проект не создан: " + e.message, 5000); }                 // текст остался в поле
  } });
  items.push({ sep: true }, { label: "Другой проект…", icon: "folder", run: other }, { label: "Без проекта", sub: "Личное или разовое дело", icon: "chat", run: () => fresh("") });
  helpSheet("sheet.where");
  sheet(d.by === "model" ? "Куда отправить?" : "Куда отправить? Недавние проекты", items, "Отмена");
}

export async function send() {
  const text = $("input").value.trim();
  if (!text && !files.length) return toast("Напишите первое сообщение");
  if (DRAFT?.opening) return;
  clearSendError();
  if (whereOn(DRAFT, text)) return where(DRAFT, text);
  const dr = DRAFT;
  dr.opening = true;
  const p = projOf(dr.proj), keep = files;
  $("send").disabled = true;
  toast(p ? "Начинаю чат в «" + p.name + "»…" : "Начинаю чат…", 4000);
  try {
    if (keep.some((f) => !f.path)) {
      toast("Дождусь загрузки файла и начну чат", 2500);
      await Promise.all(keep.map((f) => f.done));
    }
    if (DRAFT !== dr) return;
    const off = isClaude() ? (dr.mcpOff || []) : [];
    const mode = dr.mode ? { mode: dr.mode } : {};     // режим — запросом; сервер откажет агенту без режимов, текст остаётся
    const d = dr.opened || (p
      ? await api("/api/project/session", { id: dr.proj, profile: dr.profile, model: dr.model || "", mcp_off: off, effort: dr.effort || "", ...mode })
      : await api("/api/new", { name: "", effort: dr.effort || "", ...mode, ...(meta?.space ? { profile: dr.profile || "", model: dr.model || "" }
        : { ...(dr.profile ? { profile: dr.profile } : {}), ...(dr.model ? { model: dr.model } : {}), ...(off.length ? { mcp_off: off } : {}) }) }));   // выбор с чипов доходит до сервера (T372)
    if (!d.id) throw new Error("Пульт не вернул идентификатор нового чата.");
    dr.opened = d;  // timeout from discovery must never create a second window
    if (!await waitForDraftWindow(d.id, () => DRAFT === dr, refresh,
      (id) => sessions.some((s) => s.id === id), (ms) => new Promise((resolve) => setTimeout(resolve, ms)))) return;
    if (p) store("lastProj", dr.proj);
    store("lastProfile", dr.model ? "" : dr.profile || ""); store("lastEffort", dr.effort || ""); store("lastMcpOff", JSON.stringify(off));
    await openSession(d.id);                          // черновик гаснет в show()
    if (current !== d.id) return;                     // T663: ушли в другое окно — черновик «new» не стираем
    if (typeof OB !== "undefined") OB?.forget("new"); // первое сообщение — уже у этого чата
    $("input").value = text; files = keep; renderFiles(); grow();
    await sendText();
  } catch (e) { sendError(e, send); }               // текст — в поле; строка ошибки у поля и «Повторить»
  finally { dr.opening = false; if (!DRAFT || DRAFT === dr) $("send").disabled = false; }
}

// Интеграции открытого чата (владелец и админ): выбор → плашка «Перезапущу чат с новыми подключениями» 5 с с
// «Отменить» → /api/chat/mcp (запомнить у разговора и перезапустить окно с --resume — переписка та же).
let chatMcpLoading = false;
export async function chatMcp(s) {
  if (chatMcpLoading) return;
  chatMcpLoading = true;
  sheet("Интеграции чата", [{ label: "Проверяю подключения…", icon: "refresh", info: true, run: () => {} }]);   // сразу виден отклик, не 8–10 с тишины
  const wait = [...document.querySelectorAll(".sheet-bg")].pop();
  let age = 0;
  try { [MCP, LG] = await Promise.all([api("/api/mcp").then((d) => { age = d.age || 0; return d.servers || []; }), part("logos").catch(() => null)]); }
  catch (e) { wait?.remove(); return toast("Подключения: " + e.message, 4000); }
  finally { chatMcpLoading = false; }
  wait?.remove();
  let off = [...(s.mcp_off || [])];
  const items = () => [...(age >= 60 ? [{ head: `Проверено ${Math.round(age / 60)} мин назад — обновляю…` }] : []), ...MCP.map((x) => {
    const on = x.ok && !off.includes(x.name);
    return { label: x.name, icon: !x.ok ? "warn" : on ? "check" : "x", vis: LG?.byName(x.name), on, sub: !x.ok ? "не отвечает" : on ? "включена" : "выключена в этом чате",
      run: () => { if (x.ok) off = on ? [...off, x.name] : off.filter((n) => n !== x.name); show(); } };
  }), { label: "Применить", icon: "refresh", sub: "чат перезапустится, переписка та же", run: apply }];
  let cur = null;
  const show = () => { cur?.remove(); helpSheet("sheet.chat-mcp"); sheet("Интеграции чата", items()); cur = [...document.querySelectorAll(".sheet-bg")].pop(); };
  const apply = () => {
    const same = JSON.stringify([...off].sort()) === JSON.stringify([...(s.mcp_off || [])].sort());
    if (same) return toast("Без изменений");
    let undone = false;
    const el = document.createElement("div"); el.className = "toast"; el.textContent = "Перезапущу чат с новыми подключениями через 5 с ";
    const b = document.createElement("button"); b.type = "button"; b.className = "toast-undo"; b.textContent = "Отменить";
    b.onclick = () => { undone = true; el.remove(); toast("Отменено"); }; el.append(b); notice(el);
    setTimeout(async () => {
      el.remove(); if (undone) return;
      try { const d = await api("/api/chat/mcp", { w: s.id, off }); toast("Чат перезапущен: " + (off.length ? "выключено " + off.length : "все подключения включены")); await refresh(); if (d.id) await openSession(d.id); OB?.take(d); }
      catch (e) { toast("Не вышло: " + e.message, 5000); }
    }, 5000);
  };
  show();
  if (age >= 30) {                         // список был прежний — один раз перечитываем и обновляем лист, если он ещё открыт
    api("/api/mcp?fresh=1").then((d) => { if (!cur?.isConnected) return; MCP = d.servers || []; age = 0; show(); }).catch(() => {});
  }
}


// Режим открытого чата: выбор → «Перезапущу чат» (память и подключения — при запуске; переписка та же, ничего не стирается).
export async function chatMode(s) {
  let d;
  try { d = await loadModes(s.harness || s.profile || "claude"); } catch (e) { return toast("Режимы: " + e.message, 4000); }
  const now = s.mode || "normal", off = !d.supported;
  sheet("Режим чата", [...(d.modes || []).map((m) => ({ label: m.label, icon: MODE_ICON[m.id] || "chat", on: now === m.id,
    sub: off && m.id !== "normal" ? d.note : m.about,
    run: async () => {
      if (off && m.id !== "normal") return toast(d.note, 4500);
      if (m.id === now) return toast("Без изменений");
      try { const r = await api("/api/chat/mode", { w: s.id, mode: m.id }); toast("Режим: " + m.label.toLowerCase() + " · чат перезапущен, переписка та же", 3500); await refresh(); if (r.id) await openSession(r.id); }
      catch (e) { toast("Не вышло: " + e.message, 5000); }
    } })),
    ...(off ? [{ label: "Режимы недоступны у этого агента", icon: "warn", sub: d.note, run: () => toast(d.note, 4500) }] : [])]);
}
