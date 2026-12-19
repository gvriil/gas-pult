// Модель и усилие — один выбор (владелец 19.11: «как открываются усилия списочком, так и в этом же списочке слева
// должны открываться модели; и не только в начале, а и в процессе, когда сессия уже завелась»). Слева — модели,
// справа — усилия выбранной модели (у Haiku и моделей со своим ключом поставщика усилий нет — колонка серая).
// Касание модели меняет правую колонку; выбор усилия применяет и закрывает. На телефоне — модели сверху, усилия
// снизу в одной шторке. Один компонент — в «Новом чате» (черновик) и в открытом чате: смена в процессе — один
// перезапуск с --model и --effort (тот же разговор, --resume), а только усилие — без перезапуска, «Экран» не
// открывается.

const EFFORT = [["auto", "Авто", "Claude сам решает"], ["low", "Низкие", "быстро и дёшево"], ["medium", "Средние", "обычные задачи"],
  ["high", "Высокие", "сложные задачи"], ["xhigh", "Очень высокие", "архитектура, сложный разбор"], ["max", "Максимальные", "дольше и дороже всего"]];
const SUB = { opus: "самая сильная", sonnet: "баланс скорости и качества", haiku: "самая быстрая" };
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
// модель и шесть усилий — разработчику и по «Точнее…». Штаб 21.11, вариант А: режим = усилие на текущей модели чата.
export const MODES = [["low", "Быстро", "коротко и быстро — простые вопросы", "bolt", ""],
  ["medium", "Обычно", "для большинства задач", "chat", ""], ["high", "Глубоко", "сложные задачи — дольше и тщательнее", "spark", ""]];
const AUTO_MODE = ["auto", "Авто", "автоматический выбор уровня", "spark", ""];
export const modeOf = (effort) => (!effort || effort === "auto" ? AUTO_MODE
  : MODES.find(([e]) => e === effort) || (/^(high|xhigh|max)$/.test(effort || "") ? MODES[2] : MODES[1]));

function openModes(s, profile, sel, cur) {
  const now = modeOf(cur.effort)[0];
  const prov = profileOf(profile || "claude")?.title || "Claude";
  helpSheet("sheet.model");
  sheet("Режим" + (s ? " · этот чат" : ""), [
    { info: true, icon: "chip", label: (DRAFT?.auto && !s ? "Авто · " : "") + prov, sub: s?.model || DRAFT?.mname || DRAFT?.model || "модель по умолчанию" },
    ...[AUTO_MODE, ...MODES].map(([e, label, sub, icon, model]) => ({ label, sub, icon, on: e === now, run: () => {
      const alias = model || sel, name = models(profile).find((x) => x.alias === alias)?.name || alias;
      return apply(s, alias, name, e, { ...cur, model: sel });
    } })),
    ...otherItem(s),
    { label: "Точнее…", icon: "settings", sub: "модель и усилие", run: () => open(s, true) }]);
}

// «Другой поставщик или агент…»: всем, кроме наблюдателя (владелец 19.12). Какие поставщики открыты человеку и чей это
// чат — решает сервер («Поставщики» на /users, свой чат, деньги).
const otherItem = (s) => meta.role === "viewer" ? [] : [{ label: "Другой поставщик или агент…", icon: "swap", sub: "авто, Claude, OpenRouter, Codex, Antigravity…",
  run: () => (s ? switchProfile(s) : pickProfile(draftPick, undefined, { all: true })) }];
const otherBtn = (s) => meta.role === "viewer" ? ""
  : `<button class="mp-other" type="button" id="mpOther">${ic("swap")}<span>Другой поставщик или агент…</span></button>`;

// Другой агент (Codex, Antigravity, Pi, OpenCode, Hermes): не показываем ему модели Claude Code
function agentOf(s, profile) {
  const id = s?.harness && s.harness !== "claude" ? s.harness : profile;
  if (!id || id === "claude" || profileOf(id)) return null;
  return (meta.agents || []).find((a) => a.id === id) || { id, title: id.charAt(0).toUpperCase() + id.slice(1) };
}

let PLG = null;
const loadPickLogos = () => (PLG ? Promise.resolve(PLG) : part("logos").then((m) => (PLG = m)).catch(() => null));
const pLogo = (id, title) => {
  const lg = PLG || (typeof LOGOS !== "undefined" ? LOGOS : null);
  const s = lg?.byId(id) || lg?.byName(title || id) || "";
  return s ? `<span class="brand-ic" style="width:24px;height:24px;min-width:24px;max-width:24px;flex:0 0 24px;border-radius:6px">${s}</span>` : "";
};
const AGY_EFF = [["low", "Низкое", "быстро"], ["medium", "Среднее", "баланс"], ["high", "Высокое", "глубокий разбор"],
  ["xhigh", "Очень высокое", "сложная архитектура"], ["max", "Максимум", "наибольшая глубина"]];

// s — открытый чат; без s — черновик «Нового чата» (DRAFT); full — сразу модель и усилие («Точнее…», разработчик)
// Чат пространства у амбассадора (владелец 18.12): поставщики и модели — те, что владелец дал пространству (список
// с сервера, /api/space/models); выбор — перезапуск этого чата с тем же разговором (/api/space/model).
const ambassador = (s) => !!(s?.space && meta?.space?.level === "ambassador");
const GROUPS = [["subscription", "Подписки"], ["api", "OpenRouter и другие ключи"]];       // сначала подписки, потом ключи API
const EFF_L = { auto: ["Авто", "поставщик решает сам"], low: ["Низкое", "быстро"], medium: ["Среднее", "баланс"], high: ["Высокое", "глубокий разбор"],
  xhigh: ["Очень высокое", "сложная архитектура"], max: ["Максимум", "наибольшая глубина"] };
// Один выбор модели для чата пространства (открытый — ``s``, новый — ``s`` нет): логотипы, группы «Подписки» → «OpenRouter и
// ключи API», у каждого поставщика своя модель и (где есть) усилие. Данные — /api/space/models (space_models.choices):
// только то, что владелец дал пространству и открыл человеку. Открытый чат — перезапуск с тем же разговором, новый — в черновик.
async function spaceOpen(s) {
  let d;
  try { [d] = await Promise.all([api("/api/space/models" + (s ? "?w=" + encodeURIComponent(s.id) : "")), loadPickLogos()]); }
  catch (e) { return toast("Не вышло: " + e.message, 4500); }
  const profs = d.profiles || [];
  helpSheet("sheet.model");
  const now = String(s?.model || "").replace(/^claude-?/i, "").trim();
  const here = (p, m) => s && p.id === d.profile && (d.model ? m.alias === d.model : !!m.alias && now.toLowerCase().includes(m.alias.toLowerCase()));
  const first = profs.find((p) => p.id === (s ? d.profile : DRAFT?.profile)) || profs[0];
  const sel = { p: first?.id || "", m: s ? (d.model || "") : (DRAFT?.model || ""), e: s ? "" : (DRAFT?.effort || "") };
  const dflt = (p) => (p?.efforts || []).includes("auto") ? "auto" : (p?.efforts || []).includes("high") ? "high" : "";   // что применится, если не выбирали
  if (s && first && !first.models.some((m) => m.alias === sel.m)) sel.m = first.models.find((m) => here(first, m))?.alias ?? first.models[0]?.alias ?? "";
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.model");
  bg.innerHTML = `<div class="sheet mpick" role="dialog" aria-label="Модель"><h3>Модель · ${s ? "этот чат" : "новый чат"}</h3>
    <div class="mp-sub">${s && now ? "Сейчас: <b>" + esc(now) + "</b>" : "Подписки — первыми, затем OpenRouter и другие ключи"}</div>
    <div class="mp-body" id="spBody"></div><div class="mp-foot"><button class="btn" type="button" id="spOk"></button></div>
    <button class="cancel" data-close>Закрыть</button></div>`;
  document.body.append(bg);
  const cur = () => profs.find((p) => p.id === sel.p), mod = () => cur()?.models.find((m) => m.alias === sel.m);
  const draw = () => {
    const body = bg.querySelector("#spBody");
    if (!profs.length) { body.innerHTML = `<p class="note" style="padding:8px 12px">В пространстве пока нет моделей для выбора — поставщика подключает владелец пульта.</p>`; bg.querySelector("#spOk").hidden = true; return; }
    body.innerHTML = GROUPS.map(([g, title]) => {
      const list = profs.filter((p) => (p.group || "api") === g); if (!list.length) return "";
      return `<div class="mp-h">${esc(title)}</div>` + list.map((p) => `<div class="mp-prov${p.id === sel.p ? " on" : ""}">
        <div class="mp-ph">${pLogo(p.id, p.title)}<b>${esc(p.title)}</b>${s && p.id === d.profile ? `<small>сейчас</small>` : ""}</div>
        <div class="mp-list" role="radiogroup" aria-label="${esc(p.title)}">${p.models.map((m) => {
          const on = p.id === sel.p && m.alias === sel.m;
          return `<button type="button" role="radio" aria-checked="${on}" class="mp-it${on ? " on" : ""}" data-p="${esc(p.id)}" data-m="${esc(m.alias)}">${ic(m.alias ? "chip" : "spark")}<span><b>${esc(m.alias ? m.name : "Авто")}</b><small>${esc(m.sub || "")}</small></span></button>`; }).join("")}</div>
        ${p.id === sel.p && p.efforts?.length ? `<div class="mp-h" style="margin-top:6px">Усилие</div><div class="mp-effs" role="radiogroup" aria-label="Усилие">${p.efforts.map((e) => `<button type="button" role="radio" aria-checked="${(sel.e || dflt(p)) === e}" class="mp-eff${(sel.e || dflt(p)) === e ? " on" : ""}" data-e="${esc(e)}" title="${esc((EFF_L[e] || [e, ""])[1])}">${esc((EFF_L[e] || [e])[0])}</button>`).join("")}</div>` : ""}</div>`).join("");
    }).join("");
    const m = mod(), shownE = sel.e || dflt(cur()), eff = cur()?.efforts?.length && shownE && shownE !== "auto" ? " · " + (EFF_L[shownE] || [shownE])[0].toLowerCase() : "";
    bg.querySelector("#spOk").textContent = "Выбрать: " + [cur()?.title, m ? (m.alias ? m.name : "Авто") : ""].filter(Boolean).join(" · ") + eff;
  };
  draw();
  bg.addEventListener("click", (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) return bg.remove();
    const mb = e.target.closest("[data-m]"), eb = e.target.closest("[data-e]");
    if (mb) { if (mb.dataset.p !== sel.p) sel.e = ""; sel.p = mb.dataset.p; sel.m = mb.dataset.m; return draw(); }
    if (eb) { sel.e = eb.dataset.e; return draw(); }
    if (e.target.closest("#spOk")) {
      const p = cur(), m = mod(); if (!p || !m) return;
      bg.remove();
      if (s) return spaceApply(s, p, m, false, sel.e);
      Object.assign(DRAFT, { profile: p.id, model: m.alias, mname: m.alias ? m.name : "", effort: sel.e === "auto" ? "" : sel.e, auto: false }); paintDraft();
    }
  });
  bg.querySelector(".mp-it.on, .mp-it")?.focus();
}
async function spaceApply(s, p, m, force, effort) {
  const shown = m.alias ? m.name : "Авто · " + p.title;
  toast("Перезапускаю этот чат с " + shown + "…", 6000);
  try {
    const d = await api("/api/space/model", { w: s.id, profile: p.id, model: m.alias, ...(effort ? { effort } : {}), ...(force ? { force } : {}) });
    if (SIM.on) { await sLoad(); sPick(d.id); } else { await refresh(); await openSession(d.id); }
    toast(`«${shown}»${effort && effort !== "auto" ? " · усилия: " + (EFF_L[effort] || [effort])[0].toLowerCase() : ""} — только для этого чата` + (d.continued ? "; разговор продолжается" : ""), 4500);
    if (d.draft) setTimeout(() => {                   // набранное и не отправленное — обратно в поле
      for (const id of ["sInput", "input"]) { const el = document.getElementById(id); if (el && !el.value) { el.value = d.draft; fitLines(el); } }
    }, 400);
  } catch (e) { forceAsk(e, () => spaceApply(s, p, m, true, effort)); }
}

export function open(s, full) {
  if (ambassador(s)) return spaceOpen(s);
  if (!s && meta?.space) return meta.space.level === "ambassador" ? spaceOpen(null) : pickProfile(draftPick, undefined, { all: true });
  loadPickLogos();
  const profile = s ? s.profile || "claude" : DRAFT?.profile || projOf(DRAFT?.proj)?.profile || "claude";
  const ag = agentOf(s, profile);
  if (ag) {
    const curM = s?.model || ag.model || "по умолчанию программы";
    const isAgy = ag.id === "antigravity";
    const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.model");
    bg.innerHTML = `<div class="sheet mpick" role="dialog" aria-label="Агент и модель"><h3>${esc(ag.title)}${s ? " — этот чат" : ""}</h3>
      <div class="mp-sub" style="display:flex;align-items:center;gap:8px">${pLogo(ag.id, ag.title)}<span>Текущая модель: <b>${esc(curM)}</b></span></div>
      <div class="mp-body"><div class="mp-agent">
      ${isAgy ? `<div class="mp-h" style="margin:0 0 6px">Усилие (глубина размышления)</div>
        <div class="mp-list">${AGY_EFF.map(([v, l, sub]) => `<button type="button" class="mp-it" data-agy-eff="${v}">${ic("bolt")}<span><b>${esc(l)}</b><small>${esc(sub)}</small></span></button>`).join("")}</div>
        <button class="btn ghost sm" type="button" id="mpAgyOpen" style="margin-top:8px">${ic("settings")}Все настройки Antigravity</button>`
        : `<p class="note">Чат работает на <b>${esc(ag.title)}</b>. Вы можете переключить этот разговор на любого другого исполнителя с сохранением контекста кнопкой ниже.</p>`}
      </div></div>
      <div class="mp-foot">${otherBtn(s)}</div>
      <button class="cancel" data-close>Закрыть</button></div>`;
    document.body.append(bg);
    loadPickLogos().then(() => {
      const sub = bg.querySelector(".mp-sub");
      if (sub && !sub.querySelector(".brand-ic")) {
        const lg = pLogo(ag.id, ag.title);
        if (lg) sub.insertAdjacentHTML("afterbegin", lg);
      }
    });
    const close = () => bg.remove();
    bg.addEventListener("click", async (e) => {
      if (e.target === bg || e.target.closest("[data-close]")) return close();
      const ae = e.target.closest("[data-agy-eff]");
      if (ae) {
        try { await api("/api/agy/prefs", { effort: ae.dataset.agyEff }); toast("Усилие Antigravity сохранено"); close(); }
        catch (err) { toast("Не вышло: " + err.message, 4500); }
        return;
      }
      if (e.target.closest("#mpAgyOpen")) { close(); return part("agy").then((m) => m.open()); }
      if (e.target.closest("#mpOther")) { close(); return s ? switchProfile(s) : pickProfile(draftPick, undefined, { all: true }); }
    });
    bg.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
    bg.querySelector("#mpOther, [data-agy-eff], [data-close]")?.focus();
    return;
  }
  const list = models(profile);
  const realList = list.filter((m) => m.alias);
  // Реальная модель чата (строка статуса) — первой; сохранённая для перезапуска (window_models) — если реальной нет.
  // Расходятся — одна строка и выбор (владелец 20.11, вариант A: «Ничего не меняется без решения человека»).
  const live = s ? aliasOf(s.model, realList) : "", stored = s?.model_own || "";
  const saved = stored && !realList.some((m) => m.alias === stored) ? "" : stored;
  let sel = (s ? live || saved : DRAFT?.model) || "";
  if (sel && !realList.some((m) => m.alias === sel)) sel = "";
  const foreign = !!s && profile === "claude" && !!s.model && !live;
  const stopped = !!s && s.status === "stopped";
  const nm = (a) => { const n = list.find((m) => m.alias === a)?.name || a || "Авто"; return n.charAt(0).toUpperCase() + n.slice(1); };
  const differ = !!(live && saved && live !== saved);
  const cur = { model: sel, effort: (s ? s.effort : DRAFT?.effort) || "auto", foreign };
  if (!full && !dev() && hasEffort(profile, sel) && !differ && !foreign && !stopped) return openModes(s, profile, sel, cur);   // человеку — режимы
  const provName = (DRAFT?.auto && !s ? "Авто · " : "") + (profileOf(profile)?.title || "Claude");
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.model");
  bg.innerHTML = `<div class="sheet mpick" role="dialog" aria-label="Модель и усилие"><h3>Модель и усилие${s ? " — этот чат" : ""}</h3>
    <div class="mp-sub" style="display:flex;align-items:center;gap:8px">${pLogo(profile, provName)}<span>Поставщик: <b>${esc(provName)}</b></span></div>
    <div class="mp-body">
    ${differ ? `<div class="mp-warn" id="mpWarn"><p>После перезапуска чат запустится на ${esc(nm(saved))}.</p><div class="mp-wb"><button class="btn" type="button" data-keep="live">Оставить ${esc(nm(live))}</button><button class="btn ghost" type="button" data-keep="saved">Запускать ${esc(nm(saved))}</button></div></div>` : ""}
    <div class="mp-cols">
      <div class="mp-col"><div class="mp-h">Модель</div><div class="mp-list" id="mpModels" role="radiogroup" aria-label="Модель"></div></div>
      <div class="mp-col"><div class="mp-h">Усилие</div><div class="mp-list" id="mpEff" role="radiogroup" aria-label="Усилие"></div></div>
    </div></div>
    <div class="mp-foot">${otherBtn(s)}</div>
    <button class="cancel" data-close>Закрыть</button></div>`;
  document.body.append(bg);
  loadPickLogos().then(() => {
    const sub = bg.querySelector(".mp-sub");
    if (sub && !sub.querySelector(".brand-ic")) {
      const lg = pLogo(profile, provName);
      if (lg) sub.insertAdjacentHTML("afterbegin", lg);
    }
  });
  const close = () => { bg.remove(); document.removeEventListener("keydown", onEsc); };
  const onEsc = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onEsc);
  const draw = () => {
    bg.querySelector("#mpModels").innerHTML = list.map((m) => `<button type="button" role="radio" aria-checked="${m.alias === sel}" class="mp-it${m.alias === sel ? " on" : ""}" data-m="${esc(m.alias)}">${ic(m.alias ? "chip" : "spark")}<span><b>${esc(m.name)}</b><small>${esc(m.sub)}</small></span></button>`).join("");
    const ok = hasEffort(profile, sel);
    const chosenName = list.find((m) => m.alias === sel)?.name || sel || "Авто";
    bg.querySelector("#mpEff").innerHTML = ok
      ? EFFORT.map(([v, label, sub]) => `<button type="button" role="radio" aria-checked="${sel === cur.model && cur.effort === v}" class="mp-it${sel === cur.model && cur.effort === v ? " on" : ""}" data-e="${v}">${ic(v === "auto" ? "spark" : "bolt")}<span><b>${esc(label)}</b><small>${esc(sub)}</small></span></button>`).join("")
        + (sel !== cur.model || cur.foreign || stopped ? `<button type="button" class="btn mp-apply" data-apply="${esc(cur.effort || "auto")}">Применить ${esc(chosenName)}</button>` : "")
      : `<p class="note mp-none">У этого поставщика уровней усилий нет.</p><button type="button" class="btn mp-apply" data-e="">Выбрать ${esc(chosenName)}</button>`;
  };
  draw();
  bg.addEventListener("click", (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) return close();
    const k = e.target.closest("[data-keep]");
    if (k) {                                            // расхождение: оставить реальную (запомнить) или прежнюю
      const warn = bg.querySelector("#mpWarn");
      if (k.dataset.keep === "saved") { warn?.remove(); return toast("После перезапуска — " + nm(saved), 3000); }
      return api("/api/model", { w: s.id, name: live, keep: true }).then(() => { s.model_own = live; warn?.remove(); toast("Будет запускаться " + nm(live), 3000); },
        (err) => toast("Не сохранилось: " + err.message, 5000));
    }
    const m = e.target.closest("[data-m]");
    if (m) { sel = m.dataset.m; return draw(); }
    const ef = e.target.closest("[data-e], [data-apply]");
    if (ef) { close(); return apply(s, sel, list.find((x) => x.alias === sel)?.name || sel, (ef.dataset.e ?? ef.dataset.apply) || null, cur); }
    if (e.target.closest("#mpOther")) { close(); return s ? switchProfile(s) : pickProfile(draftPick, undefined, { all: true }); }
  });
  bg.querySelector(".mp-it.on, .mp-it")?.focus();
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
  try {
    const d = s.status === "stopped"
      ? await api("/api/restart", { w: s.id, profile: s.profile || "claude", keep: true, ...(alias ? { model: alias } : {}) })
      : await api("/api/model", { w: s.id, name: alias, ...(effort ? { effort } : {}), ...(force ? { force } : {}) });
    await refresh(); await openSession(d.id);
    OB?.take(d);
    toast(d.warn || (d.continued ? `«${shown}» — прерванный ответ продолжу этой моделью`
      : `«${shown}»${effort && effort !== "auto" ? " · усилия: " + label : ""} — только для этого чата`), d.warn ? 9000 : 4500);
  } catch (e) { forceAsk(e, () => apply(s, alias, name, effort, cur, true)); }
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
