// Мастер пространства (владелец 26.12): шаблон → подписки и лимит → «Что будет сделано» → ход по шагам → ссылка.
// Второй вход — «Состояние» готового пространства: что работает, что требует входа, копия, архив.
// Сервер — space_setup.py; здесь только экран. Часть грузится по требованию: part("spacewizard").

const SRC = { off: "Выключен", owner: "Моё подключение", login: "Отдельный вход" };
const KIND = { api: "платный API", subscription: "по подписке" };
const LEVELS = [["ambassador", "Сам выбирает модель"], ["tester", "Модель задаю я"]];
const DAYS = { 0: "Бессрочно", 7: "7 дней", 30: "30 дней", 60: "60 дней", 90: "90 дней", 365: "Год" };
const LOOK = { ok: ["check", "Готово"], run: ["wait", "Идёт…"], wait: ["dot", "Ждёт очереди"], skip: ["dot", "Не нужно"],
  login: ["key", "Нужен вход"], bad: ["warn", "Ошибка"], off: ["dot", "Нет"], unknown: ["warn", "Неизвестно"] };
const LOGIN_API = { antigravity: "/api/space/agy/login", codex: "/api/space/codex/login" };

const chips = (key, items, val) => `<div class="scn-opts" role="group">${items.map(([v, label]) =>
  sChip(String(v) === String(val), `data-wk="${key}" data-wv="${esc(String(v))}"`, label)).join("")}</div>`;
const field = (id, label, val, more = "") => `<div class="field"><label for="${id}">${esc(label)}</label><input id="${id}" autocomplete="off" value="${esc(val)}" ${more}></div>`;
const mark = (s) => { const [i, word] = LOOK[s] || LOOK.unknown; return { icon: i === "dot" ? '<span class="sw-dot"></span>' : ic(i, "s16"), word }; };

function style() {
  if ($("swCss")) return;
  const el = document.createElement("style"); el.id = "swCss";
  el.textContent = `.sw-row{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-top:1px solid var(--border-subtle)}
  .sw-row:first-child{border-top:0}.sw-row>.i,.sw-dot{flex:none;margin-top:3px}.sw-dot{width:8px;height:8px;margin:8px 4px 0;border-radius:50%;background:var(--border-strong,var(--text-secondary));opacity:.6}
  .sw-row b{display:block;font-weight:600}.sw-row small{color:var(--text-secondary);overflow-wrap:anywhere}.sw-row>div{flex:1;min-width:0}
  .sw-row.ok>.i{color:var(--status-success)}.sw-row.bad>.i{color:var(--status-danger)}.sw-row.login>.i{color:var(--accent-primary)}
  .sw-kv{display:grid;grid-template-columns:minmax(96px,38%) 1fr;gap:8px 12px;margin:0 0 14px}.sw-kv dt{color:var(--text-secondary)}.sw-kv dd{margin:0;overflow-wrap:anywhere}
  .sw-two{display:flex;gap:8px;flex-wrap:wrap}.sw-two .btn{flex:1 1 150px}`;
  document.head.append(el);
}

let bg = null, cat = null, o = null, timer = 0, target = null;   // target — готовое пространство: «Применить шаблон»
const body = (title, html) => { bg.querySelector("h3").textContent = title; bg.querySelector(".s-body").innerHTML = html; };
const stop = () => { clearTimeout(timer); timer = 0; };
const say = (e) => toast(e.message || "Не вышло", 5000);

function open(title, html = `<p class="note">Загружаю…</p>`) {
  style(); stop(); bg?.remove();
  bg = sSheet(hv("sheet.space-wizard"), title, html, click);
}

// ---------- 1. настройки ----------
export async function create(like = null) {
  target = null; open("Новое пространство");
  try { cat = await api("/api/spaces/setup"); } catch (e) { return body("Новое пространство", `<div class="result bad">${ic("warn")}<span>${esc(e.message)}</span></div>`); }
  if (!cat.enabled) return body("Новое пространство", `<p class="note">Пространства на этом сервере ещё не включены. Настройка — docs/TENANTS.md, шаг 1.</p>`);
  const live = (cat.jobs || []).find((j) => j.running);
  if (live && !like) return progress(live.slug);
  o = { title: "", person: "", template: "" };
  apply(cat.templates.find((t) => t.id === "free"));
  if (like) Object.assign(o, like, { template: "", access: like.access || 0 });
  form();
}

function apply(t) {
  const can = (p) => cat.providers.find((x) => x.id === p)?.sources || [];
  o = { ...o, template: t.id, persona: t.persona, level: t.level, tools: [...t.tools], budget: t.budget, size: t.size, access: t.access || 0,
    ...(t.jurisdiction ? { jurisdiction: t.jurisdiction } : {}),
    providers: Object.fromEntries(Object.entries(t.providers || {}).filter(([p, s]) => can(p).includes(s))) };
}

function form(more = false) {
  const t = cat.templates.find((x) => x.id === o.template);
  const provs = cat.providers.map((p) => `<p class="s-lbl">${esc(p.title)} <small class="note">${esc(KIND[p.kind])}</small></p>
    ${chips("p:" + p.id, [...new Set([...p.sources, o.providers[p.id] || "off"])].map((s) => [s, SRC[s]]), o.providers[p.id] || "off")}
    ${p.sources.length < 2 ? `<p class="note">Сейчас подключить нельзя: на сервере нет программы или ключа.</p>` : ""}`).join("");
  body(target ? "Настройки: " + target.title : "Новое пространство", `${target ? `<p class="note">Чаты, файлы, люди и срок доступа останутся как есть.</p>` : field("swTitle", "Название", o.title, 'maxlength="60" placeholder="Например, Кафе Ромашка"') + field("swWho", "Для кого", o.person, 'maxlength="60" placeholder="Имя человека"')}
    <p class="s-lbl">Шаблон</p>${chips("template", cat.templates.map((x) => [x.id, x.title]), o.template)}
    ${t ? `<p class="note">${esc(t.sub)}</p>` : ""}
    ${provs}
    ${o.providers.openrouter === "owner" ? `<p class="s-lbl">Платный API: не больше в день</p>${chips("budget", [1, 2, 3, 5, 10].map((x) => [x, "$" + x]), o.budget)}`
    : `<div class="result ok">${ic("check")}<span>Платные API выключены: расходов на них не будет</span></div>`}
    ${target ? "" : `<p class="s-lbl">Доступ человека</p>${chips("access", cat.access.map((x) => [x, DAYS[x] || x + " дней"]), o.access)}
      ${o.access ? `<div class="scn-opts">${sChip(!!o.renew, 'data-wrenew="1"', "Продлевать автоматически", ic("refresh"))}</div>` : ""}`}
    <details class="inv-more"${more ? " open" : ""}><summary>Ещё настройки: инструменты, вид, диск</summary>
      <p class="s-lbl">Инструменты</p><div class="scn-opts">${cat.tools.map((x) => sChip(o.tools.includes(x.id), `data-wtool="${x.id}" title="${esc(x.sub)}"`, x.title)).join("")}</div>
      <p class="s-lbl">Вид панели</p>${chips("persona", cat.personas.map((x) => [x.id, x.title]), o.persona)}
      <p class="s-lbl">Модель чата</p>${chips("level", LEVELS, o.level)}
      ${target ? "" : `<p class="s-lbl">Диск</p>${chips("size", [2, 4, 8].map((x) => [x, x + " ГБ"]), o.size)}`}
      ${t?.own ? `<div class="scn-opts">${sChip(false, 'data-wdrop="1"', "Удалить этот шаблон", ic("trash"))}</div>` : ""}
    </details>
    <button class="btn wide" type="button" data-wgo="plan">Дальше</button>
    ${!target && cat.archived?.length ? `<details class="inv-more"><summary>В архиве: ${cat.archived.length}</summary>${cat.archived.map((x) =>
      `<div class="ss-row"><b>${esc(x.title)}</b><small>в архиве с ${esc(new Date(x.at * 1000).toLocaleDateString("ru-RU"))}</small><div class="scn-opts">${sChip(false, `data-wback="${esc(x.slug)}"`, "Восстановить", ic("refresh"))}</div></div>`).join("")}</details>` : ""}`);
}

// Готовое пространство: те же настройки, но без имени, срока и диска — они не меняются
export async function applyTo(slug, title) {
  open("Настройки пространства");
  try {
    cat = await api("/api/spaces/setup"); const r = await api("/api/spaces/setup/plan", { like: slug });
    target = { slug, title }; o = { template: "", title, person: "", ...r.like }; form();
  } catch (e) { say(e); bg.remove(); }
}

function read() {
  if ($("swTitle")) { o.title = $("swTitle").value.trim(); o.person = $("swWho").value.trim(); }
}

// ---------- 2. что будет сделано ----------
async function plan() {
  if (target) return planApply();
  let p; try { p = await api("/api/spaces/setup/plan", o); } catch (e) { return say(e); }
  body("Что будет сделано", `<dl class="sw-kv">${p.rows.map((r) => `<dt>${esc(r.k)}</dt><dd>${esc(r.v)}</dd>`).join("")}</dl>
    <p class="note">Пока ничего не создано. Обычно это занимает около минуты.</p>
    <div class="sw-two"><button class="btn ghost" type="button" data-wgo="form">Назад</button><button class="btn" type="button" data-wgo="start">Создать</button></div>
    <details class="inv-more"><summary>Сохранить настройки как шаблон</summary>${field("swTpl", "Название шаблона", "", 'maxlength="40"')}
      <div class="scn-opts">${sChip(false, 'data-wgo="save"', "Сохранить шаблон", ic("check"))}</div></details>`);
}

async function planApply() {
  let p; try { p = await api("/api/spaces/setup/apply", { space: target.slug, opts: o }); } catch (e) { return say(e); }
  body("Что изменится", p.changes.length ? `<dl class="sw-kv">${p.changes.map((c) => `<dt>${esc(c.k)}</dt><dd><s>${esc(c.was)}</s><br><b>${esc(c.will)}</b></dd>`).join("")}</dl>
    <p class="note">Людей в пространстве: ${p.people}. Пока ничего не изменено.</p>
    <div class="sw-two"><button class="btn ghost" type="button" data-wgo="form">Назад</button><button class="btn" type="button" data-wgo="apply">Применить</button></div>`
    : `<p class="note">Менять нечего: всё уже так.</p><button class="btn ghost" type="button" data-wgo="form">Назад</button>`);
}

// ---------- 3. ход ----------
function stepRow(s, act = "") {
  const m = mark(s.state);
  return `<div class="sw-row ${s.state}">${m.icon}<div><b>${esc(s.title)}</b><small>${esc(s.text || m.word)}${s.fix ? " · " + esc(s.fix) : ""}</small>${act}</div></div>`;
}

export async function progress(slug) {
  if (!bg?.isConnected) open("Создаю пространство");
  stop();
  let j; try { j = (await api("/api/spaces/setup?space=" + encodeURIComponent(slug))).job; }
  catch (e) { timer = setTimeout(() => bg?.isConnected && progress(slug), 3000); return; }          // сеть моргнула — ход на сервере идёт
  const again = (s) => s.state === "bad" && !j.running ? `<div class="scn-opts">${sChip(true, `data-wretry="${s.id}" data-wslug="${esc(slug)}"`, "Повторить", ic("refresh"))}</div>` : "";
  const end = j.ready ? `<div class="result ok">${ic("check")}<span>Пространство готово${j.need_login ? ". Часть моделей ждёт входа, остальное работает" : ""}</span></div>
      <button class="btn wide" type="button" data-winv="${esc(slug)}">${ic("mail")}Получить ссылку для человека</button>` : "";
  const word = j.running ? "Создаю: " : j.ready ? "Готово: " : j.failed ? "Нужна помощь: " : "";
  body(word + j.title, `<div aria-live="polite">${j.steps.map((s) => stepRow(s, again(s))).join("")}</div>${end}
    ${j.running ? `<p class="note">Можно закрыть: работа продолжится на сервере.</p>` : `<div class="scn-opts">${sChip(false, `data-wstate="${esc(slug)}"`, "Состояние", ic("eye"))}</div>`}`);
  if (j.running) timer = setTimeout(() => bg?.isConnected && progress(slug), 1500); else if (j.ready) loadSpaces().then(() => refresh()).catch(() => {});
}

// ---------- 4. состояние готового пространства ----------
export async function state(slug) {
  if (!bg?.isConnected) open("Состояние");
  stop(); body("Состояние", `<p class="note">Проверяю…</p>`);
  let h; try { h = await api("/api/spaces/health?space=" + encodeURIComponent(slug)); } catch (e) { return body("Состояние", `<div class="result bad">${ic("warn")}<span>${esc(e.message)}</span></div>`); }
  const act = (r) => r.state === "off" && LOGIN_API[r.id] ? `<div class="scn-opts">${sChip(false, `data-wlogin="${r.id}" data-wslug="${esc(slug)}"`, "Войти", ic("key"))}</div>` : "";
  const at = h.rows[0] ? new Date(h.rows[0].at * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) : "";
  body(h.title, `${h.paused ? `<div class="result bad">${ic("warn")}<span>На паузе: люди не могут войти. Чаты и файлы сохранены.</span></div>` : ""}${h.rows.map((r) => stepRow(r, act(r))).join("")}<p class="note">Проверено в ${esc(at)}. Живой ответ модели здесь не запрашивается: он тратит лимит.</p>
    <div class="scn-opts">${sChip(false, `data-wstate="${esc(slug)}"`, "Проверить ещё раз", ic("refresh"))}${sChip(false, `data-wapply="${esc(slug)}" data-wtitle="${esc(h.title)}"`, "Изменить настройки", ic("edit"))}
      ${sChip(!!h.paused, `data-wpause="${esc(slug)}" data-won="${h.paused ? 0 : 1}"`, h.paused ? "Возобновить" : "Приостановить", ic(h.paused ? "refresh" : "wait"))}${sChip(false, `data-wlike="${esc(slug)}"`, "Создать похожее", ic("copy"))}
      ${sChip(false, `data-wbackup="${esc(slug)}"`, "Резервная копия", ic("down"))}${sChip(false, `data-warch="${esc(slug)}"`, "В архив", ic("trash"))}</div><div id="swOut"></div>`);
}

function archive(slug) {
  $("swOut").innerHTML = `<div class="result bad">${ic("warn")}<span>Пространство закроется, люди в него больше не войдут. Сервер сделает копию, ничего не удалится. Вернуть: «Создать» → «В архиве» → «Восстановить».</span></div>
    ${field("swName", "Для подтверждения введите: " + slug, "", 'autocapitalize="none" spellcheck="false"')}
    <button class="btn wide danger" type="button" data-warch2="${esc(slug)}">Отправить в архив</button>`;
  $("swName").focus();
}

async function click(b) {
  const d = b.dataset;
  if (d.wk) {
    read();
    const more = !!bg.querySelector("details[open]");
    if (d.wk === "template") apply(cat.templates.find((t) => t.id === d.wv));
    else if (d.wk.startsWith("p:")) { const p = d.wk.slice(2); d.wv === "off" ? delete o.providers[p] : o.providers[p] = d.wv; }
    else o[d.wk] = ["budget", "size", "access"].includes(d.wk) ? Number(d.wv) : d.wv;
    const y = bg.querySelector(".sheet").scrollTop; form(more); bg.querySelector(".sheet").scrollTop = y;
    return;
  }
  if (d.wtool) { read(); o.tools = o.tools.includes(d.wtool) ? o.tools.filter((x) => x !== d.wtool) : [...o.tools, d.wtool]; return form(true); }
  if (d.wrenew) { read(); o.renew = !o.renew; return form(); }
  if (d.wgo === "apply") return busy(b, "Применяю…", async () => { try { const r = await api("/api/spaces/setup/apply", { space: target.slug, opts: o, go: true }); progress(r.job.slug); } catch (e) { say(e); } });
  if (d.wapply) return applyTo(d.wapply, d.wtitle);
  if (d.wpause) return busy(b, "Минуту…", async () => {
    try { const r = await api("/api/spaces/pause", { space: d.wpause, on: d.won === "1" }); toast(r.paused ? "Пауза: людям закрыт вход, данные на месте" : "Работа возобновлена", 4000); state(d.wpause); } catch (e) { say(e); }
  });
  if (d.wback) return busy(b, "Возвращаю…", async () => {
    try { const r = await api("/api/spaces/restore", { space: d.wback }); toast(`«${r.title}» снова работает`, 4000); await loadSpaces(); refresh(); state(d.wback); } catch (e) { say(e); }
  });
  if (d.wgo === "form") return form();
  if (d.wgo === "plan") { read(); return busy(b, "Проверяю…", plan); }
  if (d.wgo === "start") return busy(b, "Начинаю…", async () => { try { const r = await api("/api/spaces/setup/start", o); progress(r.job.slug); } catch (e) { say(e); } });
  if (d.wgo === "save") {
    try { cat.templates = (await api("/api/spaces/setup/template", { title: $("swTpl").value, opts: o })).templates; toast("Шаблон сохранён"); } catch (e) { say(e); }
    return;
  }
  if (d.wdrop) { try { cat.templates = (await api("/api/spaces/setup/template", { drop: o.template })).templates; apply(cat.templates[0]); form(); toast("Шаблон удалён"); } catch (e) { say(e); } return; }
  if (d.wretry) { try { await api("/api/spaces/setup/retry", { space: d.wslug, step: d.wretry }); } catch (e) { say(e); } return progress(d.wslug); }
  if (d.winv) return busy(b, "Готовлю ссылку…", async () => {
    try {
      const r = await api("/api/spaces/setup/invite", { space: d.winv }), j = (await api("/api/spaces/setup?space=" + encodeURIComponent(d.winv))).job;
      const m = await part("invite"); bg.remove(); m.inviteSend(r, j.opts.person, j.title);
    } catch (e) { say(e); }
  });
  if (d.wstate) return state(d.wstate);
  if (d.wlogin) return busy(b, "Открываю вход…", async () => {
    try { const r = await api(LOGIN_API[d.wlogin], { space: d.wslug }); bg.remove(); await refresh(); openSession(r.id, "screen"); toast("Откройте ссылку из окна и подтвердите вход", 7000); } catch (e) { say(e); }
  });
  if (d.wlike) return busy(b, "Беру настройки…", async () => { try { const r = await api("/api/spaces/setup/plan", { like: d.wlike }); create(r.like); } catch (e) { say(e); } });
  if (d.wbackup) return busy(b, "Копирую…", async () => { try { await api("/api/spaces/backup", { space: d.wbackup }); toast("Резервная копия сохранена на сервере", 4000); } catch (e) { say(e); } });
  if (d.warch) return archive(d.warch);
  if (d.warch2) return busy(b, "Переношу…", async () => {
    try { await api("/api/spaces/archive", { space: d.warch2, confirm: $("swName").value.trim() }); bg.remove(); toast("Пространство в архиве, копия сохранена", 5000); await loadSpaces(); refresh(); } catch (e) { say(e); }
  });
}
