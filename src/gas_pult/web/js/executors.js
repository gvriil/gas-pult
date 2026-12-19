// «Чем работать» (Linear GAS-79, шаг 7; владелец 08.12: «на компьютере в Telegram видны только китайские поставщики…
// не вижу Antigravity, Codex и других исполнителей; раздели выбор на категории; не скрывай установленный компонент —
// покажи причину и способ восстановления; не усложняй простой режим»). Один выбор: «Авто (по политике)» сверху, ниже
// исполнитель задачи → поставщик модели → модель. Данные — единый реестр GET /api/executors (executors.py), ответ
// держим ttl секунд. Недоступное — серым с причиной; нажатие раскрывает «Как включить». Простой режим — без моделей
// и источников. Часть по требованию (#191): вместо прежнего списка pickProfile в ядре; тот же вызов go(профиль).

const STYLE = `
.sheet.xpick { width: min(480px, 100%); display: flex; flex-direction: column; overflow: hidden; }
.xpick > h3, .xpick > .xp-foot, .xpick > .cancel { flex: none; }
.xp-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0 8px 8px; }
.xp-cols { display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px; }
.xp-col { display: grid; gap: 2px; align-content: start; min-width: 0; }
.xp-h { margin: 14px 8px 4px; font-size: calc(13px * var(--fz, 1)); color: var(--text-secondary); font-weight: 600; text-transform: none; letter-spacing: 0; }
.xpick .xp-it, .xpick .xp-auto { display: flex; align-items: center; gap: 12px; min-height: 52px; margin: 0; width: 100%; padding: 8px 12px;
  border: 1px solid transparent; border-radius: var(--radius-sm); font-size: calc(14px * var(--fz, 1)); color: var(--text-primary); transition: background-color .12s ease, border-color .12s ease, box-shadow .12s ease; }
.xpick .xp-it > span:not(.brand-ic), .xpick .xp-auto > span:not(.brand-ic) { display: grid; flex: 1; min-width: 0; gap: 2px; }
.xpick .xp-it b, .xpick .xp-auto b { font-weight: 500; line-height: 1.3; overflow-wrap: anywhere; }
.xpick .xp-it small, .xpick .xp-auto small { font-size: calc(12.5px * var(--fz, 1)); line-height: 1.35; color: var(--text-secondary); overflow-wrap: anywhere; }
.xpick .xp-auto { border: 1px solid var(--border-subtle); margin-top: 2px; }
.xpick .xp-it.on, .xpick .xp-auto.on { background: var(--accent-soft); color: var(--text-primary); border-color: var(--accent-primary); box-shadow: inset 0 0 0 1px var(--accent-primary); }
.xpick .xp-it .i, .xpick .xp-auto .i { flex: none; color: var(--text-secondary); }
.xpick .xp-it.off { color: var(--text-secondary); }
.xpick .xp-it.off b { font-weight: 500; }
.xpick .xp-it.off > .i:first-child { opacity: .5; }
.xp-dot { width: 9px; height: 9px; border-radius: 50%; flex: none; background: var(--text-muted); box-sizing: border-box; }
.st-available .xp-dot { background: var(--status-success); }
.st-needs_auth .xp-dot, .st-limit_exhausted .xp-dot { background: var(--status-approval); }
.st-temporarily_unavailable .xp-dot, .st-connection_error .xp-dot { background: var(--status-danger); }
.st-not_connected .xp-dot, .st-blocked_by_policy .xp-dot { background: transparent; border: 1.5px solid var(--text-muted); }
.st-unknown .xp-dot { background: transparent; border: 1.5px dashed var(--text-secondary); }
.xp-how { margin: 0 6px 8px 40px; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--bg-subtle); color: var(--text-primary);
  font-size: calc(14px * var(--fz, 1)); }
.xp-how p { margin: 0 0 8px; } .xp-how p:last-child { margin-bottom: 0; }
.xp-how code { display: block; margin: 0 0 8px; padding: 6px 8px; border-radius: 6px; background: var(--bg-surface); font-size: calc(13px * var(--fz, 1)); overflow-wrap: anywhere; }
.sheet .xp-how .btn.ghost { width: auto; margin: 0; min-height: 36px; }
.xp-h.xp-g { margin-top: 8px; }
.xp-src { color: var(--text-muted); font-size: calc(12px * var(--fz, 1)); }
.xp-info { padding: 8px 10px; color: var(--text-secondary); font-size: calc(14px * var(--fz, 1)); }
.xp-foot { padding: 10px 14px 4px; background: var(--bg-surface); border-top: 1px solid var(--border-subtle); }
.xpick .xp-foot .btn { width: 100%; margin: 0; }
.xpick .xp-foot .btn:disabled { opacity: .5; cursor: default; }
.xpick .xp-it:focus-visible, .xpick .xp-auto:focus-visible { outline: 2px solid var(--border-focus); outline-offset: -2px; }
@media (hover: hover) { .xpick .xp-it:hover, .xpick .xp-auto:hover { background: var(--bg-subtle); } .xpick .xp-it.on:hover, .xpick .xp-auto.on:hover { background: var(--accent-soft); } }
@media (min-width: 900px) {
  .sheet.xpick { width: min(960px, 100%); max-height: min(88vh, 900px); }
  .xp-cols { grid-template-columns: repeat(var(--xp-n, 2), minmax(0, 1fr)); gap: 0; }
  .xp-col + .xp-col { border-left: 1px solid var(--border-subtle); padding-left: 8px; margin-left: 8px; }
}
.xp-how1 .xp-st { display: inline-flex; align-items: center; gap: 8px; margin: 0 0 8px; font-weight: 600; }
`;
if (typeof document !== "undefined" && !document.getElementById("xpCss")) {
  const s = document.createElement("style"); s.id = "xpCss"; s.textContent = STYLE; document.head.append(s);
}

// ---------- реестр: «Подключения» — один запрос на ttl секунд, окно выбора — свежий ----------
let REG = null, AT = 0, LOADING = null;
export function load(fresh) {
  if (!fresh && REG && Date.now() - AT < (REG.ttl || 30) * 1000) return Promise.resolve(REG);
  if (LOADING) return LOADING;
  LOADING = api("/api/executors").then((r) => { REG = r; AT = Date.now(); return r; }).finally(() => { LOADING = null; });
  return LOADING;
}
export const cached = () => REG;
export const reset = () => { REG = null; AT = 0; };

// ---------- подписи: из словаря (ex.*), запасной текст — от сервера ----------
const has = (k) => typeof DICT !== "undefined" && DICT[k] != null;
export const stLabel = (st) => T("ex.st." + st);
export const whyText = (x) => (has("ex.why." + x.why) ? T("ex.why." + x.why, x.vars || {}) : x.reason || "");
const actLabel = (a) => (has("ex.do." + a.do) ? T("ex.do." + a.do) : a.text || "");
const when = (t) => (t ? new Date(t * 1000).toLocaleString(LANG === "en" ? "en-GB" : "ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
const ICON = { claude: "chat", codex: "code", antigravity: "globe", pi: "term", opencode: "term", hermes: "term", nvidia: "chip" };
const ACT_IC = { key: "key", fix_key: "key", gateway: "server", pick_or: "chip", pay: "coin", topup: "coin", install: "ext", cmd: "copy",
  selftest: "refresh", login: "key", new_chat: "compose" };
const NO_BTN = ["wait", "ask_owner", "info"];          // info — что сделать, текстом самого адаптера (Antigravity)

let LG = null;
const loadLogos = () => (LG ? Promise.resolve(LG) : part("logos").then((m) => (LG = m)).catch(() => null));
const brandBadge = (x) => `<span class="brand-ic">${LG?.byId(x.id) || LG?.byName(x.title) || ic(ICON[x.id] || (x.kind === "executor" ? "term" : "chip"))}</span>`;

// «Как включить»: нативные 1–2 шага в интерфейсе без терминала; CLI-команда спрятана под «Для разработчика»
function howHtml(x, inline) {
  const a = x.action;
  const nativeCodex = x.id === "codex" && x.status === "needs_auth";
  const nativeAgy = x.id === "antigravity" && x.status !== "available";
  const btn = a && !NO_BTN.includes(a.do) && (a.url || a.cmd || !["pay", "topup", "install"].includes(a.do));
  const nativeBtn = nativeCodex
    ? `<p><button class="btn ghost sm" type="button" data-codex-login="1" style="width:auto">${ic("key")}Войти в Codex</button></p><div class="xp-cx-out"></div>`
    : nativeAgy
      ? `<p><button class="btn ghost sm" type="button" data-agy-open="1" style="width:auto">${ic("settings")}Открыть настройки Antigravity</button></p>`
      : "";
  const cli = a?.cmd ? `<details class="xp-cli"><summary>Команда для терминала</summary><code>${esc(a.cmd)}</code></details>` : "";
  return (inline ? "" : `<p>${esc(whyText(x))}</p>`) + nativeBtn
    + (!nativeCodex && !nativeAgy && btn ? `<p><button class="btn ghost sm" type="button" data-act="${esc(x.kind + ":" + x.id)}">${ic(ACT_IC[a.do] || "ext")}${esc(actLabel(a))}</button></p>` : "")
    + (a && !btn && !nativeCodex ? `<p class="note">${esc(actLabel(a))}</p>` : "")
    + cli
    + (!a && !x.usable && !nativeAgy ? `<p class="note">${esc(T("ex.noact"))}</p>` : "")
    + (dev() && x.source ? `<p class="xp-src">${esc(T("ex.src", { src: T("ex.source." + x.source), when: when(x.checked_at) }))}</p>` : "");
}

async function runCodexLogin(btn, root) {
  const out = root.querySelector(".xp-cx-out");
  btn.disabled = true;
  if (out) out.innerHTML = `<p class="note">Запрашиваю ссылку входа Codex…</p>`;
  try {
    const r = await api("/api/codex/login", {});
    if (out) {
      out.innerHTML = (r.url && typeof alr === "function" ? alr(r.url) : "")
        + (r.code ? `<p class="note">Код подтверждения: <b>${esc(r.code)}</b></p>` : "")
        + (!r.url ? `<p class="note">${esc(r.note || "Codex не выдал ссылку — попробуйте ещё раз.")}</p>` : "");
    }
  } catch (e) {
    if (out) out.innerHTML = `<p class="note">${esc(e.message)}</p>`;
  } finally {
    btn.disabled = false;
  }
}

// Действие восстановления — шаг панели или ссылка; после него человек там же, откуда пришёл (у форм — «Назад»)
function doAct(x, close) {
  const a = x.action; if (!a) return;
  if (["key", "fix_key", "gateway", "pick_or"].includes(a.do)) { close(); return profileForm(profileOf(a.target || x.id)); }
  if (a.do === "cmd") return copyText(a.cmd, T("ex.copied"));
  if (a.do === "selftest") { close(); return providersView(); }
  if (a.do === "login") { close(); show("home"); setHome("sessions"); if (typeof setupAct === "function") return setupAct("login"); return loadSetup(true); }
  if (a.url) return openUrl(a.url);
}

// Отдельный лист «Как включить» — из «Подключений» и откуда угодно: kind:id
export async function how(key) {
  await Promise.all([dictReady, loadLogos()]);
  let reg; try { reg = await load(); } catch (e) { return toast(T("ex.load.fail", { err: e.message }), 4500); }
  const [kind, id] = String(key).split(":"), x = [...reg.executors, ...reg.providers].find((y) => y.kind === kind && y.id === id);
  if (!x) return;
  const bg = sSheet("sheet.pick-model", x.title, `<div class="xp-how1"><p class="xp-st st-${esc(x.status)}"><i class="xp-dot"></i>${esc(stLabel(x.status))}</p>
    <div class="xp-how" style="margin:0">${howHtml(x)}</div></div>`, (b) => {
    if (b.dataset.codexLogin) return runCodexLogin(b, bg);
    if (b.dataset.agyOpen) { bg.remove(); return part("agy").then((m) => m.open()); }
    if (b.dataset.act) doAct(x, () => bg.remove());
  });
}

// ---------- выбор: go(профиль, модель, авто, имя модели) — как прежний pickProfile; exclude — смена у открытого чата ----------
export async function pick(go, exclude, opt) {
  await Promise.all([dictReady, loadLogos()]);
  const sw = !!exclude, s = sw ? opt?.s || cur() : null, full = dev();   // s — чат, у которого меняем (до загрузки)
  // окно выбора — всегда свежий реестр: ключ только что добавили, подписку оплатили — видно сразу
  let reg; try { reg = await load(true); } catch (e) {
    toast(T("ex.load.fail", { err: e.message }), 4500);
    return sw || opt?.all ? undefined : go("claude");                   // новая папка и модуль — как раньше, с Claude
  }
  const agentWin = !!(sw && s?.harness && s.harness !== "claude");     // окно Pi, Codex…: модель — в самой программе
  const curEx = sw ? (agentWin ? s.harness : "claude") : "";             // исполнитель открытого чата
  const execs = reg.executors || [], provs = reg.providers || [], auto = reg.auto;
  const exOf = (id) => execs.find((x) => x.id === id), prOf = (id) => provs.find((x) => x.id === id);
  if (!execs.length && !provs.length) return go("claude");               // пространство: модель задаёт его профиль
  // ноль лишних шагов (новая папка, модуль): кроме Claude выбрать нечего — сразу он; по кнопке «Другой…» — всё
  const other = [...execs, ...provs].some((x) => x.usable && x.id !== "claude");
  if (!sw && !opt?.all && !other) return go("claude");                 // вход — в самом окне Claude, как раньше
  const start = sw ? (agentWin ? s.harness : exclude) : DRAFT?.profile || projOf(DRAFT?.proj)?.profile || "claude";
  const sel = { auto: !sw && !!DRAFT?.auto && !!auto?.usable, ex: exOf(start) && start !== "claude" ? start : "claude",
    pr: prOf(start) ? start : "claude", model: !sw && DRAFT?.profile === start ? DRAFT?.model || "" : "", open: "" };
  // поставщик чата сейчас недоступен или не подтверждён (а «Авто» доступен) — сразу предлагаем «Авто»
  if (!sel.auto && sel.ex === "claude" && auto?.usable && !(sw && !agentWin && auto.provider === exclude)
      && (!prOf(sel.pr)?.usable || (prOf(sel.pr)?.status !== "available" && auto.status === "available"))) sel.auto = true;
  if (!sel.auto && !exOf(sel.ex)) sel.ex = (execs.find((x) => x.usable) || execs[0])?.id || "claude";   // Claude не открыт (lab.py)
  const title = T(sw ? (FOCUS ? "act.switch" : "ex.title.switch") : "ex.title.new");
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.pick-model");
  bg.innerHTML = `<div class="sheet xpick" role="dialog" aria-label="${esc(title)}"><h3>${esc(title)}</h3><div class="xp-body"></div>
    <div class="xp-foot"><button class="btn" type="button" data-ok></button></div>
    <button class="cancel" type="button" data-close>${esc(T("s.close"))}</button></div>`;
  document.body.append(bg);
  const body = bg.querySelector(".xp-body"), ok = bg.querySelector("[data-ok]"), close = () => bg.remove();
  const k = (x) => x.kind + ":" + x.id;
  const sub = (x, extra) => {
    const st = stLabel(x.status), w = !x.usable || full ? whyText(x) : "";
    return [st, w && w.toLowerCase() !== st.toLowerCase() ? w : "", extra].filter(Boolean).join(" · ");
  };
  // недоступное — не радиокнопка, а кнопка «Как включить» (раскрывает причину под строкой)
  const row = (x, on, extra = "") => `<button type="button" ${x.usable ? `role="radio" aria-checked="${on}"` : `aria-expanded="${sel.open === k(x)}"`} class="xp-it st-${esc(x.status)}${on ? " on" : ""}${x.usable ? "" : " off"}"
      data-k="${esc(k(x))}">${brandBadge(x)}<span><b>${esc(x.title)}</b><small>${esc(sub(x, extra))}</small></span><i class="xp-dot" title="${esc(stLabel(x.status))}" aria-hidden="true"></i></button>`
    + (sel.open === k(x) ? `<div class="xp-how" role="note">${howHtml(x, true)}</div>` : "");
  const col = (head, rows) => `<div class="xp-col" role="radiogroup" aria-label="${esc(T(head))}"><div class="xp-h">${esc(T(head))}</div>${rows}</div>`;
  const info = (t) => `<div class="xp-info">${esc(t)}</div>`;
  const autoRow = () => {
    if (!auto) return "";
    const skip = (auto.skipped || []).map((x) => x.title + " — " + stLabel(x.status).toLowerCase()).join(", ");
    const t = auto.usable ? T("ex.auto.now", { name: auto.title }) + (skip ? " · " + T("ex.auto.skip", { list: skip }) : "") : T("ex.auto.none");
    return `<button type="button" role="radio" aria-checked="${sel.auto}" class="xp-auto${sel.auto ? " on" : ""}${auto.usable ? "" : " off"}" data-k="auto">${ic("spark")}<span><b>${esc(T(FOCUS ? "ex.auto.short" : "ex.auto"))}</b><small>${esc(t)}${full && !FOCUS ? " · " + esc(T("ex.auto.note")) : ""}</small></span>${sel.auto ? ic("check") : ""}</button>`;
  };
  const exNote = (x) => (!sw ? "" : x.id === curEx ? T("ex.current") : x.usable ? "с сохранением контекста" : "");
  const prNote = (x) => (sw && !agentWin && x.id === exclude ? T("ex.current") : "");
  const modelRows = (pr) => (!pr?.usable ? info(T("ex.model.none")) : [{ id: "", name: `${T("ex.auto.short")} (${T("ex.model.default").toLowerCase()})`, role: "" }, ...pr.models || []]
    .map((m) => `<button type="button" role="radio" aria-checked="${sel.model === m.id}" class="xp-it st-available${sel.model === m.id ? " on" : ""}" data-m="${esc(m.id)}">${ic(m.id ? "chip" : "spark")}<span><b>${esc(m.name || m.id)}</b>${m.role ? `<small>${esc(T("ex.model." + m.role))}</small>` : ""}</span></button>`).join(""));
  // у исполнителя с ограничением данных (Antigravity: только открытые) — пометка адаптера видна уже при выборе
  const own = (x) => info([x?.vendor ? T("ex.provider.own", { name: x.vendor }) : T("ex.provider.cfg"), (meta?.agents || []).find((a) => a.id === x?.id)?.note].filter(Boolean).join(" · "));
  const ownModels = (x) => info((x?.models?.length ? x.models.map((m) => m.name).join(", ") + " — " : "") + T("ex.model.own"));
  const name = () => {
    const ex = exOf(sel.ex), pr = prOf(sel.pr), m = (pr?.models || []).find((x) => x.id === sel.model);
    if (sel.auto) return T("ex.auto.short") + " · " + (auto?.title || "");
    return sel.ex !== "claude" ? ex?.title || sel.ex : [pr?.title, m ? m.name : ""].filter(Boolean).join(" · ");   // исполнитель — Claude Code
  };
  const cross = () => sw && (sel.auto ? (auto?.executor || "claude") !== curEx : sel.ex !== curEx);
  const foreignClaude = sw && !agentWin && exclude === "claude" && !!s?.model
    && !/^(?:claude\b|opus\b|sonnet\b|haiku\b|fable\b|авто)/i.test(String(s.model).trim());
  const stoppedWin = sw && s?.status === "stopped";
  const can = () => {
    if (sel.auto) return !!auto?.usable && !(sw && !agentWin && auto.provider === exclude && !stoppedWin) && !(sw && agentWin && auto.executor === curEx);
    if (sel.ex !== "claude") return !!exOf(sel.ex)?.usable && !(sw && sel.ex === curEx && !stoppedWin);
    return (exOf("claude")?.usable ?? true) && !!prOf(sel.pr)?.usable
      && !(sw && !agentWin && sel.pr === exclude && !sel.model && !foreignClaude && !stoppedWin);
  };
  // группы (владелец 19.12): сначала подписки — Claude, Codex, Antigravity, потом остальное; у поставщиков — Claude, затем
  // OpenRouter и другие ключи API. Один порядок у владельца и в пространстве.
  const SUBS = ["claude", "codex", "antigravity"];
  const head = (k) => `<div class="xp-h xp-g">${esc(T(k))}</div>`;
  const grouped = (list, isSub, kSub, kOther, render) => {
    const a = list.filter(isSub), b = list.filter((x) => !isSub(x));
    return (a.length ? head(kSub) + a.map(render).join("") : "") + (b.length ? head(kOther) + b.map(render).join("") : "");
  };
  const draw = () => {
    const ex = exOf(sel.ex), claude = sel.ex === "claude";
    const cols = [col("ex.executor", grouped(execs, (x) => SUBS.includes(x.id), "ex.group.sub", "ex.group.agents",
        (x) => row(x, !sel.auto && x.id === sel.ex, exNote(x)))),
      col("ex.provider", claude ? grouped(provs, (x) => x.id === "claude", "ex.group.sub", "ex.group.api",
        (x) => row(x, !sel.auto && x.id === sel.pr, prNote(x))) : own(ex))];
    if (sw || (full && opt?.all)) cols.push(col("ex.model", sel.auto ? info(T("ex.model.auto")) : claude ? modelRows(prOf(sel.pr)) : ownModels(ex)));
    body.innerHTML = autoRow() + `<div class="xp-cols" style="--xp-n:${cols.length}">${cols.join("")}</div>`;
    ok.textContent = T("ex.pick") + ": " + name(); ok.disabled = !can();
  };
  draw();
  bg.addEventListener("click", (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) return close();
    const cx = e.target.closest("[data-codex-login]");
    if (cx) return runCodexLogin(cx, cx.closest(".xp-how") || bg);
    if (e.target.closest("[data-agy-open]")) { close(); return part("agy").then((m) => m.open()); }
    const a = e.target.closest("[data-act]");
    if (a) { const x = [...execs, ...provs].find((y) => k(y) === a.dataset.act); return x && doAct(x, close); }
    if (e.target.closest("[data-ok]")) {
      if (!can()) return;
      close();
      const extra = cross() ? { cross: true } : undefined;
      if (sel.auto) return go(auto.provider, "", true, "", extra);
      if (sel.ex !== "claude") return go(sel.ex, "", false, "", extra);
      const m = (prOf(sel.pr)?.models || []).find((x) => x.id === sel.model);
      return go(sel.pr, sel.model || "", false, m?.name || "", extra);
    }
    const m = e.target.closest("[data-m]");
    if (m) { sel.model = m.dataset.m; sel.auto = false; return draw(); }
    const b = e.target.closest("[data-k]"); if (!b) return;
    const back = () => body.querySelector(`[data-k="${CSS.escape(b.dataset.k)}"]`)?.focus();   // фокус — там же
    if (b.dataset.k === "auto") { if (auto?.usable) sel.auto = !sel.auto; draw(); return back(); }
    const x = [...execs, ...provs].find((y) => k(y) === b.dataset.k); if (!x) return;
    if (!x.usable) { sel.open = sel.open === k(x) ? "" : k(x); draw(); return back(); }   // «Как включить» — раскрыть или свернуть
    sel.auto = false; sel.open = "";
    if (x.kind === "executor") sel.ex = x.id; else { if (sel.pr !== x.id) sel.model = ""; sel.pr = x.id; sel.ex = "claude"; }
    draw(); back();
  });
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  bg.querySelector(".xp-it.on, .xp-auto.on, .xp-it")?.focus();
}
