// Карточка вызова инструмента (#258, приём assistant-ui «Tool UI с подтверждением»): когда Claude просит разрешение
// (команда, правка файла, адрес, MCP), внизу переписки — карточка: что за действие, его параметры (команда или файл —
// поле ``target`` из /api/screen → humanize.parse) и кнопки «Да» / «Нет»; «Ещё» раскрывает все пункты меню Claude
// Code. Нажатие — те же /api/select и /api/key, что у списка вариантов. Список вариантов остаётся запасным путём:
// незнакомый диалог и меню без разбора — как раньше.
// Вопрос с вариантами (22.11: AskUserQuestion, доверие к папке, план, «Отправить ответы?») — карточка «Claude
// спрашивает»: вопрос и кнопки с текстом вариантов (разбор сервера — humanize.parse, он понимает и пояснения между
// пунктами, и черту перед «Chat about this»), одно нажатие — выбор; у вопроса агента — ещё «Отмена» (Esc).
// Что именно просят — целиком (владелец 30.12: «если предлагается что-то подтвердить, нужно иметь возможность его
// полностью прочитать»): команда, письмо с «Кому» и «Тема», правка, план. На карточке — начало, «Прочитать полностью» —
// окно со всем текстом и теми же кнопками (askRead). Одно и то же в обоих режимах и в списке «Ждут вашего Да».

const TC = { more: false, sig: "" };
const TC_KIND = { bash: "Команда на сервере", edit: "Правка файла", create: "Новый файл", overwrite: "Перезапись файла",
  notebook: "Правка блокнота", fetch: "Открыть адрес", search: "Поиск в интернете", mcp: "Инструмент MCP", read: "Чтение файлов" };

// Инструмент подключения — словами: «mail/mail_propose_send» → «почта — подготовить черновик» (владелец 24.12)
const TC_SVC = { mail: "почта", calendar: "календарь", "tg-owner": "Telegram", tgbiz: "Telegram для бизнеса", "msg-telegram": "Telegram",
  "msg-whatsapp": "WhatsApp", "msg-signal": "Signal", "msg-maxweb": "MAX", "google-drive": "Google Диск", github: "GitHub", linear: "Linear",
  "notion-api": "Notion", playwright: "браузер", browser: "браузер", "browser-local": "браузер на компьютере", "shared-browser": "общий браузер" };
const TC_ACT = [[/propose|draft/, "подготовить черновик"], [/_apply$/, "отправить подтверждённое вами"], [/delete|remove/, "удалить"], [/merge/, "слить изменения"],
  [/upload/, "загрузить файл"], [/download/, "скачать файл"], [/click|type|press|fill|select/, "нажать или заполнить на странице"], [/list|get|read|search|chats|retrieve|query/, "прочитать"],
  [/create|save|write|update|patch|post|add/, "записать"]];
const TC_SVC_EN = { mail: "mail", calendar: "calendar", "tg-owner": "Telegram", tgbiz: "Telegram for business", "msg-telegram": "Telegram",
  "msg-whatsapp": "WhatsApp", "msg-signal": "Signal", "msg-maxweb": "MAX", "google-drive": "Google Drive", github: "GitHub", linear: "Linear",
  "notion-api": "Notion", playwright: "browser", browser: "browser", "browser-local": "browser on the computer", "shared-browser": "shared browser" };
const TC_ACT_EN = ["prepare a draft", "send what you approved", "delete", "merge changes", "upload a file", "download a file", "click or fill in on a page", "read", "write"];
function tcTool(t) {
  const m = /^([\w.-]+)\/([\w.-]+)$/.exec(t || ""); if (!m) return "";
  const en = typeof LANG !== "undefined" && LANG === "en" && SIM.on, i = TC_ACT.findIndex(([rx]) => rx.test(m[2]));
  return ((en ? TC_SVC_EN : TC_SVC)[m[1]] || m[1]) + (i >= 0 ? " — " + (en ? TC_ACT_EN[i] : TC_ACT[i][1]) : "");
}
const tcWho = () => { const s = typeof cur === "function" ? cur() : null;
  return ({ antigravity: "Antigravity", codex: "Codex", pi: "Pi", opencode: "OpenCode", hermes: "Hermes" })[s?.harness] || "Агент"; };

// ---------- что именно просят ----------
const LONG = 280, ROWS = 6;                             // знаков и строк: длиннее — на карточке только начало
const MONO = new Set(["diff", "content", "append", "code", "one"]);   // правка, файл, код — моноширинно, с отступами
const TABLE = /[│┌├└╭╰]/;                               // план: таблица, нарисованная знаками, — моноширинно
const tr = (o, k) => (SIM.on && o?.[`${k}_${LANG}`]) || o?.[`${k}_ru`] || "";
const nm = (o) => (SIM.on && o[LANG]) || o.ru;
const code = (v, cls = "") => `<pre class="ab-code${cls}">${esc(v)}</pre>`;
const diff = (v) => `<pre class="ab-code">${v.split("\n").map((x) => `<span${{ "+": ' class="add"', "-": ' class="del"' }[x[0]] || ""}>${esc(x) || " "}</span>`).join("")}</pre>`;
function prose(v) {
  const out = [];
  for (const x of v.split("\n")) { const t = TABLE.test(x); if (out.at(-1)?.t === t) out.at(-1).x.push(x); else out.push({ t, x: [x] }); }
  return out.map(({ t, x }) => (t ? code(x.join("\n"), " ab-table") : `<div class="ab-text">${esc(x.join("\n"))}</div>`)).join("");
}
function field(f) {
  const v = f.v.replace(/^\n+|\n+$/g, ""), name = `<b>${esc(nm(f))}:</b>`;
  if (f.k === "plan") return prose(v);
  if (MONO.has(f.k)) return `<p class="ab-f">${name}</p>${f.diff ? diff(v) : code(v)}`;
  return v.length > 100 || v.includes("\n") ? `<p class="ab-f">${name}</p><div class="ab-text">${esc(v)}</div>` : `<p class="ab-f">${name} ${esc(v) || "—"}</p>`;
}
// Что трогает: команда, файл, адрес. Инструмент подключения — словами; на карточке полного режима он уже в заголовке.
function aim(a, all) {
  const t = (all || SIM.on) && a.kind === "mcp" && tcTool(a.target);
  return t ? `<p class="ab-f"><b>${esc(t[0].toUpperCase() + t.slice(1))}</b>${SIM.on ? "" : ` <small>${esc(a.target)}</small>`}</p>` : a.target ? `<pre class="tc-target">${esc(a.target)}</pre>` : "";
}
// «Видно не всё» — вне прокрутки: на карточке — под текстом, над кнопками; в окне чтения — первой строкой. Иначе «Да»
// нажмут раньше, чем долистают до неё.
const cutNote = (a) => (a.cut ? `<p class="ab-cut">${ic("warn")}<span>${esc(nm(a.cut))}</span></p>` : "");
export function askBody(a, all = false) {
  const out = [aim(a, all),
    a.why ? `<p class="ab-f"><b>${esc(L("ask.field.why", "Зачем"))}:</b> ${esc(a.why)}</p>` : "", ...(a.fields || []).map(field)].join("");
  return out && `<div class="ask-b${a.cut && !all ? " cut" : ""}"${all ? "" : ' tabindex="0"'}>${out}</div>`;
}
// Сколько знаков читать в окне; 0 — всё и так видно на карточке.
export function askSize(a) {
  const long = (v) => !!v && (v.length > LONG || v.split("\n").length > ROWS), all = [a.target, a.why, ...(a.fields || []).map((f) => f.v)];
  const q = a.kind === "question" ? a.title_ru : "";
  return a.more || a.cut?.key === "window" || all.some(long) || long(q) || long(a.said)
    ? a.size || [...all, q, a.said].reduce((n, v) => n + (v || "").length, 0) : 0;
}
export const askCard = (a) => { const n = askSize(a);     // начало просьбы и «Прочитать полностью · N зн.»
  return askBody(a) + cutNote(a) + (n ? `<button class="ab-read" type="button" data-askread>${ic("eye")}<span>${esc(L("ask.read", "Прочитать полностью"))} · ${n.toLocaleString(SIM.on && LANG === "en" ? "en-US" : "ru-RU")} ${esc(L("ask.read.n", "зн."))}</span></button>` : ""); };

// Окно со всем текстом: кнопки решения закреплены снизу, у вопроса варианты с пояснениями — сразу под ним. Отвечаем на
// ту просьбу, которую человек прочитал (``sig``): сменилась — сервер не нажмёт, окно покажет новую.
export const send = (w, a, o) => (o.send.key ? api("/api/key", { w, key: o.send.key, sig: a.sig }) : api("/api/select", { w, text: o.send.text || "", n: o.send.n || "", go: true, sig: a.sig }));
// Не вышло — словами: просьба сменилась, пока человек читал, или нет связи.
export const failed = (e) => (/^(Этот запрос|Уже ответили)/.test(e?.message || "") ? L("ask.read.changed", "Просьба изменилась — прочитайте новую") : L("s.fail", errText(e)));
const box = (o) => (o.on === undefined ? ["", ""] : [` role="checkbox" aria-checked="${o.on}"`, `<b class="cc-box" aria-hidden="true">${o.on ? "✓" : ""}</b>`]);
const YES = ["yes", "allow", "yes-proceed", "trust-yes", "adddir-yes", "plan-manual", "next", "submit"];
export async function askRead(w, { ask = null, name = "", done = null, write = null } = {}) {
  document.querySelectorAll(".ask-read").forEach((x) => x.remove());
  const opener = document.activeElement;                // фокус — в окно и обратно на кнопку, откуда открыли
  const close = () => { bg.remove(); if (opener?.isConnected && opener !== document.body) opener.focus({ preventScroll: true }); };
  const bg = document.createElement("div"), viewer = meta?.role === "viewer"; let a = ask, full = false, more = false;
  bg.className = "sheet-bg ask-read"; bg.dataset.help = hv(SIM.on ? "simple.details" : "sheet.toolcard");
  bg.innerHTML = `<div class="sheet s-sheet" role="dialog" aria-modal="true"><h3></h3>${name ? `<p class="ar-from">${esc(L("ask.read.from", "из чата"))} «${esc(name)}»</p>` : ""}<div class="ar-b" tabindex="0"></div>
    <div class="ar-go"></div><button class="cancel" type="button" data-close>${esc(L("s.close", "Закрыть"))}</button></div>`;
  const $q = (s) => bg.querySelector(s);
  const btn = ([o, i], big) => `<button class="scn-opt${YES.includes(o.key) ? " yes" : ""}${big ? " big" : ""}" type="button" data-ar="${i}"${box(o)[0]}${full ? "" : " disabled"}>${box(o)[1]}<span>${esc(tr(o, "label"))}${big && tr(o, "note") ? `<small>${esc(tr(o, "note"))}</small>` : ""}</span></button>`;
  const draw = () => {
    const opts = a.options.map((o, i) => [o, i]).filter(([o]) => !o.send.show), ask1 = a.kind === "question", y = $q(".ar-b").scrollTop;
    const one = opts.filter(([o]) => o.level !== 2), two = opts.filter(([o]) => o.level === 2);
    const title = ask1 ? a.header || L("ask.question.title", "Агент задаёт вопрос") : tr(a, "title");
    $q(".sheet").setAttribute("aria-label", title); $q("h3").textContent = title;
    $q(".ar-b").innerHTML = `${cutNote(a)}${ask1 ? `<p class="ar-q">${esc(tr(a, "title"))}</p>` : ""}${askBody(a, true)}${a.said ? `<div class="ab-text">${esc(a.said)}</div>` : ""}${full ? "" : `<p class="note" role="status">${esc(L("ask.read.load", "Загружаю весь текст…"))}</p>`}
      ${ask1 && !viewer ? `<div class="ar-opts">${opts.map((x) => btn(x, true)).join("")}</div>` : ""}${!ask1 && tr(a, "detail") ? `<p class="note">${esc(tr(a, "detail"))}</p>` : ""}
      ${SIM.on && !ask1 ? `<ul class="s-notes">${opts.filter(([o]) => tr(o, "note")).map(([o]) => `<li><b>${esc(tr(o, "label"))}</b> — ${esc(tr(o, "note"))}</li>`).join("")}</ul>` : ""}`;
    $q(".ar-go").innerHTML = viewer ? `<p class="note">${esc(L("s.viewonly", "Доступ только на просмотр"))}</p>` : ask1 ? "" : `${more ? `<div class="ar-opts">${two.map((x) => btn(x, true)).join("")}</div>` : ""}
      <div class="scn-opts">${one.map((x) => btn(x)).join("")}${two.length ? `<button class="scn-opt" type="button" data-armore aria-expanded="${more}">${esc(more ? L("s.less", "Скрыть") : L("ask.read.more", "Ещё"))}</button>` : ""}</div>`;
    $q(".ar-go").hidden = !$q(".ar-go").innerHTML.trim(); $q(".ar-b").scrollTop = y;
  };
  const over = (text) => { close(); toast(text, 3500); done?.(); };
  const load = async () => {                            // весь текст; окно уже на экране с тем, что видно на карточке
    const d = await api("/api/ask?full=1&w=" + encodeURIComponent(w));
    if (!bg.isConnected) return;
    if (!d.ask) return over(L("ask.read.gone", "Уже не ждёт ответа"));
    if (a && a.sig !== d.ask.sig) { $q(".ar-b").scrollTop = 0; more = false; }
    a = d.ask; full = true; draw();
  };
  if (a) draw(); else $q("h3").textContent = L("ask.read.load", "Загружаю весь текст…");
  bg.addEventListener("click", async (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) return close();
    if (e.target.closest("[data-armore]")) { more = !more; return draw(); }
    const b = e.target.closest("[data-ar]"), o = b && a.options[+b.dataset.ar]; if (!o || b.disabled) return;
    haptic("impactOccurred", "medium"); bg.querySelectorAll("[data-ar]").forEach((x) => (x.disabled = true));
    try { await send(w, a, o); }
    catch (err) { toast(failed(err), 4500); return load().catch(() => draw()); }      // сменилась — показать новую
    if (o.on !== undefined) return load().catch(close);           // отметка — вопрос ещё открыт
    close(); done?.();
    if (o.send.compose) write?.(); else toast(L("s.sent", "Ответ отправлен"));
  });
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } });
  document.body.append(bg);
  const dlg = $q(".sheet"); dlg.tabIndex = -1; dlg.focus({ preventScroll: true });
  await load().catch((e) => { if (!bg.isConnected) return; close(); toast(failed(e), 4500); });
}

function toolCard(a) {
  if (!a || a.target === undefined || !TC_KIND[a.kind]) return "";
  if (a.sig !== TC.sig) Object.assign(TC, { more: false, sig: a.sig });
  const opts = a.options.map((o, i) => [o, i]).filter(([o]) => !o.send.show);
  const yes = opts.find(([o]) => o.key === "yes" || o.key === "yes-proceed") || opts.find(([o]) => o.level === 1 && /^yes/.test(o.key));
  const no = opts.find(([o]) => /^no/.test(o.key) || o.key === "deny");
  if (!yes || !no) return "";
  const rest = opts.filter((x) => x !== yes && x !== no);
  const btn = ([o, i], cls = "") => `<button class="opt ${cls}" data-tc="${i}"><span>${esc(o.label_ru)}</span></button>`;
  return `<div class="ask tc" data-help="${hv("sheet.toolcard")}"><p class="q">${ic("warn")}<span>${esc(tcWho())} просит: ${esc((a.kind === "mcp" && tcTool(a.target)) || TC_KIND[a.kind].toLowerCase())}</span></p>
    ${askCard(a)}
    <div class="tc-row">${btn(yes, askSize(a) ? "" : "tc-yes")}${btn(no, "tc-no")}${rest.length ? `<button class="opt tc-more" data-tcmore="1" aria-expanded="${TC.more}"><span>${TC.more ? "Скрыть" : "Ещё"}</span></button>` : ""}</div>
    ${TC.more ? `<div class="tc-rest">${rest.map(([o, i]) => `<button class="opt" data-tc="${i}"><span>${esc(o.label_ru)}<small>${esc(o.note_ru || "")}</small></span></button>`).join("")}</div>` : ""}</div>`;
}

// Вопрос с вариантами. «Свой вариант» и «Обсудить» — Esc и курсор в поле (как в простом режиме); «Подробности» —
// экран терминала (в режиме кода он рядом). «Отмена» — только где Esc закрывает вопрос, а не Claude (не у доверия).
const CC_ESC = new Set(["question", "submit"]);
function choiceCard(a, any = false) {
  if (!(a?.known || any) || !a?.options?.length) return "";
  const opts = a.options.map((o, i) => [o, i]).filter(([o]) => !o.send.show);
  if (!opts.length) return "";
  const q = a.title_ru || `${tcWho()} ждёт выбора`;   // header — заголовок вкладки вопроса агента («Раунд», 24.11)
  // можно отметить несколько ответов («[✔] Почта», Claude Code 2.1.358): квадратик, нажатие ставит и снимает отметку (box)
  // акцент — на одном действии (look.js), и это не «без вопросов» и не отметка: с отметками — «Дальше», у плана — «спрашивать»
  const many = opts.some(([o]) => o.on !== undefined);
  const main = !a.typing && opts.find(([o]) => (many ? o.send.text || o.key === "next" : a.kind === "plan" ? o.key === "plan-manual" : o === opts[0][0]));
  const pri = main && main[0].level !== 2 && !/^account/.test(a.kind) ? main[1] : -1;
  return `<div class="ask cc" data-help="${hv("sheet.toolcard")}"><p class="q">${ic("warn")}<span>${a.header ? `<b>${esc(a.header)}.</b> ` : ""}${esc(q)}</span></p>
    ${a.said || (/^account/.test(a.kind) && a.detail_ru) ? `<p class="cc-d">${esc(a.said || a.detail_ru)}</p>` : ""}${askCard(a)}
    <div>${opts.map(([o, i]) => `<button class="opt${o.level === 2 ? " l2" : ""}${i === pri ? " pri" : ""}" data-tc="${i}"${box(o)[0]}>${box(o)[1]}<span>${esc(o.label_ru)}${o.note_ru ? `<small>${esc(o.note_ru)}</small>` : ""}</span></button>`).join("")}
    ${CC_ESC.has(a.kind) && !a.typing && !a.options.some((o) => o.key === "cancel") ? `<button class="opt cc-esc" data-tcesc="1"><span>Отмена</span></button>` : ""}</div>
    <p class="tip" id="askTip" hidden></p></div>`;
}

let tcAsk = null;                                       // последний разбор — для нажатий
function tcRender(a) { tcAsk = a; return a?.target !== undefined && TC_KIND[a.kind] ? toolCard(a) : choiceCard(a); }
// Пилот Н1 (06.12): не владельцу — без сырого меню. Незнакомый диалог — «Агент спрашивает разрешение» с «Разрешить» /
// «Не разрешать» (humanize.unknown); карточка инструмента без пары «Да / Нет» — карточкой вариантов по-русски.
function tcHuman(a) {
  tcAsk = a;
  return (a?.target !== undefined && TC_KIND[a.kind] && toolCard(a)) || choiceCard(a, true);
}

$("ask").addEventListener("click", async (e) => {
  if (e.target.closest("[data-tcmore]")) { TC.more = !TC.more; e.stopPropagation(); return setAsk(toolCard(tcAsk), "tc" + tcAsk.sig + TC.more); }
  if (e.target.closest("[data-askread]") && tcAsk) {
    e.stopPropagation();
    return askRead(current, { ask: tcAsk, done: () => setTimeout(refresh, 800), write: () => { $("input").focus(); toast(`Напишите ${tcWho()}, что сделать иначе`, 3500); } });
  }
  if (e.target.closest("[data-tcesc]")) { e.stopPropagation(); haptic("impactOccurred", "medium"); return press("Escape", tcAsk?.sig); }
  const b = e.target.closest("[data-tc]"); if (!b || !tcAsk) return;
  e.stopPropagation();
  const o = tcAsk.options[+b.dataset.tc]; if (!o) return;
  haptic("impactOccurred", "medium");
  if (o.send.n) return choose(o.send.n, true, b);       // как второй тап по пункту списка: стрелки до пункта и Enter
  if (o.send.text) return pick(o.send.text, b);
  if (o.send.key) {
    await press(o.send.key, tcAsk.sig);
    if (o.send.compose) { $("input").focus(); toast(`Напишите ${tcWho()}, что сделать иначе`, 3500); }
  }
}, true);

const css = document.createElement("style");
css.textContent = `.ask-b { max-height: min(28dvh, 260px); overflow: auto; overscroll-behavior: contain; margin: 0 0 8px; color: var(--text-primary); font-size: calc(14px * var(--fz, 1)); line-height: 1.45; }
.ask-b.cut { max-height: min(19dvh, 170px); } .kb .ask .ask-b { max-height: 14dvh; } .s-ask .q { max-height: 30dvh; overflow: auto; } .s-ask .ask-b { margin: 8px 0 0; } .s-yc .ask-b { max-height: 9.5em; margin: 6px 0 0; } .s-yc .ask-b b { display: inline; font-size: inherit; }
.ask-b > * { margin: 0 0 8px; } .ask-b > :last-child { margin-bottom: 0; }
.ask-b .tc-target, .ab-code { padding: 8px 10px; background: var(--bg-terminal); color: #E8EAED; border-radius: var(--radius-sm);
  font: calc(13px * var(--fz, 1))/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
.ab-table { white-space: pre; overflow: auto hidden; overflow-wrap: normal; } .ab-code span { display: block; } .ab-code .add { color: #7EE2A0; } .ab-code .del { color: #FF9E97; }
.ask-b .ab-f { overflow-wrap: anywhere; } .ask-b .ab-f small { display: inline; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); } .ask-b .ab-f + .ab-text, .ask-b .ab-f + .ab-code { margin-top: -4px; }
.ab-text { white-space: pre-wrap; overflow-wrap: anywhere; } .ab-cut { display: flex; gap: 8px; margin: 0 0 8px; color: var(--text-primary); font-size: calc(14px * var(--fz, 1)); font-weight: 600; line-height: 1.4; } .ab-cut .i { flex: none; color: var(--status-approval); } .s-ask .ab-cut, .s-yc .ab-cut { margin: 8px 0 0; }
.ask-read .ab-cut { margin: 0 0 12px; font-size: calc(15px * var(--fz, 1)); }
.ab-read { display: inline-flex; align-items: center; gap: 6px; width: auto; min-height: 44px; margin: 0 0 4px; padding: 6px 2px; border: 0; background: none;
  color: var(--text-primary); font: inherit; font-size: calc(14px * var(--fz, 1)); font-weight: 600; text-decoration: underline; text-underline-offset: 3px; cursor: pointer; }
.ab-read .i { width: 18px; height: 18px; flex: none; }
.ask-read .sheet { display: flex; flex-direction: column; overflow: hidden; max-height: 94%; } .ask-read .sheet > *, .ask-read .sheet::before { flex: none; }
.ask-read .sheet.hp > h3:first-of-type { white-space: normal; overflow: visible; overflow-wrap: anywhere; min-height: 32px; } .ask-read .ar-from { margin: -4px 16px 6px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.ask-read .ar-b { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 4px 16px 12px; -webkit-user-select: text; user-select: text; }
.ask-read .ask-b { max-height: none; overflow: visible; font-size: calc(16px * var(--fz, 1)); line-height: 1.5; }
.ask-read .ab-text { margin-bottom: 10px; } .ask-read .ar-q { margin: 0 0 14px; font-size: calc(17px * var(--fz, 1)); font-weight: 600; line-height: 1.45; white-space: pre-line; overflow-wrap: anywhere; }
.ask-read .note { margin: 10px 0 0; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.ask-read .sheet .s-notes { margin: 12px 0 0; padding: 0 0 0 18px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.ask-read .ar-go { padding: 10px 16px; border-top: 1px solid var(--border-subtle); } .ask-read .ar-go .scn-opts { margin: 0; } .ask-read .ar-go .note { margin: 0; }
.ask-read .ar-go .ar-opts { max-height: 34dvh; overflow: auto; margin: 0 0 10px; }
.sheet.s-sheet .scn-opt.big { display: flex; align-items: flex-start; gap: 10px; width: 100%; margin: 0 0 8px; padding: 10px 14px; border-radius: var(--radius-sm); text-align: left; white-space: normal; overflow-wrap: anywhere; font-size: calc(15px * var(--fz, 1)); }
.ask-read .scn-opt.big small { display: block; margin-top: 2px; color: var(--text-secondary); font-size: calc(14px * var(--fz, 1)); font-weight: 400; line-height: 1.4; white-space: pre-line; }
.ask-read .scn-opt.yes { background: var(--accent-primary); border-color: var(--accent-primary); color: var(--on-accent); } .ask-read .scn-opt:disabled { opacity: .55; }
@media (min-width: 900px) { .ask-read .sheet { width: min(720px, 100%); max-width: none; max-height: min(86vh, 900px); } }
.ask.tc .tc-row { display: flex; gap: 8px; min-width: 0; }
.ask.tc .tc-row button.opt { width: auto; min-width: 0; flex: 1 1 0; justify-content: center; margin: 0; font-weight: 500; }
.ask.tc .tc-row button.opt.tc-more { flex: 0 0 auto; font-weight: 400; }
.ask.tc button.opt.tc-yes { background: var(--accent-primary); color: var(--on-accent); border-color: var(--accent-primary); }
.ask.tc .tc-rest { margin-top: 8px; }
.ask.tc .tc-rest small, .ask.cc small { display: block; color: var(--text-secondary); font-weight: 400; }
.ask.cc .cc-d { margin: 0 0 10px; color: var(--text-secondary); font-size: calc(14px * var(--fz, 1)); white-space: pre-line; overflow-wrap: anywhere; }
/* длинный вопрос прокручивается сам, варианты под ним видны; лента и поле ввода остаются на экране (владелец 20.12) */
.ask.cc { max-height: min(60dvh, 640px); overflow: auto; overscroll-behavior: contain; } .kb .ask.cc { max-height: 34dvh; }
.ask.cc .q { max-height: 30dvh; overflow: auto; } .ask.cc .q span { white-space: pre-line; overflow-wrap: anywhere; min-width: 0; }
.ask.cc #askTip { position: sticky; bottom: -14px; margin: 8px -14px -14px; padding: 8px 14px 12px; background: var(--bg-surface); }
.ask.cc button.opt.pri { background: var(--accent-primary); border-color: var(--accent-primary); color: var(--on-accent); }
.ask.cc button.opt.pri small { color: inherit; }
.ask.cc button.opt b.cc-box, .ask-read b.cc-box { flex: none; width: 22px; height: 22px; min-width: 22px; display: grid; place-items: center;
  border: 1.5px solid var(--field-border); border-radius: var(--radius-sm); font-size: 14px; line-height: 1; }
.ask.cc button.opt[aria-checked="true"] b.cc-box, .ask-read [aria-checked="true"] b.cc-box { background: var(--accent-primary); border-color: var(--accent-primary); color: var(--on-accent); }
.ask.cc button.opt.l2 { border-style: dashed; }
.ask.cc button.opt.cc-esc { color: var(--text-secondary); justify-content: center; }`;
document.head.append(css);

Object.assign(window, { toolCard: tcRender, toolCardHuman: tcHuman });
