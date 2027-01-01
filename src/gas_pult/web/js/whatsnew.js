// «Что нового» — все обновления панели (владелец 19.12: «что обновлено, когда»): новые сверху, по дням. Данные —
// GET /api/whatsnew (whatsnew.json и фрагменты whatsnew.d/, постранично); публичный текст о продукте, без данных людей.
// Отметка «новое»: записи новее той, что человек видел при прошлом показе окна «Что нового» (store «wnPrev», см. ядро).

document.head.insertAdjacentHTML("beforeend", `<style>
  .wn { max-height: min(86vh, 760px); overflow-y: auto; }
  .wn .note { margin: 0 16px 4px; }
  .wn h4 { margin: 16px 16px 6px; font-size: calc(13px * var(--fz, 1)); font-weight: 600; color: var(--text-secondary); }
  .wn-card { margin: 0 12px 10px; padding: 12px 14px; border: 1px solid var(--border-subtle); border-radius: 12px; background: var(--bg-surface); }
  .wn-card.new { border-color: var(--accent-primary); }
  .wn-card b { display: block; margin: 0 0 6px; font-weight: 600; }
  .wn-card .chip { margin-left: 6px; vertical-align: 1px; }
  .wn-card ul { margin: 0; padding: 0 0 0 18px; color: var(--text-secondary); }
  .wn-card li { margin: 3px 0; line-height: 1.4; }
  .wn-more { margin: 4px 12px 8px; width: calc(100% - 24px); }
</style>`);

const ll = (k, ru) => (typeof LL === "function" ? LL(k, ru) : ru);   // модуль грузится и в тесте без ядра
const MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
const dayKey = (d) => d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate();

// Заголовок дня: «Сегодня», «Вчера», «17 декабря» (с годом, если не этот); нет даты — без группы
export function dayLabel(iso, now = new Date()) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || ""); if (!m) return "";
  const d = new Date(+m[1], +m[2] - 1, +m[3]), y = new Date(now); y.setDate(y.getDate() - 1);
  if (dayKey(d) === dayKey(now)) return ll("wn.today", "Сегодня");
  if (dayKey(d) === dayKey(y)) return ll("wn.yesterday", "Вчера");
  if (typeof LANG !== "undefined" && LANG === "en") return d.toLocaleDateString("en", { day: "numeric", month: "long", ...(d.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }) });
  return `${d.getDate()} ${MONTHS[d.getMonth()]}${d.getFullYear() === now.getFullYear() ? "" : " " + d.getFullYear()}`;
}

// Записи → группы по дню подряд (порядок как пришёл: новее — выше); «new» — записи выше прежней последней виденной
export function group(rows, prevId, now = new Date()) {
  const real = rows.filter((r) => !String(r.id).startsWith("lgd:"));       // карточка сборки — не запись списка (T653)
  const cut = prevId ? real.findIndex((r) => r.id === prevId) : -1;      // не нашли — никого не помечаем «новым»
  const out = [];
  rows.forEach((r) => {
    const i = real.indexOf(r);
    const label = dayLabel(r.date, now);
    let g = out[out.length - 1];
    if (!g || g.label !== label) out.push(g = { label, rows: [] });
    g.rows.push({ ...r, isNew: i < 0 ? !!r.fresh : cut > 0 && i < cut });
  });
  return out;
}

const card = (r) => `<div class="wn-card${r.isNew ? " new" : ""}"><b>${esc(r.title)}${r.version ? `<span class="chip">${esc(r.version)}</span>` : ""}${r.isNew ? `<span class="chip accent">${esc(L("wn.new", "новое"))}</span>` : ""}</b>
  <ul>${r.items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>`;

export async function open() {
  const opener = document.activeElement;              // после закрытия фокус — туда, откуда открыли (T653)
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("whatsnew");
  bg.innerHTML = `<div class="sheet wn" role="dialog" aria-modal="true" aria-label="${esc(L("wn.title", "Что нового"))}"><h3>${esc(L("wn.title", "Что нового"))}</h3>
    <p class="note row-note">${esc(L("wn.sub", "Все обновления пульта — новые сверху."))}</p><div data-wn-list></div>
    <button class="btn quiet wn-more" type="button" data-wn-more hidden>${esc(L("wn.more", "Показать ещё"))}</button>
    <button class="cancel" data-close>${esc(L("wn.close", "Закрыть"))}</button></div>`;
  document.body.append(bg);
  const close = () => { bg.remove(); try { opener?.focus?.(); } catch (e) { /* нет кнопки */ } };
  const box = bg.querySelector("[data-wn-list]"), more = bg.querySelector("[data-wn-more]");
  const prev = store("wnPrev") || "", rows = [];
  let next = 0;
  const load = async () => {
    let d; try { d = await api("/api/whatsnew?offset=" + next + "&limit=20"); }
    catch (e) {                                       // сеть упала — не пустое окно, а текст и «Повторить» (T354)
      more.hidden = true; box.innerHTML = `<p class="note row-note">${esc(LL("wn.fail", "Не загрузилось"))}: ${esc(e.message)}</p><button class="btn" type="button" data-wn-retry style="margin:0 16px;min-height:44px">${esc(LL("wn.retry", "Повторить"))}</button>`;
      return box.querySelector("[data-wn-retry]").addEventListener("click", () => { box.innerHTML = ""; load(); });
    }
    if (!rows.length) {                                // версия LGD, о которой сказала карточка обновления, — первой строкой (T430)
      const lg = meta?.lgd;
      if (lg?.tag && !d.items.some((r) => r.version === lg.label)) {
        const items = (lg.rows || []).flatMap((r) => [r.title, ...(r.items || []).slice(0, 1)].filter(Boolean)).slice(0, 8);
        const fresh = store("wnLgdSeen") !== lg.tag; store("wnLgdSeen", lg.tag);   // «новое» — только при первом показе этой сборки
        rows.push({ id: "lgd:" + lg.tag, fresh, title: L("wn.ver", "Версия") + " " + lg.label, version: lg.label, date: lg.date || "", items: items.length ? items : (lg.lines || []).slice(0, 6) });
      }
    }
    rows.push(...d.items); next = d.next;
    box.innerHTML = group(rows, prev).map((g) => (g.label ? `<h4>${esc(g.label)}</h4>` : "") + g.rows.map(card).join("")).join("")
      || `<p class="note row-note">${esc(L("wn.empty", "Пока ничего нет."))}</p>`;
    more.hidden = next == null;
  };
  more.onclick = () => busy(more, L("wn.loading", "Загружаю…"), load);
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) close(); });
  bg.addEventListener("keydown", (e) => {
    if (e.key === "Escape") return close();
    if (e.key !== "Tab") return;                       // T767: Tab не уходит за подложку
    const f = [...bg.querySelectorAll("button:not([hidden]):not([disabled]), a[href]")];
    if (!f.length) return;
    const first = f[0], last = f.at(-1);
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
  bg.querySelector(".sheet")?.setAttribute("tabindex", "-1");
  await load();
  bg.querySelector(".sheet")?.focus();                // фокус — в окно: скринридер и клавиатура начинают с него (T354)
}
