// «Простой режим» (docs/SIMPLE-MODE.md): экран одного разговора с агентом — вынесен из index.html (потолок размера ядра, T752).
// Тела — без изменений; общие имена ядра (`$`, `T`, `SIM`, `meta`, `api`, `sheet`…) берутся из глобальной области страницы.
// Грузится сразу при старте (preload в index.html) и обязательно до показа простого экрана (start/switchMode ждут part("simple")).
function simpleHide() {
  if (!SIM.on) return;
  SIM.on = false; $("simple").hidden = true; document.body.classList.remove("simple-on");
  clearInterval(SIM.timer); SIM.timer = null;
}
function sPaint() {                                   // постоянные строки экрана — из словаря
  $("sHelp").innerHTML = ic("help") + `<span>${esc(T("s.help"))}</span>`; $("sHelp").setAttribute("aria-label", T("s.help.aria"));
  $("sTasks").innerHTML = $("sTasks").innerHTML || ic("tasks"); $("sSet").innerHTML = ic("settings"); $("sSet").setAttribute("aria-label", T("s.settings"));
  const sStop = $("sAct").querySelector("[data-stopturn]");
  sStop.innerHTML = ic("stop", "s16") + `<span class="lbl">${esc(T("s.stop.label"))}</span>`; sStop.setAttribute("aria-label", T("s.stop")); sStop.title = T("s.stop.title");
  $("sSend").innerHTML = ic("send"); $("sSend").setAttribute("aria-label", T("s.send"));
  $("sMic").innerHTML = ic("mic"); $("sMic").setAttribute("aria-label", T("mic.hold")); $("sMic").title = T("mic.hold");
  $("sInput").placeholder = T("s.placeholder"); $("sInput").setAttribute("aria-label", T("s.placeholder"));
  $("sAgents").setAttribute("aria-label", T("s.agents"));
  $("sDemo").hidden = !DEMO; $("sDemo").textContent = DEMO ? T("s.demo") : "";
  const viewer = meta?.role === "viewer"; $("sComp").hidden = viewer; $("sView").hidden = !viewer; $("sView").textContent = T("s.viewonly");
  sHead();
}
// Имя агента: название модуля, из которого создано пространство (по-русски), иначе «Агент 2» — без имён папок.
const sPj = () => SIM.projects.length > 0;              // простой режим по проектам: проект → чаты
const sProjOf = (s) => SIM.projects.find((p) => p.id === s?.project);
function sName(s) {
  if (sPj() && s?.project) return s.title || T("pj.new");
  const i = SIM.list.indexOf(s), base = LANG === "ru" && s.agent ? s.agent : T("s.agent.n", { n: i + 1 });
  return LANG === "ru" && s.agent && SIM.list.filter((x) => x.agent === s.agent).length > 1 ? base + " " + (i + 1) : base;
}
const sDot = (x) => (x.status === "dialog" ? '<i class="sdot s-approval"></i>' : x.status === "busy" ? '<i class="sdot s-running"></i>' : "");
const sChip = (on, attrs, label, extra = "") => `<button class="scn-opt${on ? " on" : ""}" type="button" ${attrs}${on ? ' aria-pressed="true"' : ""}>${extra}${esc(label)}</button>`;
function sHead() {
  const s = SIM.list.find((x) => x.id === SIM.w);
  const pj = sPj() ? sProjOf(s) : null;
  $("sWho").innerHTML = `${ic("chat")}<span class="n"><b>${esc(s ? sName(s) : T(sPj() ? "pj.sheet" : "s.agents"))}</b><small>${pj ? `<span class="pjn">${esc(pj.name)}</span><span class="sep"> · </span>` : ""}<span class="stt">${s ? `<span class="sdot ${netBad ? "s-idle s-sleep" : ST[s.status in ST ? s.status : "idle"].cls}"></span>` : ""}${esc(s ? T(netBad ? "s.status.offline" : "s.status." + (s.status in ST ? s.status : "idle")) + (s.owner_here ? " · " + T("s.owner_here") : "") : "")}</span></small></span>${SIM.list.length > 1 || canNew() || sPj() ? ic("chevron", "s16") : ""}`;
  $("sWho").setAttribute("aria-label", T(sPj() ? "pj.sheet" : "s.agents"));
  const shown = SIM.list.filter((x) => (sSecOk(x) || x.id === SIM.w) && (!pj || x.project === pj.id));   // чипы — чаты этого проекта
  $("sAgents").hidden = shown.length < 2 && !SIM.sec;
  $("sAgents").innerHTML = $("sAgents").hidden ? "" : shown.map((x) => sChip(x.id === SIM.w, `data-w="${esc(x.id)}"`, sName(x), sDot(x))).join("");
  sSecs();
  $("sAgents").querySelector(".on")?.scrollIntoView({ block: "nearest", inline: "nearest" });
}
// Разделы над чатом: фильтр агентов по модулю (поле sections; без него — во всех) и примеры просьб раздела.
const sSecOk = (x) => !SIM.sec || !x.sections?.length || x.sections.includes(SIM.sec);
function sSecs() {
  const on = !!UI && cap("four_tabs") && UI.sections.length > 0, box = $("sSecs");
  box.hidden = !on;
  if (!on) { SIM.sec = null; $("sTips").hidden = true; return; }
  if (SIM.sec && !UI.sections.includes(SIM.sec)) SIM.sec = null;
  box.setAttribute("aria-label", T("sec.title"));
  const html = UI.sections.map((id) => sChip(SIM.sec === id, `data-sec="${id}"`, T("sec." + id))).join("");
  if (box.innerHTML !== html) box.innerHTML = html;
  const tips = $("sTips"); tips.hidden = !SIM.sec;
  tips.innerHTML = SIM.sec ? `<p class="note">${esc(T("sec.tips"))}</p><div class="scn-opts">${[1, 2, 3].map((n) => sChip(false, `data-tip="sec.${SIM.sec}.p${n}"`, T(`sec.${SIM.sec}.p${n}`))).join("")}</div>` : "";
}
// «Ждут вашего Да» в полном режиме (20.12: «Да» на черновик было некуда нажать) — блок на любом экране, js/drafts.js.
const FY = { drf: null };
async function fullYesLoad(force) {
  if (SIM.on || FOCUS || document.hidden || !meta || meta.role === "viewer" || !(meta.role === "owner" || meta.space)) return;
  try { FY.drf ??= await part("drafts"); await FY.drf.load(force); FY.drf.bind($("fullYes"), () => FY.drf.paint($("fullYes"), current)); } catch (e) { /* нет — нет карточек */ }
  FY.drf?.paint($("fullYes"), current);
}
// «Ждут вашего Да»: другие агенты, которые ждут решения. «Да» — только у понятных вопросов (есть пункт «Да» первого
// уровня), иначе — «Открыть»: решение принимается в разговоре, где видно подробности.
async function sYesLoad() {
  if (!FOCUS && meta?.role !== "viewer" && (meta?.role === "owner" || meta?.space)) {   // черновики коннекторов (js/drafts.js)
    try { SIM.drf ??= await part("drafts"); await SIM.drf.load(); SIM.drf.bind($("sYes"), sYes); } catch (e) { /* нет — нет карточек */ }
  }
  if (!UI || !cap("approvals_yes_no")) { SIM.yes = {}; return sYes(); }
  const wait = SIM.list.filter((x) => x.status === "dialog" && x.id !== SIM.w).slice(0, 3), next = {};
  for (const x of wait) {
    const old = SIM.yes[x.id];
    if (old && Date.now() - old.t < 6000) { next[x.id] = old; continue; }
    try { SIM.tc ??= await part("toolcard"); next[x.id] = { t: Date.now(), ask: (await api("/api/ask?w=" + encodeURIComponent(x.id))).ask }; } catch (e) { if (old) next[x.id] = old; }
  }
  SIM.yes = next; sYes();
}
function sYes() {
  const box = $("sYes"), rows = SIM.list.filter((x) => SIM.yes[x.id] && x.status === "dialog" && x.id !== SIM.w);
  const viewer = meta?.role === "viewer", drf = SIM.drf?.cards() || "", back = SIM.drf?.restore?.() || "", nd = drf ? (drf.match(/data-drf=/g) || []).length : 0;
  const drs = SIM.drf?.status?.() || "";       // итоги после «Да» (пилот, Н2–Н4) — не в счётчике вопросов
  const html = (rows.length || nd || back ? (rows.length || nd ? `<p class="s-lbl">${esc(T("yes.title", { n: rows.length + nd }))}</p>` : "") + drf + back + rows.map((x) => {
    const a = SIM.yes[x.id].ask, yes = a?.known && a.options.find((o) => o.key === "yes" && o.level !== 2);
    const what = a ? SIM.tc.askCard(a) : "", go = `${yes && !viewer ? `<button class="scn-opt yes" type="button" data-yes="${esc(x.id)}">${esc(sLab(yes))}</button>` : ""}<button class="scn-opt" type="button" data-w="${esc(x.id)}">${esc(T("yes.open"))}</button>`;
    return `<div class="s-yc${what ? " drf" : ""}" data-askw="${esc(x.id)}">${ic("warn")}<div class="t"><b>${esc(sName(x))}</b><small>${esc(a ? a["title_" + LANG] || a.title_ru : T("yes.wait"))}</small>${what}</div>${what ? `<div class="scn-opts">${go}</div>` : go}</div>`;
  }).join("") : "") + drs;
  box.hidden = !html;
  if (box.innerHTML !== html) box.innerHTML = html;
}
async function sYesGo(w, btn) {
  const a = SIM.yes[w]?.ask, o = a?.options.find((x) => x.key === "yes" && x.level !== 2);
  if (!o?.send?.n) return sPick(w);
  haptic("impactOccurred", "medium"); btn.disabled = true; btn.textContent = T("s.sending");
  try { await SIM.tc.send(w, a, o); toast(T("s.sent")); setTimeout(sTick, 600); }
  catch (e) { toast(SIM.tc.failed(e), 3500); }
  delete SIM.yes[w]; sYes();
}
async function sLoad(first) {
  // «Проекты» (задача 49): чаты — внутри проектов; у пространства пока по-старому — агенты
  let d; try { d = await api(meta?.projects_ui ? "/api/projects" : "/api/sessions"); } catch (e) { return; }
  SIM.projects = (d.projects || []).filter((x) => !x.archived);
  costInfo = d.cost || costInfo;                       // запас пространства (cost.budget) — в «Агенты»
  if (d.tasks && JSON.stringify(d.tasks) !== JSON.stringify(tasksInfo)) { tasksInfo = d.tasks; tasksTop(); }   // счётчик на «Задачи» простого режима (T467)
  checkBuild(d);
  sessions = (d.sessions || []).map(named); MOVING = d.moving || []; OB?.reseat();
  SIM.list = sessions.filter((x) => x.status !== "stopped" || (x.chat && !x.space));   // остановленный чат — тоже чат: читается, просыпается от сообщения
  if (!SIM.list.some((x) => x.id === SIM.w)) {
    const to = OB?.follow(1); if (to === "wait") return;
    const want = to || (DEMO && (params.get("open") || "@2")) || store("s:last");
    const pick = SIM.list.find((x) => x.id === want) || SIM.list.find((x) => x.active) || SIM.list.find((x) => x.status === "dialog") || SIM.list[0];
    SIM.w = pick?.id || null; SIM.hist = []; SIM.rev = ""; SIM.ask = null; SIM.act = null; first = true;
  }
  sHead(); sYesLoad();
  if (first) { sRender(true); await sHist(true); }
}
function sPick(w) {
  if (w === SIM.w) return;
  haptic("selectionChanged");
  for (const p of SIM.pending) if (p.hold) {         // ушли в другой чат, а реплика ждала конца хода — отправляем, а не теряем (T373)
    clearInterval(p.timer); p.hold = 0; sDeliver(p, p.w || SIM.w, p.text, $("sInput"));
  }
  OB?.syncNow();                                    // набранное в этом чате — на диск до перехода (иначе оно уйдёт в поле нового)
  SIM.w = w; store("s:last", w); SIM.hist = []; SIM.rev = ""; SIM.more = false; SIM.ask = null; SIM.act = null; SIM.open2 = false; SIM.pending = [];
  OB?.syncNow();                                    // поле нового чата — с его черновиком сразу, без окна до тика
  sHead(); sRender(); sAsk(); sAct(); sHist(true); setTimeout(sTick, 50);
}
const sAtEnd = () => { const b = $("sScroll"); return b.scrollHeight - b.clientHeight - b.scrollTop < 80; };
const sBottom = (card) => requestAnimationFrame(() => { const s = $("sScroll");   // карточка выше экрана — с её начала
    s.scrollTop = card?.offsetHeight > s.clientHeight ? s.scrollTop + card.getBoundingClientRect().top - s.getBoundingClientRect().top : s.scrollHeight; });
async function sHist(toBottom) {
  const w = SIM.w; if (!w) return sRender();
  try {
    const d = await api(`/api/history?w=${encodeURIComponent(w)}${SIM.rev ? "&rev=" + encodeURIComponent(SIM.rev) : ""}`);
    if (w !== SIM.w || d.same) return;
    SIM.got = w;                                       // ответ пришёл — пустая лента значит «сообщений нет», не «грузится»
    const end = sAtEnd(), items = d.items || [], first = items[0]?.i ?? Infinity;
    const same = SIM.rev && journalOf(SIM.rev) === journalOf(d.rev);   // тот же разговор — ранние сообщения не теряем
    SIM.hist = same ? [...SIM.hist.filter((m) => m.i < first), ...items] : items;
    if (!same || !SIM.hist.some((m) => m.i < first)) SIM.more = !!d.more;
    SIM.rev = d.rev || "";
    const norm = (t) => t.replace(/\s+/g, " ").trim();
    SIM.pending = OB?.notSeen(SIM.pending, SIM.hist, (a, b) => norm(a) === norm(b)) ?? SIM.pending;
    sRender(toBottom || end);
  } catch (e) { /* связь моргнула — следующий опрос */ }
}
async function sOlder(btn) {
  const w = SIM.w, first = SIM.hist[0]?.i; if (first == null) return;
  await busy(btn, T("s.loading"), async () => {
    try { const d = await api(`/api/history?w=${encodeURIComponent(w)}&before=${first}`); if (w !== SIM.w) return; SIM.hist = [...(d.items || []), ...SIM.hist]; SIM.more = !!d.more; sRender(); }
    catch (e) { toast(T("s.fail")); }
  });
}
function sMsg(m) {
  const k = m.i != null ? ` data-i="${m.i}"` : "";
  if (m.role === "note") return sysLine(m);
  if (m.role === "user") return `<div class="msg me"${k}><div class="bubble">${fileTxt(m.text)}</div><div class="macts">${mMoreBtn()}${mCopyBtn()}</div></div>`;
  if (m.human) return `<div class="msg ai"${k}><div class="s-err">${ic("warn")}<span>${esc(m.human[LANG] || m.human.ru)}</span></div></div>`;
  return `<div class="msg ai"${k}><div class="bubble md">${md(m.text)}</div><div class="macts">${sSayBtn(m)}${mMoreBtn()}${mCopyBtn()}</div></div>`;
}
const sSayBtn = (m) => (m.i != null && (meta?.voices?.length || prov?.keys?.elevenlabs || DEMO) ? `<button type="button" class="btn quiet" data-ssay="${m.i}" style="min-height:44px">${ic("vol", "s16")}${esc(LT("say.msg", "Прослушать"))}</button>` : "");
// «Прослушать» в простом режиме: тот же плеер, что в полном; ответы берём из простой переписки (UX-обзор T326)
$("sFeed").addEventListener("click", (e) => {
  const b = e.target.closest("[data-ssay]"); if (!b) return;
  current = SIM.w; hist = SIM.hist || []; say(true, b, +b.dataset.ssay);
});
function tgOffer() {                              // гостю — один раз: «ответы в телефон?» (js/invite.js)
  if (isGuest() && !store("tgOffer") && !document.querySelector(".tg-offer")) part("invite").then((m) => m.tgOffer()).catch(() => {});
}
function sRender(toBottom) {
  const box = $("sFeed");
  if (SIM.hist?.some?.((m) => m.role === "assistant")) tgOffer();
  if (!SIM.w) {
    const sp = meta?.space;
    box.innerHTML = `<div class="s-empty"><p>${esc(T(sp ? "ss.none.trash" : canNew() ? "s.none" : "s.none.viewer"))}</p><div class="scn-opts">${canNew() ? sChip(true, 'data-snew="1"', T("s.new"), ic("plus")) : ""}${sp ? sChip(false, 'data-ssclosed="1"', T("ss.trash"), ic("trash")) : ""}</div></div>`;
    return sAct();
  }
  const had = !!box.querySelector(".msg[data-i]"), wasPending = !!box.querySelector(".msg[data-key^='sp:']");
  box.querySelectorAll(".msg.enter").forEach((el) => el.classList.remove("enter"));
  const items = SIM.hist.map(sMsg).join("") + (SIM.hist.at(-1)?.role === "assistant" && canEdit() ? `<div class="nextq" data-key="nq:${SIM.hist.at(-1).i}"></div>` : "") + SIM.pending.map((p, i) => `<div class="msg me" data-key="sp:${i}"><div class="bubble">${fileTxt(p.text)}</div>${p.hold ? sHoldHtml(p) : ""}<div class="macts">${mMoreBtn()}${mCopyBtn()}</div></div>`).join("");
  const fresh = morph(box, (SIM.more ? `<button class="btn quiet sm" type="button" data-solder="1">${esc(T("s.older"))}</button>` : "")
    + (items || (SIM.got === SIM.w ? `<div class="s-empty"><p>${esc(T("s.empty"))}</p></div>` : skelMsgs())));
  const first = !items && SIM.got === SIM.w;          // пустой чат — «Что поручим сегодня?» (js/firstscreen.js, 26.11)
  $("sFirst").hidden = !(first && SIM.fs);
  if (first && SIM.fs === undefined) { SIM.fs = null; part("firstscreen").then((m) => { SIM.fs = m.allowed(meta?.role, DEMO); if (SIM.fs) m.fill($("sFirst"), LANG); sRender(); if (SIM.fs) $("sScroll").scrollTop = 0; }).catch(() => { SIM.fs = false; }); }
  if (had) fresh.forEach((el) => el.classList.contains("msg") && !el.classList.contains("mupd") && !(wasPending && el.classList.contains("me") && el.dataset.i) && el.classList.add("enter"));
  fresh.forEach((el) => el.querySelectorAll(".bubble, .log pre").forEach(linkify));   // дообработка — только новых
  fresh.forEach((el) => el.querySelectorAll("table").forEach((t) => { const w = document.createElement("div"); w.className = "tbl"; t.replaceWith(w); w.append(t); }));
  fresh.forEach(codeCopy); nextQ(box, SIM.hist.at(-1));
  sAct();
  if (toBottom && !params.has("noscroll")) sBottom();
}
// Строка статуса: фаза и инструмент → общие слова из словаря («Читает документ», «Выполняет действие»), без имён.
function sKey(st) {
  if (st.key) return st.key;
  if (st.phase === "working") return "status." + (String(st.tool || "").startsWith("mcp__") ? "service" : SIMPLE_TOOL[st.tool] || "works");
  return "status." + (SIMPLE_PH.includes(st.phase) ? st.phase : "idle");
}
function sDur(sec) { sec = Math.max(0, Math.floor(sec)); return sec < 60 ? T("status.sec", { n: sec }) : T("status.min", { m: Math.floor(sec / 60), s: sec % 60 }); }
function sAct() {
  const row = $("sAct"), st = SIM.on && SIM.w ? SIM.act : null, now = Date.now() / 1000 + SIM.skew;
  const fresh = st && st.phase && st.phase !== "idle" && !(st.phase === "done" && now - (st.since || 0) > 600);
  const cls = "act " + (fresh ? ACT_CLS[st.phase] || "" : "off");
  if (row.className !== cls) row.className = cls;
  const t = fresh ? T(sKey(st), st.args) : "", tt = row.querySelector(".t");
  if (tt.textContent !== t) tt.textContent = t;
  const stop = row.querySelector("[data-stopturn]"), run = !!fresh && ACT_RUN.includes(st.phase) && meta?.role !== "viewer";
  if (stop.hidden === run) stop.hidden = !run;       // «Остановить» в строке хода — пока ход идёт
  const sb = $("sSend"); if (sb.hasAttribute("data-add") !== run) {           // «Отправить» → «Добавить», пока ход идёт
    sb.toggleAttribute("data-add", run); sb.setAttribute("aria-label", T(run ? "s.add" : "s.send")); sb.title = run ? T("s.add.title") : "";
    $("sInput").placeholder = T(run ? "s.placeholder.add" : "s.placeholder");   // подпись очереди и в простом режиме (T567)
  }
  const live = fresh && !ACT_OVER.includes(st.phase) && st.since, v = live ? sDur(now - st.since) : "";
  const tm = row.querySelector(".tm"); if (tm.textContent !== v) tm.textContent = v;
}
async function sTick() {
  if (!SIM.on || document.hidden || SIM.busy) return;
  SIM.busy = true;
  try {
    if (SIM.tick++ % 2 === 0) await sLoad();
    const w = SIM.w; if (!w) return;
    const d = await api("/api/activity?w=" + encodeURIComponent(w));
    if (w !== SIM.w) return;
    SIM.skew = d.now ? d.now - Date.now() / 1000 : 0; SIM.act = d; sAct();
    if (d.rev && d.rev !== SIM.rev) await sHist();
    if (SIM.list.find((x) => x.id === w)?.status === "dialog" || d.phase === "waiting") {
      SIM.tc ??= await part("toolcard");
      const a = await api("/api/ask?w=" + encodeURIComponent(w));
      if (w === SIM.w) { SIM.ask = a.ask || null; sAsk(); }
    } else if (SIM.ask) { SIM.ask = null; sAsk(); }
  } catch (e) { /* нет связи — попробуем через 1,5 с */ }
  finally { SIM.busy = false; }
}
// Вопрос агента: заголовок и чипы первого уровня; опасные пункты («больше не спрашивать») — вторым уровнем с пояснением.
const sLab = (o) => o["label_" + LANG] || o.label_ru;
function sAsk() {
  const box = $("sAsk"), a = SIM.on && SIM.w ? SIM.ask : null;
  if (!a) { if (box.innerHTML) box.innerHTML = ""; box.dataset.sig = ""; return; }
  const key = [a.sig, a.rev, a.size, LANG, SIM.open2].join("|");
  if (box.dataset.sig === key) return;              // тот же вопрос — не перерисовываем (кнопка под пальцем на месте)
  box.dataset.sig = key;
  const viewer = meta?.role === "viewer", all = a.options.map((o, i) => [o, i]).filter(([o], _, x) => !o.send.show || !x[1] || !SIM.tc.askSize(a));   // то же окно открывает «Прочитать полностью»
  const one = all.filter(([o]) => o.level !== 2), two = all.filter(([o]) => o.level === 2);
  const seen = a.kind === "question" || (!!SIM.tc.askBody(a) && !SIM.tc.askSize(a));
  const chip = ([o, i]) => `<button class="scn-opt${(seen ? ["yes", "allow", "yes-proceed", "trust-yes", "adddir-yes"].includes(o.key) : !!o.send.show) ? " yes" : ""}" type="button" data-sopt="${i}"${o.on === undefined ? "" : ` role="checkbox" aria-checked="${o.on}"`}${viewer && !o.send.show ? " disabled" : ""}>${o.on ? "✓ " : ""}${esc(sLab(o))}</button>`;
  const row = ([o, i]) => `<div class="s-opt2">${chip([o, i])}<p>${esc(o["note_" + LANG] || "")}</p></div>`;
  const list = a.kind === "question" && one.some(([o]) => o.raw && o.note_ru);   // пояснения к вариантам — рядом с каждым
  box.innerHTML = `<div class="s-ask" role="group" aria-label="${esc(a["title_" + LANG] || a.title_ru)}"><p class="q">${ic("warn")}<span>${a.header ? `<b>${esc(a.header)}.</b> ` : ""}${esc(a["title_" + LANG] || a.title_ru)}</span></p>
    ${SIM.tc.askCard(a)}${a.said ? `<p class="s-said">${esc(a.said)}</p>` : ""}
    <div class="${list ? "s-lst" : "scn-opts"}">${one.map(list ? row : chip).join("")}${two.length && !viewer ? `<button class="scn-opt s-more" type="button" data-smore="1" aria-expanded="${SIM.open2}">${esc(T(SIM.open2 ? "s.less" : "s.more"))}</button>` : ""}</div>
    ${two.length && SIM.open2 ? `<div class="s-two"><p class="note">${esc(T("s.more.note"))}</p>${two.map(row).join("")}</div>` : ""}
    ${viewer ? `<p class="note">${esc(T("s.viewonly"))}</p>` : ""}</div>`;
  if (SIM.open2) requestAnimationFrame(() => box.querySelector(".s-two")?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
  else sBottom(box.firstElementChild);
}
async function sChoose(o, btn) {
  if (!o) return;
  if (o.send.show) return sDetails();
  haptic("impactOccurred", "medium");
  const w = SIM.w, box = $("sAsk");
  box.querySelectorAll("button").forEach((x) => (x.disabled = true)); btn.textContent = T("s.sending");
  try {
    await SIM.tc.send(w, SIM.ask, o);
    if (o.on !== undefined) { o.on = !o.on; box.dataset.sig = ""; sAsk(); return void setTimeout(sTick, 600); }   // отметка — вопрос ещё открыт
    SIM.ask = null; SIM.open2 = false; sAsk();
    if (o.send.compose) { $("sInput").focus(); toast(T("s.compose"), 3500); } else toast(T("s.sent"));
    setTimeout(sTick, 600);
  } catch (e) { toast(SIM.tc.failed(e), 3500); box.dataset.sig = ""; sAsk(); setTimeout(sTick, 300); }
}
function failText(e, fallback) {
  const raw = String(e?.wake || e?.message || "").trim();
  return !raw || /failed to fetch|networkerror|load failed|\b\d{3}$/i.test(raw) ? fallback : raw;
}
function clearSendError() { document.querySelectorAll(".send-err").forEach((n) => n.remove()); }
function sendError(...a) { return part("cards").then((m) => m.sendError(...a)); }
async function sSend() {
  if (micSendNow(MIC_SIMPLE)) return;               // Enter во время записи — «Стоп и отправить» (#208)
  const t = $("sInput"), text = t.value.trim(), w = SIM.w;   // чат — тот, где писали: пока он просыпается, могут открыть другой
  if (!text || !w) return;
  clearSendError();
  if (SIM.ask) return sNudge();                     // текст остаётся в поле, варианты подсвечены (22.11)
  t.value = ""; sGrow();
  return sQueue(w, text);
}
// Реплика в очередь: ход идёт — ждёт его конца в карточке («Отменить»/«Изменить»), иначе уходит сразу. Через неё же идут
// файлы скрепкой (js/sattach.js): они больше не обходят ожидание (T365).
function sQueue(w, text) {
  const t = $("sInput");
  const p = { text, id: msgId(), w, after: lastNo(SIM.hist, SIM.got === SIM.w) }; SIM.pending.push(p); sRender(true);
  OB?.persist();                                    // очередь простого режима — на диск сразу (T373)
  if (sTurnRunning()) {                              // ход идёт: сообщение «добавляется»; 4 с на «Отменить» или «Изменить»
    p.hold = Date.now(); sRender(true);                // ждёт конца хода, без таймера; «Отменить» и «Изменить» — всё это время (T346)
    p.timer = setInterval(() => {
      if (!p.hold || !SIM.pending.includes(p)) return clearInterval(p.timer);
      if (sTurnRunning()) return;
      clearInterval(p.timer); p.hold = 0; sRender(true); sDeliver(p, w, text, t);
    }, HOLD_POLL_MS);
    return;
  }
  return sDeliver(p, w, text, t);
}
function sTurnRunning() { const st = SIM.on && SIM.w ? SIM.act : null; return !!st && ACT_RUN.includes(st.phase) && meta?.role !== "viewer"; }
const sHoldHtml = (p) => `<div class="state wait">${esc(T("s.hold"))}
  <button class="link" type="button" data-sholdcancel="${esc(p?.id || "")}">${esc(T("s.hold.cancel"))}</button> <button class="link" type="button" data-sholdedit="${esc(p?.id || "")}">${esc(T("s.hold.edit"))}</button></div>`;
function sHoldBack(edit, id, again) {                       // текст вернулся в поле, ничего не ушло; «Отменить» — именно эта реплика (T365)
  const p = again || SIM.pending.find((x) => x.hold && (!id || x.id === id)); if (!p) return;
  clearInterval(p.timer); p.hold = 0; SIM.pending = SIM.pending.filter((x) => x !== p); OB?.persist();
  if (!edit && $("sInput").value.trim()) {            // T650: есть черновик — «Отменить» убирает реплику, поле не трогаем; вернуть — на плашке
    sRender();
    return undoBar(T("hold.removed"), () => { sHoldBack(true, "", p); }, () => {}, 15000);
  }
  if (p.w && p.w !== SIM.w && OB?.giveBack) { OB.giveBack(p.w, p.text); sRender(); return toast(T("hold.returned"), 3500); }   // плашка пережила уход в другой чат: текст — в черновик своего чата
  const t = $("sInput"); t.value = t.value.trim() ? p.text + "\n\n" + t.value : p.text; sGrow(); sRender(); t.focus();
  if (edit) t.setSelectionRange(t.value.length, t.value.length);
}
async function sDeliver(p, w, text, t) {
  try {
    if (sessions.find((x) => x.id === w)?.status === "stopped" && !await wakeChat(w)) throw { wake: WAKE_ERR.get(w) };
    await api("/api/send", { w, text, id: p.id });
    if (w === SIM.w) { SIM.act = { phase: "sent", since: Date.now() / 1000 + SIM.skew }; sAct(); setTimeout(sTick, 800); }
  } catch (e) { SIM.pending = SIM.pending.filter((x) => x !== p); if (OB) OB.giveBack(w, text); else t.value = text; sGrow(); sRender(); if (e.code === "question") { sTick(); return toast(T("s.answer.wait"), 4000); } sendError(e, () => (w === SIM.w ? sSend() : sQueue(w, text)), true); }
}
function sNudge() {
  const c = $("sAsk").querySelector(".s-ask"); if (!c) return toast(T("s.answer.wait"), 3500);
  if (!c.querySelector(".s-nudge")) c.insertAdjacentHTML("beforeend", `<p class="s-nudge" role="status">${esc(T("s.answer.wait"))}</p>`);
  c.classList.remove("nudge"); void c.offsetWidth; c.classList.add("nudge"); haptic("notificationOccurred", "warning");
  c.scrollIntoView({ block: "nearest", behavior: "smooth" });
}
const sEmpty = () => $("sSend").classList.toggle("is-empty", !$("sInput").value.trim());   // пустое поле — «Отправить» тонкой рамкой
function sGrow() { fitLines($("sInput")); sEmpty(); }
$("sInput").addEventListener("input", sGrow);
sEmpty();                                                // кнопка «Отправить» с первого кадра — по состоянию поля
onEnter($("sInput"), () => sSend(), sGrow);              // те же правила Enter, что в полном режиме
$("simple").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b || b.disabled) return;
  if ("stopturn" in b.dataset) return stopTurn(SIM.w);
  if ("sholdcancel" in b.dataset || "sholdedit" in b.dataset) return sHoldBack("sholdedit" in b.dataset, b.dataset.sholdcancel || b.dataset.sholdedit);
  if (b.dataset.sopt) return sChoose(SIM.ask?.options[+b.dataset.sopt], b);
  if ("askread" in b.dataset) return sRead(b.closest("[data-askw]")?.dataset.askw || SIM.w);
  if (b.dataset.smore) { SIM.open2 = !SIM.open2; haptic("selectionChanged"); return sAsk(); }
  if (b.dataset.w) return sPick(b.dataset.w);
  if (b.dataset.yes) return sYesGo(b.dataset.yes, b);
  if (b.dataset.sec) { SIM.sec = SIM.sec === b.dataset.sec ? null : b.dataset.sec; haptic("selectionChanged"); return sHead(); }
  if (b.dataset.tip) { const t = $("sInput"); t.value = T(b.dataset.tip); sGrow(); t.focus(); return; }
  if (b.dataset.snew) return sNewAgent();
  if (b.dataset.ssclosed) return ssClosed();
  if (b.dataset.solder) return sOlder(b);
  if (b.id === "sWho") return sAgents();
  if (b.id === "sSet") return sSettings();
  if (b.id === "sHelp") { haptic("selectionChanged"); return openHelp(); }
  if (b.id === "sSend") return sSend();
});
// Листы простого режима: заголовок, тело, «Закрыть»; у каждого — свой экран в карте помощника (hv).
function sSheet(help, title, html, onClick, closeLabel) {
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv(help);
  bg.innerHTML = `<div class="sheet s-sheet" role="dialog" aria-label="${esc(title)}"><h3>${esc(title)}</h3><div class="s-body">${html}</div>
    <button class="cancel" type="button" data-close>${esc(closeLabel || T("s.close"))}</button></div>`;
  bg.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (e.target === bg || b?.hasAttribute("data-close")) return bg.remove();
    if (b && !b.disabled && onClick) onClick(b, bg);
  });
  document.body.append(bg);
  return bg;
}
// Вся просьба и решение — в окне (js/toolcard.js): из чата, из «Подробностей» и из списка «Ждут вашего Да».
function sRead(w) {
  const own = w === SIM.w, x = SIM.list.find((y) => y.id === w);
  return SIM.tc?.askRead(w, { ask: own ? SIM.ask : SIM.yes[w]?.ask, name: own || !x ? "" : sName(x),
    done: () => { if (own) { SIM.ask = null; SIM.open2 = false; sAsk(); } else { delete SIM.yes[w]; sYes(); } setTimeout(sTick, 600); },
    write: () => { if (!own) sPick(w); $("sInput").focus(); toast(T("s.compose"), 3500); } });
}
const sDetails = () => SIM.ask && sRead(SIM.w);
function sAgents() {
  if (sPj()) return sProjects();
  const rows = SIM.list.map((x) => sChip(x.id === SIM.w, `data-w="${esc(x.id)}"`, sName(x), sDot(x))).join("");
  sSheet(hv("simple.agents"), T("s.agents"), `<p class="note">${esc(T("s.agents.hint"))}</p>${rows ? `<div class="scn-opts">${rows}</div>` : ""}
    ${canNew() ? `<div class="scn-opts">${sChip(false, 'data-snew="1"', T("s.new"), ic("plus"))}</div>` : ""}
    ${meta?.space && costInfo?.budget ? `<p class="note">${esc(costInfo.budget.text)}</p>` : ""}
    ${meta?.space ? `<div class="scn-opts">${SIM.w ? sChip(false, 'data-ssclose="1"', T("ss.close.item"), ic("power")) : ""}${sChip(false, 'data-ssclosed="1"', T("ss.trash"), ic("trash"))}${SIM.w ? sChip(false, 'data-sffiles="1"', T("sf.title"), ic("file")) : ""}</div>
      <div class="scn-opts">${sChip(false, 'data-sos="1"', T("s.sos"), ic("bell"))}</div>` : ""}`,
    (b, bg) => {
      if (b.dataset.w) { bg.remove(); sPick(b.dataset.w); } else if (b.dataset.snew) { bg.remove(); sNewAgent(); } else if (b.dataset.sos) { bg.remove(); callHelp(SIM.w); }
      else if (b.dataset.ssclose) { const x = SIM.list.find((y) => y.id === SIM.w); if (x) { bg.remove(); ssClose({ id: x.id, name: sName(x), space: x.space }); } }
      else if (b.dataset.ssclosed) { bg.remove(); ssClosed(); }
      else if (b.dataset.sffiles) { bg.remove(); sfFiles(SIM.w); }
    });
}
async function sReply() {                             // только по нажатию: одна строка агенту — отвечать на выбранном языке
  if (!SIM.w) return;
  try { await api("/api/send", { w: SIM.w, text: T("set.answers.msg"), id: msgId() }); toast(T("s.reply.ok"), 3000); setTimeout(sTick, 800); }
  catch (e) { toast(T("s.fail.send"), 4000); }
}
// Демо простого режима: переписка с агентом автомоек — на выбранном языке, без английских слов в русской.
function simpleDemoText() {
  return LANG === "en"
    ? { ask: "Send me the morning numbers for all car washes", reply: "Good morning! Yesterday: revenue 128,400 — 7% above plan. 412 cars, average check 312.\n\n| Car wash | Revenue | Plan |\n|---|---|---|\n| Central | 54,200 | 103% |\n| North | 41,900 | 112% |\n| River | 32,300 | 98% |\n\nShall I prepare a short report for the team?",
        ask2: "Yes, and check last week's reviews", answer: "This is a **demo reply**. In the real panel the agent's answer from your workspace will appear here." }
    : { ask: "Пришли утренние цифры по всем мойкам", reply: "Доброе утро! Вчера выручка 128 400 ₽ — на 7 % выше плана. Машин 412, средний чек 312 ₽.\n\n| Мойка | Выручка | План |\n|---|---|---|\n| Центральная | 54 200 ₽ | 103 % |\n| Северная | 41 900 ₽ | 112 % |\n| Речная | 32 300 ₽ | 98 % |\n\nПодготовить короткий отчёт для команды?",
        ask2: "Да, и проверь отзывы за прошлую неделю", answer: "Это **демо-ответ**. В настоящей панели здесь будет ответ агента из вашего пространства." };
}
function simpleDemoHist() {
  const x = simpleDemoText();
  return [{ i: 1, role: "user", text: x.ask, ts: "2026-11-03 07:58" }, { i: 2, role: "assistant", text: x.reply, ts: "2026-11-03 08:00" },
          { i: 3, role: "user", text: x.ask2, ts: "2026-11-03 08:02" }];
}

Object.assign(window, { simpleHide, sPaint, sPj, sProjOf, sName, sDot, sChip, sHead, sSecOk, sSecs, FY, fullYesLoad, sYesLoad, sYes, sYesGo, sLoad, sPick, sAtEnd, sBottom, sHist, sOlder, sMsg, sSayBtn, tgOffer, sRender, sKey, sDur, sAct, sTick, sLab, sAsk, sChoose, failText, clearSendError, sendError, sSend, sQueue, sTurnRunning, sHoldHtml, sHoldBack, sDeliver, sNudge, sEmpty, sGrow, sSheet, sRead, sDetails, sAgents, sReply, simpleDemoText, simpleDemoHist });
