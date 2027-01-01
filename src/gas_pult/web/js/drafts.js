// Черновики действий коннекторов в «Ждут вашего Да» (drafts.py, штаб 21.11): МойСклад, Битрикс24, WB, Ozon, почта,
// календарь, Мак. Агент сам ничего не меняет в сервисе — он готовит черновик; человек решает здесь:
// «Да» — отметка ровно этому черновику, и в чат, откуда он пришёл, уходит «выполни»; «Изменить» — правка полного текста
// прямо в карточке (черновик не трогается; «Попросить агента переделать» шлёт правку в чат и только потом снимает
// черновик; «Отмена» возвращает всё как было; поле ввода чата не затирается); «Нет» — черновик снимается. Видно только свои черновики (владельца или
// своего пространства) — это проверяет сервер.
// После «Да» карточка не пропадает молча (пилот, Н2–Н4): «Подтверждено — ждёт агента», «Выполняется», «Выполнено»,
// «Не удалось: … — Повторить» (сутки, поле ``recent``); «Да» истекло или потеряно после перезапуска — пояснение.

const SVC = { moysklad: "МойСклад", bitrix24: "Битрикс24", wildberries: "Wildberries", ozon: "Ozon", mail: "Почта",
  cal: "Календарь", tgbiz: "Telegram для бизнеса", cdek: "СДЭК", docs: "Документы", mac: "Компьютер",
  telegram: "Telegram", tgself: "Telegram", signal: "Signal", whatsapp: "WhatsApp", max: "MAX", maxweb: "MAX", vk: "VK",
  notion: "Notion", amocrm: "amoCRM" };
let list = [], recent = [], at = 0, busy = false, lost = "";
const STALE = 15 * 60;                          // «выполняется» дольше 15 минут — итог неизвестен

export const svcName = (s) => SVC[s] || s;
export const waiting = () => groups();       // что ждёт «Да» сейчас (полный режим: блок «Ждут вашего «Да»», js не копит свой список)
export const recents = () => recent.slice();

// Блок в чате не должен закрывать ленту (владелец 20.12, 23:56): по умолчанию — одна строка «Ждут «Да»: N», раскрывается
// нажатием; открыт сам, только если ждёт черновик из этого чата. Выполненное в чате не показываем (оно — в истории),
// «Итог неизвестен» — одной строкой с «Скрыть» (флаг у человека: данные на сервере остаются), дубли схлопнуты.
const FOLD = "gp.fold.yes", HID = "gp.hide.yes";
const folded = (auto) => { try { const v = localStorage.getItem(FOLD); return v == null ? auto : v === "1"; } catch (e) { return auto; } };
const fold = (now) => { try { localStorage.setItem(FOLD, now ? "0" : "1"); } catch (e) { /* без памяти — на этот раз */ } };
const hidden = () => { try { return new Set(JSON.parse(localStorage.getItem(HID) || "[]")); } catch (e) { return new Set(); } };
const hide = (keys) => { try { localStorage.setItem(HID, JSON.stringify([...new Set([...hidden(), ...keys])].slice(-200))); } catch (e) { /* без памяти */ } };
const uniq = (items) => { const seen = new Set(); return items.filter((d) => { const k = d.svc + "|" + (d.summary || d.action); return seen.has(k) ? false : (seen.add(k), true); }); };
const dupKey = (d) => [d.svc, d.head ?? d.summary ?? d.action ?? "", d.text || "", d.to_id || "", d.w || "", d.reply_to || ""].join("|");
// Итог «Да» — только с сервера (recent в /api/drafts, по отпечатку fp: текст сообщения нигде не копится): done — «уже
// отправлено», running — «выполняется»; failed, истекло, «Да» без итога — обычная карточка. Работает на любом устройстве.
const sentOf = (d) => {
  const r = d.fp && recent.find((x) => x.fp === d.fp && (x.state === "done" || x.state === "running" || x.state === "stale"));
  return !r ? "" : isStale(r) ? "stale" : r.state;       // завис дольше 15 минут — итог неизвестен, не «выполняется»
};
const again = new Set();                                         // карточки, где «Да» уже спросили второй раз
const autos = new Set();                                         // после «Да» выполняет сама панель: агента не ждём
const doing = (d) => (d.action === "send" ? "отправляю" : "выполняю");   // событие календаря и письмо в «Черновики» никуда не уходят
const dupsOf = (d) => list.filter((x) => dupKey(x) === dupKey(d));
const unhide = (keys) => { try { const k = new Set(keys), left = [...hidden()].filter((x) => !k.has(x)); localStorage.setItem(HID, JSON.stringify(left)); } catch (e) { /* без памяти */ } };
// Одинаковые черновики (агент завёл один и тот же трижды) — одна карточка «×N»; убранные с экрана флагом (на сервере
// остаются) не показываются, «Вернуть» возвращает (владелец 26.12: «карточки дублируются, их не удалить»).
export function groups(items = list) {
  const hid = hidden(), m = new Map();
  for (const d of items) {
    if (hid.has(d.svc + ":" + d.id)) continue;
    const k = dupKey(d); if (!m.has(k)) m.set(k, []); m.get(k).push(d);
  }
  return [...m.values()].map((g) => ({ ...g[0], n: g.length, sent: sentOf(g[0]) }));
}
export const restore = () => { const n = hiddenN(); return n ? `<p class="note">Убрано с экрана на этом устройстве: ${n} <button type="button" class="linkish" data-drf-unhide>Вернуть</button></p>` : ""; };
const hiddenN = () => { const hid = hidden(); return list.filter((d) => hid.has(d.svc + ":" + d.id)).length; };
const isStale = (d) => d.state === "stale" || (d.state === "running" && d.age > STALE);

export function paint(box, cur) {                // блок полного режима: черновик из этого чата (pane) — первым и с рамкой
  if (!box) return;
  if (document.activeElement?.classList?.contains("drf-edit") && box.contains(document.activeElement)) return;   // человек правит текст — не перерисовываем
  const all = groups(), mine = all.filter((d) => d.w && d.w === cur), shown = [...mine, ...all.filter((d) => !mine.includes(d))].slice(0, 4);
  const mark = (m, rest, key) => `class="s-yc drf${mine.some((d) => d.svc + ":" + d.id === key) ? " mine" : ""}"${rest}`;
  const hid = hidden(), news = uniq(recent.filter((d) => d.state !== "done" && !hid.has(d.svc + ":" + d.id))).slice(0, 3);
  const open = !folded(!mine.length);
  const tail = news.length ? ` · итоги: ${news.length}` : "";
  const hn = hiddenN(), back = restore();
  const html = all.length || news.length || hn ? `<button type="button" class="s-lbl s-fold${open ? "" : " off"}" data-fold-yes aria-expanded="${open}">${ic("chev")}${all.length ? `Ждут «Да»: ${all.length}` : news.length ? "Итоги действий" : "Ждущих «Да» нет"}${all.length ? tail : news.length ? `: ${news.length}` : ""}</button>`
    + (open ? cards(shown).replace(/class="s-yc drf"([^>]*data-drf="([^"]+)")/g, mark)
      + (all.length > shown.length ? `<p class="note">и ещё ${all.length - shown.length} — в других чатах</p>` : "") + back + status(news) : "") : "";
  if (!box.__fold) { box.__fold = 1; box.addEventListener("click", (e) => { if (!e.target.closest("[data-fold-yes]")) return; e.stopPropagation(); fold(box.querySelector("[data-fold-yes]").classList.contains("off")); box.__h = ""; paint(box, box.__cur); }, true); }
  box.__cur = cur;
  if (box.__h !== html) { box.__h = html; box.innerHTML = html; }
  if (box.hidden !== !html) box.hidden = !html;           // тот же атрибут второй раз — тоже «изменение» для наблюдателей (опрос не дёргает шапку)
}

export async function load(force) {             // раз в 10 с достаточно: черновики появляются по ходу работы агента
  if (!force && Date.now() - at < 10000) return list;
  try { const r = await api("/api/drafts"); list = r.drafts || []; recent = r.recent || []; at = Date.now(); lost = ""; } catch (e) { lost = e.message || "нет связи"; /* нет прав или сети — нет карточек */ }
  return list;
}

const chatName = (w) => { const s = w && sessions.find((x) => x.id === w); return s ? s.title || s.name : ""; };

const FULL = 280;                               // длиннее — «Прочитать полностью»
const edits = new Map();                        // правка в карточке: ключ svc:id → текст (переживает перерисовку)
const keyOf = (d) => d.svc + ":" + d.id;
const TEXT_MAX = 20000;                         // как MAX_BODY у почты; длиннее — сервер ставит text_cut

// Что именно уйдёт: шапка (действие, имя, тема, ящик — из summary без хвоста с текстом), «Кому» с id мелко, весь текст.
// Показан не весь (text_cut) — «Да» и «Изменить» закрыты: подтверждать то, чего не видно, нельзя. В карточке — первые
// строки и кнопка «Прочитать полностью» (окно read); ``all`` — само окно: без сокращений.
function body(d, all) {
  const head = d.head ?? (d.summary || d.action || ""), t = d.text || "", big = head.length > 2 * FULL, long = !all && (big || t.length > FULL);
  const idLine = d.to_id && !head.includes(d.to_id) ? `<small class="from">Кому (id): <span class="drf-id">${esc(d.to_id)}</span></small>` : "";
  const cut = d.text_cut ? `<small class="drs-why">Текст длиннее ${TEXT_MAX} знаков — показан не весь. «Да» и «Изменить» закрыты: попросите агента сократить.</small>` : "";
  return `<small class="drf-head${long && big ? " clip" : ""}">${esc(head)}</small>${idLine}`
    + (t ? `<small class="drf-text${long ? " clip" : ""}">${esc(t)}</small>` : "")
    + (long ? `<button type="button" class="scn-opt drf-more" data-drf-more>${ic("eye")}Прочитать полностью · ${Math.max(t.length, head.length).toLocaleString("ru")} зн.</button>` : "")
    + cut;
}

function editor(d) {
  return `<small class="drf-head">${esc(d.head ?? (d.summary || d.action || ""))}</small>
    <small class="from">Правка текста. Черновик не меняется, пока вы не отправите правку агенту.</small>
    <textarea class="drf-edit" rows="8" maxlength="${TEXT_MAX}" aria-label="Текст для правки">${esc(edits.get(keyOf(d)) ?? "")}</textarea>`;
}

// Кнопки и текст одного черновика — общие у карточки и у окна «Прочитать полностью» (``all``).
function buttons(d, all) {
  const key = keyOf(d);
  if (edits.has(key)) return '<button class="scn-opt yes" type="button" data-drf-redo>Попросить агента переделать</button><button class="scn-opt" type="button" data-drf-cancel>Отмена</button>';
  return `${d.sent === "running" ? '<button class="scn-opt yes" type="button" data-drf-rest>Убрать остальные</button>'
        : d.sent ? `<button class="scn-opt yes" type="button" data-drf-rest>Убрать остальные</button><button class="scn-opt" type="button" data-drf-yes>${again.has(key) ? "Точно отправить ещё раз?" : "Да, ещё раз…"}</button>`
        : `<button class="scn-opt yes" type="button" data-drf-yes${d.text_cut ? " disabled" : ""}>Да</button><button class="scn-opt" type="button" data-drf-edit${d.text_cut ? " disabled" : ""}>Изменить</button><button class="scn-opt" type="button" data-drf-no>Нет</button>`}${all ? "" : '<button class="scn-opt quiet" type="button" data-drf-hide title="Убрать карточку с экрана только на этом устройстве. Черновик не удаляется — вернуть можно">Убрать с экрана (на этом устройстве)</button>'}`;
}
function about(d, all) {
  const ed = edits.has(keyOf(d));
  return `<b>${esc(svcName(d.svc))}</b>${ed ? editor(d) : body(d, all)}${chatName(d.w) ? `<small class="from">из чата «${esc(chatName(d.w))}»</small>` : ""}${d.expired ? '<small class="drs-why">Подтверждение истекло — нажмите «Да» ещё раз</small>' : ""}${d.sent && !ed ? `<small class="drs-why">${d.sent === "running" ? "Такое уже выполняется" : d.sent === "stale" ? "Итог неизвестен — проверьте, ушло ли" : "Такое уже отправлено"}${d.n > 1 ? ` (ещё ${d.n} таких же ждут)` : ""}. «Убрать остальные» снимет их${d.sent !== "running" ? "; «Да» повторит действие — только после второго подтверждения" : ""}</small>` : d.n > 1 && !ed ? `<small class="drs-why">×${d.n} одинаковых: «Да» подтвердит одно, «Нет» снимет все ${d.n}</small>` : ""}`;
}

export function cards(items = groups()) {
  return items.map((d) => `<div class="s-yc drf" data-drf="${esc(d.svc)}:${esc(d.id)}">${ic("warn")}<div class="t">
      ${about(d)}</div>
      <div class="scn-opts">${buttons(d)}</div></div>`).join("");
}

// «Прочитать полностью» (владелец 30.12: «нужно иметь возможность его полностью прочитать») — окно с ВСЕМ текстом, кнопки
// решения закреплены снизу. Открывается с карточки, из уведомления бота (?draft=<служба>:<id>) и по нажатию на пуш.
const css = document.createElement("style");
css.textContent = `
  .s-yc.drf .drf-more { display: inline-flex; align-items: center; gap: 6px; margin: 8px 0 0; } .drf-more .i { width: 16px; height: 16px; }
  .drf-read .sheet { display: flex; flex-direction: column; overflow: hidden; max-height: 94%; }
  .drf-read .sheet > *, .drf-read .sheet::before { flex: none; }
  .drf-read .sheet > .drf-slot { display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; }
  .drf-read .s-yc.drf { display: block; flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 4px 16px 12px; border: 0; border-radius: 0; background: none; }
  .drf-read .s-yc.drf small { font-size: calc(14px * var(--fz, 1)); line-height: 1.5; }
  .drf-read .s-yc.drf small.drf-text { margin: 10px 0 0; padding: 12px; border-radius: var(--radius-md); background: var(--bg-subtle); font-size: calc(16px * var(--fz, 1)); -webkit-user-select: text; user-select: text; }
  .drf-read .s-yc.drf textarea.drf-edit { min-height: 45vh; }
  .drf-read .drf-slot > .scn-opts { flex: none; margin: 0; padding: 10px 16px; border-top: 1px solid var(--border-subtle); }
  .drf-read .scn-opt.yes { background: var(--accent-primary); border-color: var(--accent-primary); color: var(--on-accent); }
  .drf-read .scn-opt:disabled { opacity: .5; }
  @media (min-width: 900px) { .drf-read .sheet { width: min(680px, 100%); max-height: min(86vh, 900px); } }
`;
document.head.append(css);
const blocks = new Set();                       // блоки с карточками: решение принято в окне — перерисовать и их

export async function read(key) {
  const get = () => { const d = list.find((x) => keyOf(x) === key); return d && { ...d, n: dupsOf(d).length, sent: sentOf(d) }; };
  if (!get()) await load(true);                 // пришли по ссылке: карточек на экране ещё нет
  if (!get()) {
    const r = recent.find((x) => keyOf(x) === key), st = r && (STATE[isStale(r) ? "stale" : r.state] || STATE.running)[1];
    return toast(lost ? "Черновик не загрузился: " + lost : r ? `${svcName(r.svc)}: ${st}` : "Этот черновик уже решён или снят", 5000);
  }
  document.querySelectorAll(".drf-read").forEach((x) => x.remove());
  const opener = document.activeElement;              // T705: фокус — в окно и обратно на вызвавшую кнопку
  const bg = document.createElement("div"); bg.className = "sheet-bg drf-read"; bg.dataset.help = hv("simple.details");
  bg.innerHTML = `<div class="sheet s-sheet" role="dialog" aria-modal="true" aria-label="Черновик полностью"><h3>Ждёт вашего «Да»</h3>
    <div class="drf-slot" data-drf="${esc(key)}"></div><button class="cancel" type="button" data-close>Закрыть</button></div>`;
  const slot = bg.querySelector(".drf-slot");
  const draw = () => {
    const d = get(); if (!d) return bg.remove();          // решено — окно закрывается, человек там же, где был
    slot.innerHTML = `<div class="s-yc drf"><div class="t">${about(d, true)}</div></div><div class="scn-opts">${buttons(d, true)}</div>`;
  };
  const close = () => { bg.remove(); try { opener?.isConnected && opener.focus(); } catch (e) { /* кнопки нет */ } };
  draw(); wire(slot, () => { draw(); blocks.forEach((f) => f()); });
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) close(); });
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  document.body.append(bg);
  const dlg = bg.querySelector(".sheet"); dlg.setAttribute("tabindex", "-1"); dlg.focus();
}

// Итоги после «Да»: не вопрос человеку (в счётчик «Ждут вашего Да» не входят), но видно, что стало с действием.
const STATE = {
  approved: ["wait", "Подтверждено — ждёт агента"],
  running: ["wait", "Выполняется"],
  stale: ["warn", "Итог неизвестен — проверьте в сервисе"],
  done: ["check", "Выполнено"],
  failed: ["warn", "Не удалось"],
};

// Статус отправки пишет код панели (ответ SMTP / id сообщения в чате / слежение по Message-ID), не слова модели:
// «принято сервером» ≠ «доставлено»; «доставлено» без доказательства не показываем (владелец 30.12, T696).
function sent(d) {
  let r = null;
  try { r = d.result ? JSON.parse(d.result) : null; } catch (e) { r = null; }
  if (!r || !r.status) return null;
  const dv = d.delivery || {}, ok = /^принято/.test(r.status);
  const title = dv.state === "возврат" ? "Возврат — письмо не доставлено" : dv.state === "есть ответ" ? "Есть ответ"
    : ok ? r.status.charAt(0).toUpperCase() + r.status.slice(1) : "Не подтверждено";
  const t = new Date(r.at || d.at), when = isNaN(t) ? "" : t.toLocaleString("ru", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const who = (Array.isArray(r.recipients) && r.recipients.length ? "кому: " + r.recipients.join(", ") : r.chat ? "чат " + r.chat : "")
    + (r.cc?.length ? "; копия: " + r.cc.join(", ") : "") + (r.bcc?.length ? "; скрытая копия: " + r.bcc.join(", ") : "");
  const line = [when, r.box ? "ящик " + r.box : "", who, r.message_id ? "id " + r.message_id : "",
    r.sent_copy ? "копия: " + r.sent_copy : "", dv.subject ? dv.subject : ""].filter(Boolean).join(" · ");
  return { icon: dv.state === "возврат" || !ok ? "warn" : "check", title, line };
}

export function status(items = recent) {
  const hid = hidden();
  return uniq(items.filter((d) => !hid.has(d.svc + ":" + d.id))).map((d) => {
    const st = isStale(d) ? "stale" : d.state, [icon, name] = STATE[st] || STATE.running;
    const title = st === "approved" && autos.has(keyOf(d)) ? `Подтверждено — ${doing(d)}` : name;
    const why = st === "failed" ? `: ${d.unknown ? "итог неизвестен — проверьте в сервисе, повторять нельзя. " : ""}${d.error || "сервис не принял"}` : "";
    const sd = st === "done" ? sent(d) : null;
    if (sd) return `<div class="s-yc drf drs drs-${sd.icon === "warn" ? "failed" : "done"}" data-drs="${esc(d.svc)}:${esc(d.id)}" data-sent>${ic(sd.icon)}<div class="t">
      <b>${esc(svcName(d.svc))} · ${esc(sd.title)}</b><small>${esc(sd.line)}</small></div></div>`;
    const key = `${esc(d.svc)}:${esc(d.id)}`;
    if (st === "stale") return `<div class="s-yc drf drs drs-stale" data-drs="${key}">${ic(icon)}<div class="t"><b>${esc(svcName(d.svc))} · ${esc(title)}</b></div>
      <div class="scn-opts"><button class="scn-opt" type="button" data-drs-hide>Скрыть</button></div></div>`;
    return `<div class="s-yc drf drs drs-${esc(st)}" data-drs="${key}">${ic(icon)}<div class="t">
      <b>${esc(svcName(d.svc))} · ${esc(title)}${esc(why)}</b><small>${esc(d.summary || d.action)}</small></div>
      ${st === "failed" && !d.unknown ? `<div class="scn-opts"><button class="scn-opt" type="button" data-drf-retry>${ic("refresh")}Повторить</button></div>` : ""}${st === "failed" && d.unknown ? `<div class="scn-opts"><button class="scn-opt" type="button" data-drs-hide>Проверено, скрыть</button></div>` : ""}</div>`;   // T766
  }).join("");
}

// Один обработчик на контейнер: кнопки карточек внутри него. ``after`` — перерисовать список после решения.
export function bind(root, after) {
  if (!root || root.dataset.drfBound) return;
  root.dataset.drfBound = "1";
  if (after) blocks.add(after);
  wire(root, after);
}
function wire(root, after) {
  root.addEventListener("input", (e) => {                          // набранное в правке не теряется при перерисовке
    const ta = e.target.closest?.("textarea.drf-edit"); if (ta) edits.set(ta.closest("[data-drf]").dataset.drf, ta.value);
  });
  root.addEventListener("click", async (e) => {
    const hb = e.target.closest("[data-drs-hide]");                  // «Скрыть»: флаг у человека, на сервере всё остаётся
    if (hb) { hide([hb.closest("[data-drs]").dataset.drs]); return after?.(); }
    const r = e.target.closest("[data-drf-retry]"), rc = r?.closest("[data-drs]");
    if (r && rc && !busy) return retry(rc, after);
    const un = e.target.closest("[data-drf-unhide]");
    if (un) { unhide(list.map((d) => d.svc + ":" + d.id)); return after?.(); }
    const hd = e.target.closest("[data-drf-hide]");
    if (hd) { const [hs, hi] = hd.closest("[data-drf]").dataset.drf.split(":"), hr = list.find((x) => x.id === hi && x.svc === hs);
      if (hr) { hide(dupsOf(hr).map((x) => x.svc + ":" + x.id)); toast("Убрал с экрана на этом устройстве — черновик не удалён, «Вернуть» внизу блока", 4000); } return after?.(); }
    const more = e.target.closest("[data-drf-more]");              // «Прочитать полностью» — окном, а не внутри блока
    if (more) return read(more.closest("[data-drf]").dataset.drf);
    const pick = e.target.closest("[data-drf-edit], [data-drf-cancel], [data-drf-redo]");
    if (pick) {
      const pc = pick.closest("[data-drf]"), [ps, pi] = pc.dataset.drf.split(":"), pd = list.find((x) => x.id === pi && x.svc === ps);
      if (!pd || busy) return;
      const key = keyOf(pd);
      if (pick.hasAttribute("data-drf-edit")) { edits.set(key, pd.text || pd.summary || pd.action || ""); after?.(); return; }
      if (pick.hasAttribute("data-drf-cancel")) { edits.delete(key); after?.(); return; }
      return redo(pd, pc.querySelector("textarea.drf-edit")?.value ?? edits.get(key) ?? "", after);
    }
    const b = e.target.closest("[data-drf-yes], [data-drf-no], [data-drf-rest]"), card = b?.closest("[data-drf]");
    if (!b || !card || busy) return;
    const [svc, id] = card.dataset.drf.split(":"), d = list.find((x) => x.id === id && x.svc === svc);
    if (!d) return;
    if (b.hasAttribute("data-drf-yes") && sentOf(d) && !again.has(keyOf(d))) { again.add(keyOf(d)); return after?.(); }   // повтор уже подтверждённого — со вторым вопросом
    busy = true; card.querySelectorAll("button").forEach((x) => (x.disabled = true));
    try {
      if (b.hasAttribute("data-drf-yes")) { decided(d, await yes(d), after); again.delete(keyOf(d)); }
      else {
        const gone = dupsOf(d);                                  // одинаковые — «Нет» снимает все (в карточке сказано «×N»)
        for (const x of gone) await api("/api/drafts/no", { svc: x.svc, id: x.id });
        list = list.filter((x) => !gone.includes(x));
        toast(gone.length > 1 ? `Убрал ${gone.length} одинаковых: агент это делать не будет` : "Убрал: агент это делать не будет", 3000);
        load(true).then(() => after?.());
      }
    } catch (err) {
      toast("Не вышло: " + err.message, 4500); card.querySelectorAll("button").forEach((x) => (x.disabled = false));
    } finally { busy = false; after?.(); }
  });
}

// «Да» принято: карточка — из «ждут» в итоги, что стало с действием — с сервера. Выполняет сама панель (auto) — итог
// через пару секунд: спрашиваем ещё дважды, а не ждём общего опроса.
function decided(d, auto, after) {
  if (auto) autos.add(keyOf(d));
  list = list.filter((x) => x !== d);
  recent = [{ ...d, state: "approved", age: 0, expired: false }, ...recent];
  for (const ms of auto ? [0, 2000, 6000] : [0]) setTimeout(() => load(true).then(() => after?.()), ms);
}

// «Повторить» — то же решение о том же тексте: второе «Да» не спрашиваем (владелец 01.01: «один раз подтвердил — этого
// достаточно»). Текст стал другим (отпечаток fp), такое же уже ушло или «Да» не прошло — обычная карточка ждёт «Да».
async function retry(card, after) {
  const key = card.dataset.drs, [svc, id] = key.split(":"), was = recent.find((x) => keyOf(x) === key);
  busy = true; card.querySelectorAll("button").forEach((x) => (x.disabled = true));
  try {
    await api("/api/drafts/retry", { svc, id });
    await load(true);
    const d = list.find((x) => keyOf(x) === key);
    if (!d || d.text_cut || sentOf(d) || d.fp !== was?.fp) toast("Черновик снова ждёт вашего «Да»", 3000);
    else decided(d, await yes(d), after);
  } catch (err) {
    toast("Не вышло: " + err.message, 4500); card.querySelectorAll("button").forEach((x) => (x.disabled = false));
  } finally { busy = false; after?.(); }
}

async function yes(d) {
  haptic("impactOccurred", "medium");
  const r = await api("/api/drafts/yes", { svc: d.svc, id: d.id });
  if (r?.auto) { toast(`Подтверждено — ${doing(d)}; итог появится здесь`, 3500); return true; }   // выполняет сама панель
  await tell(d);
  return false;
}

// «Да» уже записано, выполняет агент: в его чат уходит «Выполни его» — второй раз человек ничего не пишет (владелец 01.01).
// Чата нет или сообщение не прошло — говорим, что написать. Этим же путём идёт «Да» на экране «Компьютеры» (bridge.js).
export async function tell(d) {
  const say = `Напишите агенту: «выполни черновик ${d.id}»`;
  if (!d.w) return toast(`Подтверждено. ${say}`, 6000);
  try {
    await api("/api/send", { w: d.w, text: `Да — черновик ${d.id} (${svcName(d.svc)}: ${d.summary || d.action}) подтверждён в пульте. Выполни его.` });
    toast("Подтверждено — агент выполнит и напишет в чате", 3000);
  } catch (e) { toast(`Подтверждено, но в чат не дошло: ${e.message}. ${say}`, 8000); }
}

// «Попросить агента переделать»: весь исправленный текст — в чат агента; черновик снимается только после того,
// как сообщение ушло. Поле ввода чата не трогаем (то, что человек уже набрал, остаётся). «Да» к новой версии — отдельно.
async function redo(d, text, after) {
  const t = String(text || "").trim();
  if (!t) return toast("Напишите, что исправить", 3000);
  const key = keyOf(d);
  busy = true;
  try {
    if (!(d.w && sessions.some((x) => x.id === d.w))) {
      try { await navigator.clipboard.writeText(t); } catch (e) { /* без буфера — только подсказка */ }
      return toast("Чат этого черновика не открыт: текст правки скопирован, черновик остался как был", 6000);
    }
    try {
      await api("/api/send", { w: d.w, text: `Черновик ${d.id} (${svcName(d.svc)}) не отправляю. Сделай новый черновик с этим текстом — моя правка, ничего не сокращай:\n\n${t}` });
    } catch (err) {
      return toast("Не вышло. " + errText(err, "Повторите") + " Черновик остался как был.", 4500);   // правка не ушла — всё цело
    }
    edits.delete(key);
    try {
      await api("/api/drafts/no", { svc: d.svc, id: d.id });
      list = list.filter((x) => x !== d);
      toast("Отправил правку агенту — новый черновик придёт сюда", 4000);
    } catch (err) {                                  // правка уже у агента, а старый черновик не снялся: не отправляйте дубль
      toast("Правка ушла агенту, но старый черновик не снялся — нажмите «Нет» на нём, чтобы не ушло два письма", 8000);
    }
  } finally { busy = false; after?.(); }
}
