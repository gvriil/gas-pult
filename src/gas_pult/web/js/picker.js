// Модель и усилие — один выбор (владелец 19.11: «как открываются усилия списочком, так и в этом же списочке слева
// должны открываться модели; и не только в начале, а и в процессе, когда сессия уже завелась»). Слева — модели,
// справа — усилия выбранной модели (у Haiku и моделей со своим ключом поставщика усилий нет — колонка серая).
// Касание модели меняет правую колонку; выбор усилия применяет и закрывает. На телефоне — модели сверху, усилия
// снизу в одной шторке. Один компонент — в «Новом чате» (черновик) и в открытом чате: смена в процессе — один
// перезапуск с --model и --effort (тот же разговор, --resume), а только усилие — без перезапуска, «Экран» не
// открывается.

const EFFORT = [["auto", "Авто", "Claude сам решает"], ["low", "Низкие", "быстро и дёшево"], ["medium", "Обычные", "обычные задачи"],
  ["high", "Высокие", "сложные задачи"], ["xhigh", "Очень высокие", "архитектура, сложный разбор"], ["max", "Максимальные", "дольше и дороже всего"]];
const SUB = { fable: "самая мощная, дороже", opus: "самая сильная", sonnet: "баланс скорости и качества", haiku: "самая быстрая" };
// Усилие — у Claude Code с подпиской или ключом Anthropic, и у Haiku тоже (владелец 20.11; проверено: claude -p
// --model haiku --effort low отвечает без ошибки, строка статуса Haiku показывает уровень). Другим поставщикам — нет.
const hasEffort = (profile) => (profile || "claude") === "claude";
// Модель чата, если её не выбирали вручную (model_own пуст): «Haiku 5.5» из строки статуса → алиас окна выбора
const aliasOf = (name, list) => { const n = String(name || "").toLowerCase(); if (!n) return "";
  return (list.find((m) => n === String(m.name).toLowerCase()) || list.find((m) => n.includes(m.alias)))?.alias || ""; };

// [{alias, name, sub}] — модели поставщика чата (с «Авто» сверху — модель по умолчанию поставщика)
function models(profile) {
  const p = profileOf(profile || "claude");
  const auto = { alias: "", name: "Авто", sub: "модель по умолчанию" };
  if (p?.id === "openrouter") return [auto, ...(p.approved_models || []).map((id) => ({ alias: id, name: id, sub: "" }))];
  if (p && p.needs_key) return [auto, ...[[p.main || p.default_main, "основная", "opus"], [p.fast || p.default_fast, "быстрая — рутина и субагенты", "haiku"]]
    .map(([name, sub, alias]) => ({ alias, name, sub }))];
  return [auto, ...(meta.models || []).map((m) => ({ alias: m, name: m, sub: SUB[m] || "" }))];
}

// Три режима (разбор Gemini, №7; владелец: «по всем пунктам да»): человеку — «Авто / Быстро / Обычно / Глубоко»,
// модель и усилия — в одном листе для всех (choiceSheet). Штаб 21.11, вариант А: режим = усилие на текущей модели чата.
export const MODES = [["low", "Быстро", "коротко и быстро — простые вопросы", "bolt", ""],
  ["medium", "Обычно", "для большинства задач", "chat", ""], ["high", "Глубоко", "сложные задачи — дольше и тщательнее", "spark", ""]];
const AUTO_MODE = ["auto", "Авто", "автоматический выбор уровня", "spark", ""];
export const modeOf = (effort) => (!effort || effort === "auto" ? AUTO_MODE
  : MODES.find(([e]) => e === effort) || (/^(high|xhigh|max)$/.test(effort || "") ? MODES[2] : MODES[1]));

// «Другой поставщик или агент…»: всем, кроме наблюдателя (владелец 19.12). Какие поставщики открыты человеку и чей это
// чат — решает сервер («Поставщики» на /users, свой чат, деньги).
const otherItem = (s) => meta.role === "viewer" ? [] : [{ label: "Другой поставщик или агент…", icon: "swap", sub: "авто, Claude, OpenRouter, Codex, Antigravity…",
  run: () => (s ? switchProfile(s) : pickProfile(draftPick, undefined, { all: true })) }];
// Участнику и пространству «Другой поставщик…» не нужен (набор задаёт владелец), но что можно подключить самому — видно:
// ключ поставщика, которого в листе ещё нет («Подключить ключ OpenRouter»). Подключать нечего — пункта нет.
const connectable = (profs, d) => {
  const have = new Set(profs.map((p) => p.id));
  // участнику пространства /api/meta отдаёт profiles: [] — подключаемое приходит в ответе самого листа (``d.connect``)
  const list = (d?.connect || (meta?.profiles || []).filter((p) => p.needs_key && !p.key && !p.gateway && !p.oauth_only
    && !p.denied && !p.not_ready)).filter((p) => !have.has(p.id));
  return list.find((p) => p.id === "openrouter") || list[0] || null;
};
const connectBtn = (profs, d) => meta?.role === "viewer" || !connectable(profs, d) ? ""
  : `<button class="mp-other" type="button" id="mpConnect">${ic("key")}<span>Подключить ключ ${esc(connectable(profs, d).title)}</span></button>`;
const otherBtn = (s) => meta.role === "viewer" ? ""
  : `<button class="mp-other" type="button" id="mpOther">${ic("swap")}<span>Другой поставщик или агент…</span></button>`;

let PLG = null;
const loadPickLogos = () => (PLG ? Promise.resolve(PLG) : part("logos").then((m) => (PLG = m)).catch(() => null));
const pLogo = (id, title) => {
  const lg = PLG || (typeof LOGOS !== "undefined" ? LOGOS : null);
  const s = lg?.byId(id) || lg?.byName(title || id) || "";
  return s ? `<span class="brand-ic" style="width:24px;height:24px;min-width:24px;max-width:24px;flex:0 0 24px;border-radius:6px">${s}</span>` : "";
};
const AGY_EFF = [["low", "Низкое", "быстро"], ["medium", "Обычное", "баланс"], ["high", "Высокое", "глубокий разбор"],
  ["xhigh", "Очень высокое", "сложная архитектура"], ["max", "Максимум", "наибольшая глубина"]];

// s — открытый чат; без s — черновик «Нового чата» (DRAFT)
// Чат пространства у амбассадора (владелец 18.12): поставщики и модели — те, что владелец дал пространству (список
// с сервера, /api/space/models); выбор — перезапуск этого чата с тем же разговором (/api/space/model).
const ambassador = (s) => !!(s?.space && meta?.space?.level === "ambassador");
const GROUPS = [["subscription", "Подписки"], ["api", "OpenRouter и другие ключи"]];       // сначала подписки, потом ключи API
const EFF_L = { none: ["Нет", "без размышлений"], ultra: ["Ультра", "наибольшая глубина"], auto: ["Авто", "поставщик решает сам"], low: ["Низкое", "быстро"], medium: ["Обычное", "баланс"], high: ["Высокое", "глубокий разбор"],
  xhigh: ["Очень высокое", "сложная архитектура"], max: ["Максимум", "наибольшая глубина"] };
// Один выбор модели для чата пространства (открытый — ``s``, новый — ``s`` нет): логотипы, группы «Подписки» → «OpenRouter и
// ключи API», у каждого поставщика своя модель и (где есть) усилие. Данные — /api/space/models (space_models.choices):
// только то, что владелец дал пространству и открыл человеку. Открытый чат — перезапуск с тем же разговором, новый — в черновик.
async function spaceOpen(s) {
  let d;
  try { [d] = await Promise.all([api("/api/space/models" + (s ? "?w=" + encodeURIComponent(s.id) : "")), loadPickLogos()]); }
  catch (e) { return toast("Не вышло: " + e.message, 4500); }
  return choiceSheet(s, d, (p, m, effort, force) => spaceApply(s, p, m, force, effort));
}

// Один лист выбора модели и усилия — для всех (владелец 19.12: «должно быть унифицировано у всех»): владелец, участник,
// амбассадор, пространство, фокус-ссылка. Разница — только в том, что открыто (данные ``d``); применение — ``onApply``.
// Всегда одно действие «Выбрать»: смена модели перезапускает окно, поэтому не по касанию, а по явной кнопке.
function choiceSheet(s, d, onApply, owner) {
  const profs = d.profiles || [];
  helpSheet("sheet.model");
  const now = String(s?.model || "").replace(/^claude-?/i, "").trim();
  const here = (p, m) => s && p.id === d.profile && (d.model ? m.alias === d.model : !!m.alias && now.toLowerCase().includes(m.alias.toLowerCase()));
  const first = profs.find((p) => p.id === (s ? d.profile : DRAFT?.profile)) || profs[0];
  const sel = { p: first?.id || "", m: s ? (d.model || "") : (DRAFT?.model || ""), e: s ? (d.effort || "") : (DRAFT?.effort || "") };
  const effsOf = (p, m) => m?.efforts?.length ? m.efforts : p?.efforts || [];       // у модели свои уровни (Codex) или у поставщика
  const dflt = (p, m) => { const l = effsOf(p, m); return m?.effort && l.includes(m.effort) ? m.effort : l.includes("auto") ? "auto" : l.includes("high") ? "high" : l[0] || ""; };   // что применится, если не выбирали
  // Лист открывается с ТЕКУЩИМИ моделью и усилием окна (штаб 19.12): иначе «Выбрать» молча сменит усилие. Модель Gemini
  // в окне — id конкретного уровня («google/gemini-4-neon-medium»): находим семейство и его уровень.
  const last = (x) => String(x || "").split("/").pop();
  const famOf = first?.models.find((m) => d.model && Object.values(m.variants || {}).some((id) => last(id) === last(d.model)));
  if (famOf) { sel.m = famOf.alias; sel.e = sel.e || Object.entries(famOf.variants).find(([, id]) => last(id) === last(d.model))[0]; }
  if (s && first && !first.models.some((m) => m.alias === sel.m)) sel.m = first.models.find((m) => here(first, m))?.alias ?? first.models[0]?.alias ?? "";
  const opener = document.activeElement;           // T670: после закрытия фокус — на чип, откуда открыли
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.model");
  bg.innerHTML = `<div class="sheet mpick" role="dialog" aria-label="Модель"><h3>Модель · ${s ? "этот чат" : "новый чат"}</h3>
    <div class="mp-sub">${s && now ? "Сейчас: <b>" + esc(now) + "</b>" : "Подписки — первыми, затем OpenRouter и другие ключи"}</div>
    <div class="mp-body" id="spBody"></div><div class="mp-foot"><button class="btn" type="button" id="spOk"></button>${owner ? otherBtn(s) : connectBtn(profs, d)}</div>
    <button class="cancel" data-close>Закрыть</button></div>`;
  document.body.append(bg);
  let warned = false;                                      // расхождение «работает одно, при перезапуске — другое» решено
  const cur = () => profs.find((p) => p.id === sel.p), mod = () => cur()?.models.find((m) => m.alias === sel.m);
  const draw = () => {
    const body = bg.querySelector("#spBody");
    if (!profs.length) { body.innerHTML = `<p class="note" style="padding:8px 12px">В пространстве пока нет моделей для выбора — поставщика подключает владелец пульта.</p>`; bg.querySelector("#spOk").hidden = true; return; }
    const df = d.differ && !warned ? `<div class="mp-warn" id="mpWarn"><p>После перезапуска чат запустится на ${esc(d.differ.savedName)}.</p><div class="mp-wb"><button class="btn" type="button" data-keep="live">Оставить ${esc(d.differ.liveName)}</button><button class="btn ghost" type="button" data-keep="saved">Запускать ${esc(d.differ.savedName)}</button></div></div>` : "";
    body.innerHTML = df + GROUPS.map(([g, title]) => {
      const list = profs.filter((p) => (p.group || "api") === g); if (!list.length) return "";
      return `<div class="mp-h">${esc(title)}</div>` + list.map((p) => `<div class="mp-prov${p.id === sel.p ? " on" : ""}">
        <div class="mp-ph">${pLogo(p.id, p.title)}<b>${esc(p.title)}</b>${s && p.id === d.profile ? `<small>сейчас</small>` : ""}</div>
        <div class="mp-list" role="radiogroup" aria-label="${esc(p.title)}">${p.models.map((m) => {
          const on = p.id === sel.p && m.alias === sel.m;
          return `<button type="button" role="radio" aria-checked="${on}" class="mp-it${on ? " on" : ""}" data-p="${esc(p.id)}" data-m="${esc(m.alias)}">${ic(m.alias ? "chip" : "spark")}<span><b>${esc(m.alias ? m.name : "Авто")}</b><small>${esc(m.sub || "")}</small></span></button>`; }).join("")}</div>
        ${p.id === sel.p && effsOf(p, mod()).length ? `<div class="mp-h" style="margin-top:6px">Усилие</div><div class="mp-effs" role="radiogroup" aria-label="Усилие">${effsOf(p, mod()).map((e) => `<button type="button" role="radio" aria-checked="${(sel.e || dflt(p, mod())) === e}" class="mp-eff${(sel.e || dflt(p, mod())) === e ? " on" : ""}" data-e="${esc(e)}" title="${esc((EFF_L[e] || [e, ""])[1])}">${esc((EFF_L[e] || [e])[0])}</button>`).join("")}</div>` : ""}</div>`).join("");
    }).join("");
    const m = mod(), shownE = sel.e || dflt(cur(), m), eff = effsOf(cur(), m).length && shownE && shownE !== "auto" ? " · " + (EFF_L[shownE] || [shownE])[0].toLowerCase() : "";
    bg.querySelector("#spOk").textContent = "Выбрать: " + [cur()?.title, m ? (m.alias ? m.name : "Авто") : ""].filter(Boolean).join(" · ") + eff;
  };
  draw();
  bg.addEventListener("click", (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) { bg.remove(); try { opener?.focus?.(); } catch (er) { /* нет чипа */ } return; }
    const k = e.target.closest("[data-keep]");
    if (k) {                                        // оставить реальную модель (запомнить) или прежнюю: ничего без решения человека
      if (k.dataset.keep === "saved") { warned = true; draw(); return toast("После перезапуска — " + d.differ.savedName, 3000); }
      return api("/api/model", { w: s.id, name: d.differ.live, keep: true }).then(() => { s.model_own = d.differ.live; warned = true; draw(); toast("Будет запускаться " + d.differ.liveName, 3000); },
        (err) => toast("Не сохранилось: " + err.message, 5000));
    }
    const mb = e.target.closest("[data-m]"), eb = e.target.closest("[data-e]");
    if (mb) {
      sel.p = mb.dataset.p; sel.m = mb.dataset.m;
      if (!effsOf(cur(), mod()).includes(sel.e)) sel.e = "";                 // у другой модели уровни другие — берём её по умолчанию
      return draw();
    }
    if (eb) { sel.e = eb.dataset.e; return draw(); }
    if (e.target.closest("#mpOther")) { bg.remove(); return s ? switchProfile(s) : pickProfile(draftPick, undefined, { all: true }); }
    if (e.target.closest("#mpConnect")) { const p = connectable(profs, d); bg.remove(); return p && profileForm(p); }
    if (e.target.closest("#spOk")) {
      const p = cur(), m = mod(); if (!p || !m) return;
      bg.remove();
      const effort = sel.e || dflt(p, m);
      const pm = m.variants?.[effort] ? { ...m, alias: m.variants[effort] } : m;      // семейство Gemini: уровень выбирает конкретную модель
      if (s) return onApply(p, pm, effort, false);
      Object.assign(DRAFT, { profile: p.id, model: pm.alias, mname: pm.alias ? pm.name : "", effort: effort === "auto" ? "" : effort, auto: false }); paintDraft();
    }
  });
  bg.querySelector(".mp-it.on, .mp-it")?.focus();
}
// Пока окно перезапускается, чип у поля говорит «Переключаю на …», а не показывает прежнюю модель (штаб 19.12)
function markSwitching(s, label) {
  if (!s) return;
  window.PICK_SWITCH = { w: s.id, text: "Переключаю на " + label + "…", until: Date.now() + 45000 };
  if (typeof paintTools === "function") paintTools(s);
}
const unmarkSwitching = () => { window.PICK_SWITCH = null; };

async function spaceApply(s, p, m, force, effort) {
  const shown = m.alias ? m.name : "Авто · " + p.title;
  toast("Перезапускаю этот чат с " + shown + "…", 6000);
  markSwitching(s, shown);
  try {
    const d = await api("/api/space/model", { w: s.id, profile: p.id, model: m.alias, ...(effort ? { effort } : {}), ...(force ? { force } : {}) });
    unmarkSwitching();
    if (SIM.on) { await sLoad(); sPick(d.id); } else { await refresh(); await openSession(d.id); }
    toast(`«${shown}»${effort && effort !== "auto" ? " · усилия: " + (EFF_L[effort] || [effort])[0].toLowerCase() : ""} — только для этого чата` + (d.continued ? "; разговор продолжается" : ""), 4500);
    if (d.draft) setTimeout(() => {                   // набранное и не отправленное — обратно в поле
      for (const id of ["sInput", "input"]) { const el = document.getElementById(id); if (el && !el.value) { el.value = d.draft; fitLines(el); } }
    }, 400);
  } catch (e) { unmarkSwitching(); if (s) paintTools(s); forceAsk(e, () => spaceApply(s, p, m, true, effort)); }
}

export function open(s) {
  if (ambassador(s)) return spaceOpen(s);
  if (!s && meta?.space) return meta.space.level === "ambassador" ? spaceOpen(null) : pickProfile(draftPick, undefined, { all: true });
  return ownerOpen(s);
}

// Владелец, участник, фокус-ссылка: тот же лист, данные — из реестра «Чем работать» (executors.js): только то, что человеку
// открыто. Codex и Antigravity — со своими моделями и уровнями усилия; остальное (Pi, OpenCode…) — «Другой поставщик…».
const AGENTS = ["codex", "antigravity"];
const CLAUDE_EFFORTS = ["auto", "low", "medium", "high", "xhigh", "max"];
async function ownerOpen(s) {
  let reg;
  try { const ex = await part("executors"); [reg] = await Promise.all([ex.load(true), loadPickLogos()]); }
  catch (e) { return toast("Не вышло: " + e.message, 4500); }
  const execs = reg.executors || [], provs = reg.providers || [], profiles = [];
  const real = models("claude").filter((m) => m.alias);
  if (!provs.length || provs.find((x) => x.id === "claude")?.usable !== false) {
    profiles.push({ id: "claude", title: "Claude", group: "subscription", efforts: CLAUDE_EFFORTS,
      models: [{ alias: "", name: "Авто", sub: "модель по умолчанию" }, ...real.map((m) => ({ alias: m.alias, name: m.name.charAt(0).toUpperCase() + m.name.slice(1), sub: m.sub }))] });   // T775: вернуть чат на авто можно
  }
  for (const x of execs) {
    if (!AGENTS.includes(x.id) || !x.usable) continue;
    const ms = (x.models || []).map((m) => ({ alias: m.id, name: m.name || m.id, sub: "", efforts: m.efforts, effort: m.effort, variants: m.variants }));
    profiles.push({ id: x.id, title: x.title, group: "subscription",
      efforts: x.efforts?.length ? x.efforts : [...new Set(ms.flatMap((m) => m.efforts || []))],   // уровни — у самой программы
      models: ms.length ? ms : [{ alias: "", name: "Авто", sub: "модель по умолчанию программы" }] });
  }
  for (const x of provs) if (x.id !== "claude" && x.usable) profiles.push({ id: x.id, title: x.title, group: "api", efforts: [], models: models(x.id) });
  const cur = s ? (s.harness && s.harness !== "claude" ? s.harness : s.profile || "claude") : DRAFT?.profile || "claude";
  let alias = s ? (cur === "claude" ? aliasOf(s.model, real) || s.model_own || "" : AGENTS.includes(cur) ? s.model || "" : s.model_own || "") : "";
  let curEffort = s?.effort && s.effort !== "auto" ? s.effort : "";
  const fam = AGENTS.includes(cur) ? profiles.find((p) => p.id === cur)?.models.find((m) => alias && String(alias).toLowerCase().startsWith(String(m.name).toLowerCase())) : null;
  if (fam) { curEffort = curEffort || (/\((\w+)\)\s*$/.exec(alias)?.[1] || "").toLowerCase(); alias = fam.alias; }   // «Gemini Neon (Medium)» → семейство + усилие
  const nm = (a) => { const n = real.find((m) => m.alias === a)?.name || a || "Авто"; return n.charAt(0).toUpperCase() + n.slice(1); };
  const saved = s?.model_own && real.some((m) => m.alias === s.model_own) ? s.model_own : "";
  const differ = s && cur === "claude" && alias && saved && alias !== saved ? { live: alias, saved, liveName: nm(alias), savedName: nm(saved) } : null;
  const label = (p, m) => (m.alias ? m.name : "Авто · " + p.title);
  const cs = (p) => ({ model: alias, effort: s?.effort || "auto", foreign: false });
  const run = async (p, m, effort, force) => {
    if (p.id === cur && !AGENTS.includes(p.id)) return apply(s, m.alias, m.name, effort, cs(p), force);   // тот же поставщик: модель и усилие без смены окна
    toast("Перезапускаю этот чат с " + label(p, m) + "…", 6000);
    markSwitching(s, label(p, m));
    const cross = p.id !== cur && (AGENTS.includes(cur) || AGENTS.includes(p.id));
    try {
      const d = await api("/api/restart", { w: s.id, profile: p.id, keep: true, ...(m.alias ? { model: m.alias } : {}),
        ...(effort && effort !== "auto" ? { effort } : {}), ...(cross ? { handoff: true } : {}), ...(force ? { force: true } : {}) });
      unmarkSwitching();
      await refresh(); await openSession(d.id); OB?.take(d);
      toast(d.warn || `«${label(p, m)}» — разговор продолжается`, d.warn ? 9000 : 4500);
    } catch (e) { unmarkSwitching(); paintTools(s); forceAsk(e, () => run(p, m, effort, true)); }
  };
  return choiceSheet(s, { profiles, profile: cur, model: alias, differ, effort: curEffort }, run, true);
}

// Выбор из «Чем работать» (js/executors.js) в черновик: поставщик или агент, модель (алиас и имя), «Авто»
const draftPick = (pid, model, auto, mname) => { if (DRAFT) { Object.assign(DRAFT, { profile: pid, model: model || "", mname: mname || "", auto: !!auto }); paintDraft(); } };

// Смена модели закрывает прежнее окно. Есть фоновые задачи (сервер, сборка) — останавливать ли их, решает человек.
export function forceAsk(e, again) {
  if (e.code !== "force") return toast("Не вышло: " + e.message, 5000);
  sheet("Остановить фоновые задачи?", [{ info: true, icon: "warn", label: e.message, sub: "История чата и файлы останутся" },
    { label: "Остановить и продолжить", icon: "power", danger: true, run: again }], "Оставить как есть");
}

async function apply(s, alias, name, effort, cur, force) {
  if (!s) {                                            // «Новый чат»: только запомнить — запуск при первой отправке
    if (DRAFT) { DRAFT.model = alias; DRAFT.mname = alias ? (name || alias) : ""; DRAFT.effort = effort || ""; paintDraft(); }
    return;
  }
  const label = effort ? (EFFORT.find(([v]) => v === effort)?.[1] || effort).toLowerCase() : "";
  if (alias === cur.model && effort && !cur.foreign && s.status !== "stopped") {   // та же модель — только усилие, без перезапуска
    try { await api("/api/effort", { w: s.id, level: effort }); toast("Усилия: " + label); refresh(); }
    catch (e) { toast("Не вышло: " + e.message, 4500); }
    return;
  }
  const shown = alias ? name : "Авто (по умолчанию)";
  toast("Перезапускаю этот чат с " + shown + "…", 6000);
  markSwitching(s, shown);
  try {
    const d = s.status === "stopped"
      ? await api("/api/restart", { w: s.id, profile: s.profile || "claude", keep: true, ...(alias ? { model: alias } : {}) })
      : await api("/api/model", { w: s.id, name: alias, ...(effort ? { effort } : {}), ...(force ? { force } : {}) });
    unmarkSwitching();
    await refresh(); await openSession(d.id);
    OB?.take(d);
    toast(d.warn || (d.continued ? `«${shown}» — прерванный ответ продолжу этой моделью`
      : `«${shown}»${effort && effort !== "auto" ? " · усилия: " + label : ""} — только для этого чата`), d.warn ? 9000 : 4500);
  } catch (e) { unmarkSwitching(); paintTools(s); forceAsk(e, () => apply(s, alias, name, effort, cur, true)); }
}

document.head.insertAdjacentHTML("beforeend", `<style>
  .sheet.mpick { max-width: 640px; display: flex; flex-direction: column; overflow: hidden; }
  .mpick > h3, .mpick > .mp-sub, .mpick > .mp-foot, .mpick > .cancel { flex: none; }
  .mp-sub { padding: 0 18px 8px; font-size: calc(13px * var(--fz, 1)); color: var(--text-secondary); }
  .mp-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0 8px 8px; }
  .mp-cols { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
  @media (min-width: 640px) { .sheet.mpick { width: min(640px, 100%); max-height: min(86vh, 760px); } .mp-cols { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 0; }
    .mp-col + .mp-col { border-left: 1px solid var(--border-subtle); padding-left: 8px; margin-left: 8px; } }
  .mp-col { display: grid; gap: 2px; align-content: start; min-width: 0; }
  .mp-col + .mp-col { border-top: 1px solid var(--border-subtle); padding-top: 8px; }
  @media (min-width: 640px) { .mp-col + .mp-col { border-top: 0; padding-top: 0; } }
  .mp-h { margin: 4px 10px 4px; font-size: calc(12px * var(--fz, 1)); color: var(--text-secondary); font-weight: 600; text-transform: uppercase; letter-spacing: .06em; }
  .mp-list { display: grid; gap: 2px; min-width: 0; }
  .mp-prov { margin: 0 0 10px; } .mp-ph { display: flex; align-items: center; gap: 8px; margin: 6px 10px 2px; } .mp-ph b { font-weight: 600; } .mp-ph small { color: var(--text-secondary); }
  .mp-effs { display: flex; flex-wrap: wrap; gap: 6px; padding: 0 10px 4px; }
  .sheet.mpick .mp-eff { width: auto; margin: 0; flex: 0 0 auto; }
  .mp-eff { min-height: 44px; padding: 0 14px; border: 1px solid var(--border-subtle); border-radius: var(--radius-pill); background: none; color: var(--text-primary); font: inherit; font-size: calc(14px * var(--fz, 1)); }
  .mp-eff.on { background: var(--accent-soft); color: var(--accent-primary); border-color: transparent; font-weight: 600; }
  .sheet.mpick .mp-it { display: flex; align-items: center; gap: 10px; width: 100%; margin: 0; box-sizing: border-box; min-height: 48px; padding: 8px 10px; border: 0; border-radius: var(--radius-sm); background: none;
           color: var(--text-primary); font: inherit; text-align: left; cursor: pointer; }
  .mp-it span { display: grid; flex: 1; min-width: 0; }
  .mp-it b { font-weight: 600; overflow-wrap: anywhere; }
  .mp-it small { color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); overflow-wrap: anywhere; }
  .mp-it .i { color: var(--text-secondary); flex: none; } .sheet.mpick .mp-it.on { background: var(--accent-soft); color: var(--accent-primary); } .sheet.mpick .mp-it.on .i { color: var(--accent-primary); }
  @media (hover: hover) { .sheet.mpick .mp-it:hover { background: var(--bg-subtle); } .sheet.mpick .mp-it.on:hover { background: var(--accent-soft); } }
  .mp-it:focus-visible, .mp-other:focus-visible { outline: 2px solid var(--border-focus); outline-offset: -2px; }
  .mp-warn { margin: 0 4px 8px; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--bg-subtle); }
  .mp-warn p { margin: 0 0 8px; } .mp-wb { display: flex; gap: 8px; flex-wrap: wrap; }
  .sheet.mpick .mp-warn .btn { margin: 0; width: auto; flex: 1 1 140px; min-height: 44px; background: var(--accent-primary); color: var(--on-accent); border-radius: var(--radius-sm); }
  .sheet.mpick .mp-warn .btn.ghost { background: transparent; color: var(--accent-primary); border: 1px solid var(--border-subtle); }
  .mp-none { margin: 6px 10px 10px; color: var(--text-secondary); }
  .sheet.mpick .mp-apply { width: calc(100% - 16px); margin: 0 8px 8px; justify-content: center; background: var(--accent-primary); color: var(--on-accent); border-radius: var(--radius-pill); }
  .mp-agent { padding: 8px 10px; } .mp-agent p { margin: 0 0 8px; }
  .mp-foot { padding: 4px 8px 0; border-top: 1px solid var(--border-subtle); background: var(--bg-surface); }
  .sheet.mpick .mp-other { display: flex; align-items: center; gap: 10px; width: 100%; margin: 2px 0; box-sizing: border-box; min-height: 44px; padding: 8px 10px; border: 0;
              border-radius: var(--radius-sm); background: none; color: var(--accent-primary); font: inherit; cursor: pointer; }
</style>`);
