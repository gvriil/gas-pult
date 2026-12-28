// «Возможные совпадения» (T609, PR 3): одни и те же люди в разных каналах и в почте. Сервер — hub/match.py
// (/api/hub/matches, /api/hub/match): «Точно» (один телефон или почта), «Вероятно» (то же ФИО, краткое имя, латиница, ник,
// телефон из подписи), «Возможно, тёзки» (то же ФИО при разных телефонах). Объединяет только человек: галочки → предпросмотр
// → «Объединить»; ничего не удаляется, «Отменить» возвращает как было, «Разные люди» запоминается. Телефоны и адреса на
// экран не выводятся — только имена и причина. Открытие: ``part("hubmatch").then((m) => m.open())``.

const tr = (ru, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : ru);

const css = document.createElement("style");
css.textContent = `
.hm-note { margin: 0 0 10px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.hm-h { display: flex; gap: 8px; align-items: center; justify-content: space-between; margin: 14px 0 6px; }
.hm-h b { font-size: calc(14px * var(--fz, 1)); }
.hm-r { display: grid; grid-template-columns: 44px minmax(0, 1fr); align-items: start; padding: 4px 10px 4px 4px; margin: 0 0 6px;
  border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); }
.hm-r .ck { grid-row: 1 / 3; display: flex; align-items: center; justify-content: center; min-height: 44px; cursor: pointer; }
.hm-r .ck input { width: 24px; height: 24px; margin: 0; }
.hm-r .t { display: block; min-width: 0; padding: 10px 0 2px; overflow-wrap: anywhere; cursor: pointer; }
.hm-r .t b { font-weight: 600; } .hm-r .t small { display: block; color: var(--text-secondary); }
.hm-r .no { grid-column: 2; justify-self: start; min-height: 44px; padding: 0 4px; border: 0; background: transparent; color: var(--text-secondary);
  font: inherit; font-size: calc(12px * var(--fz, 1)); text-decoration: underline; }
.hm-bar { position: sticky; bottom: 0; padding: 10px 0 2px; background: var(--bg-surface); }
.hm-bar .btn { width: 100%; }
.hm-ch { display: inline-block; margin-left: 4px; padding: 0 6px; border-radius: var(--radius-pill); background: var(--bg-subtle);
  font-size: calc(11px * var(--fz, 1)); color: var(--text-secondary); }
.hm-head { display: flex; align-items: center; gap: 6px; padding: 6px 116px 0 6px; }
.hm-head h3 { margin: 0; padding: 0; flex: 1; min-width: 0; text-transform: none; letter-spacing: normal; font-size: 18px; font-weight: 600; color: var(--text-primary); }
.hm-back { flex: none; width: 44px; height: 44px; min-width: 44px; min-height: 44px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-primary); display: grid; place-items: center; cursor: pointer; }
.hm-back:hover { background: var(--bg-subtle); }
`;
document.head.append(css);

const SVC = { whatsapp: "WhatsApp", telegram: "Telegram", max: "MAX", maxweb: "MAX", signal: "Signal", vk: "VK", mail: "Почта" };
const LEVELS = [["exact", "Точно", "Exactly", "Один телефон или одна почта. Всё равно посмотрите список.", "Same phone or email. Still, look through the list."],
  ["probable", "Вероятно", "Probably", "Похоже на одного человека — проверьте по причине.", "Looks like one person — check the reason."],
  ["namesake", "Возможно, тёзки", "Maybe namesakes", "Имя то же, а телефоны разные — скорее разные люди.", "Same name, different phones — probably different people."]];

const DEMO_DATA = {
  exact: [{ a: { key: "max|1", name: "Анна Королёва", entity: "", refs: [["max", "1"]] }, b: { key: "mail|anna@example.org", name: "Anna K.", entity: "", refs: [["mail", "anna@example.org"]] }, level: "exact", why: "та же почта" }],
  probable: [{ a: { key: "telegram|2", name: "Костя Иванов", entity: "", refs: [["telegram", "2"]] }, b: { key: "whatsapp|3@lid", name: "Константин Иванов", entity: "", refs: [["whatsapp", "3@lid"]] }, level: "probable", why: "то же ФИО, имя в краткой форме" }],
  namesake: [{ a: { key: "max|4", name: "Иван Петров", entity: "", refs: [["max", "4"]] }, b: { key: "telegram|5", name: "Иван Петров", entity: "", refs: [["telegram", "5"]] }, level: "namesake", why: "возможно, тёзки: ФИО то же, телефоны разные" }],
  counts: { exact: 1, probable: 1, namesake: 1 } };

const call = async (path, body) => (typeof DEMO !== "undefined" && DEMO ? demo(path, body) : api(path, body));
let demoDone = new Set();
function demo(path, body) {
  if (path.startsWith("/api/hub/matches")) {
    const d = JSON.parse(JSON.stringify(DEMO_DATA));
    for (const k of ["exact", "probable", "namesake"]) d[k] = d[k].filter((p) => !demoDone.has(p.a.key + "+" + p.b.key));
    d.counts = { exact: d.exact.length, probable: d.probable.length, namesake: d.namesake.length };
    return Promise.resolve(d);
  }
  if (path === "/api/hub/signals") return Promise.resolve({ signals: 0, by_kind: {} });
  const ps = (body.pairs || []).map((p) => p.join("+"));
  if (body.act === "preview") return Promise.resolve({ items: ps.map((k) => ({ a: "Анна К.", b: "Anna K.", level: "exact", why: "та же почта", act: "new", moves: 2, key: k })) });
  if (body.act === "merge") { ps.forEach((k) => demoDone.add(k)); return Promise.resolve({ done: ps.map((k) => ({ keys: k.split("+"), act: "new" })), skipped: [], undo: ps.map((k) => ({ op: "archive", id: k })) }); }
  if (body.act === "undo") { demoDone = new Set(); return Promise.resolve({ undone: (body.undo || []).length }); }
  if (body.act === "different") { ps.forEach((k) => demoDone.add(k)); return Promise.resolve({ marked: ps.length }); }
  return Promise.resolve({});
}

const chans = (c) => [...new Set(c.refs.map((r) => SVC[r[0]] || r[0]))].map((n) => `<span class="hm-ch">${esc(n)}</span>`).join("");
const keyOf = (p) => p.a.key + "\u0001" + p.b.key;

export async function open() {
  const bg = sSheet("int.messengers", tr("Возможные совпадения", "Possible matches"), `<div id="hmBox"><div class="ib-empty">${tr("Ищу совпадения…", "Looking for matches…")}</div></div>`,
    (b, sh) => onClick(b, sh), tr("Закрыть", "Close"));
  bg.classList.add("hm-sheet");
  const h3 = bg.querySelector(".sheet > h3");
  if (h3) {
    const hd = document.createElement("div"); hd.className = "hm-head";
    hd.innerHTML = `<button type="button" class="hm-back" data-close aria-label="${esc(tr("Назад", "Back"))}" title="${esc(tr("Назад", "Back"))}">${ic("back")}</button>`;
    h3.before(hd); hd.append(h3);
  }
  const box = bg.querySelector("#hmBox");
  let data = null;
  const picked = new Set();
  const all = () => LEVELS.flatMap(([lv]) => data[lv] || []);

  const paint = () => {
    const total = all().length;
    box.innerHTML = `<p class="hm-note">${tr("Пульт нашёл людей, которые, похоже, есть в нескольких каналах. Объединяет только человек; ничего не удаляется, объединение можно отменить.",
      "The panel found people who seem to be in several channels. Only you merge; nothing is deleted, and a merge can be undone.")}</p>`
      + (total ? LEVELS.map(([lv, ru, en, hintRu, hintEn]) => {
        const items = data[lv] || [];
        if (!items.length) return "";
        const head = `<div class="hm-h"><b>${tr(ru, en)} · ${items.length}</b>${lv === "exact" ? `<button type="button" class="btn quiet sm" data-all="exact">${tr("Выбрать все", "Select all")}</button>` : ""}</div>
          <p class="hm-note" style="margin-top:-2px">${tr(hintRu, hintEn)}</p>`;
        const rows = items.map((p, n) => `<div class="hm-r"><label class="ck"><input type="checkbox" id="hm${lv}${n}" data-k="${esc(keyOf(p))}" ${picked.has(keyOf(p)) ? "checked" : ""}></label>
            <label class="t" for="hm${lv}${n}"><b>${esc(p.a.name || "—")}</b>${chans(p.a)} ↔ <b>${esc(p.b.name || "—")}</b>${chans(p.b)}<small>${esc(p.why)}</small></label>
            <button type="button" class="no" data-diff="${esc(keyOf(p))}">${tr("Разные люди", "Different people")}</button></div>`).join("");
        return lv === "namesake" ? `<details>${`<summary class="hm-h"><b>${tr(ru, en)} · ${items.length}</b></summary>`}<p class="hm-note">${tr(hintRu, hintEn)}</p>${rows}</details>` : head + rows;
      }).join("")
        : `<div class="ib-empty">${tr("Совпадений не нашлось. Подключите ещё каналы (MAX, Telegram, почту) — и посмотрите снова.", "No matches found. Connect more channels (MAX, Telegram, mail) and look again.")}</div>`)
      + `<div class="hm-bar"><button type="button" class="btn" data-go ${picked.size ? "" : "disabled"}>${tr("Объединить выбранные", "Merge selected")}${picked.size ? " (" + picked.size + ")" : ""}</button></div>`;
    box.querySelectorAll("input[data-k]").forEach((i) => { i.onchange = () => { i.checked ? picked.add(i.dataset.k) : picked.delete(i.dataset.k); paint(); }; });
  };

  const pairsOf = (ks) => [...ks].map((k) => k.split("\u0001"));
  const load = async (collect) => {
    try {
      if (collect) await call("/api/hub/signals", {});
      data = await call("/api/hub/matches");
      picked.clear(); paint();
    } catch (e) {
      box.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(errText(e, tr("Совпадения не загрузились", "Matches did not load")))}</span></div>
        <button type="button" class="btn ghost" data-retry style="margin-top:10px">${tr("Повторить", "Retry")}</button>`;
    }
  };

  async function onClick(b) {
    if (b.hasAttribute("data-retry")) { box.innerHTML = `<div class="ib-empty">${tr("Ищу совпадения…", "Looking for matches…")}</div>`; return load(true); }
    if (b.dataset.all) { (data.exact || []).forEach((p) => picked.add(keyOf(p))); return paint(); }
    if (b.dataset.diff) {
      try { await call("/api/hub/match", { act: "different", pairs: pairsOf([b.dataset.diff]) }); toast(tr("Запомнил: это разные люди", "Noted: different people")); await load(false); }
      catch (e) { toast(errText(e, tr("Не получилось", "Failed")), 4000); }
      return;
    }
    if (b.hasAttribute("data-go")) return askMerge();
  }

  async function askMerge() {
    const pairs = pairsOf(picked);
    let pv;
    try { pv = (await call("/api/hub/match", { act: "preview", pairs })).items; } catch (e) { return toast(errText(e, tr("Не получилось", "Failed")), 4000); }
    const okItems = pv.filter((x) => !x.error);
    const sh = document.createElement("div"); sh.className = "sheet-bg hm-sheet";
    const line = (x) => `<div class="hm-r"><span class="t"><b>${esc(x.a)}</b> + <b>${esc(x.b)}</b><small>${esc({ merge: tr("два человека станут одним", "two people become one"), link: tr("чат добавится к человеку", "the chat is added to the person"), new: tr("появится один человек с двумя каналами", "one person with two channels appears") }[x.act] || "")}${x.moves ? " · " + tr("каналов: ", "channels: ") + x.moves : ""}</small></span></div>`;
    sh.innerHTML = `<div class="sheet" role="dialog" aria-label="${esc(tr("Объединить", "Merge"))}"><div class="hm-head"><button type="button" class="hm-back" data-close aria-label="${esc(tr("Назад", "Back"))}" title="${esc(tr("Назад", "Back"))}">${ic("back")}</button><h3>${tr("Объединить выбранных?", "Merge the selected?")}</h3></div>
      <div class="s-body">${okItems.map(line).join("") || `<div class="ib-empty">${tr("Эти предложения уже не актуальны.", "These suggestions are out of date.")}</div>`}
      ${pv.length > okItems.length ? `<p class="hm-note">${tr("Пропущено устаревших: ", "Skipped out of date: ")}${pv.length - okItems.length}</p>` : ""}
      <p class="hm-note">${tr("Ничего не удаляется. Сразу после объединения будет кнопка «Отменить».", "Nothing is deleted. Right after merging there is an Undo button.")}</p></div>
      <div class="row2"><button class="btn ghost" type="button" data-close>${tr("Отмена", "Cancel")}</button><button class="btn" type="button" id="hmYes" ${okItems.length ? "" : "disabled"}>${tr("Объединить", "Merge")}</button></div></div>`;
    document.body.append(sh);
    sh.addEventListener("click", (e) => { if (e.target === sh || e.target.closest("[data-close]")) sh.remove(); });
    sh.querySelector("#hmYes").onclick = (e) => busy(e.currentTarget, tr("Объединяю…", "Merging…"), async () => {
      try {
        const r = await call("/api/hub/match", { act: "merge", pairs, confirmed: true });
        sh.remove(); await load(false); done(r);
      } catch (err) { toast(errText(err, tr("Не получилось объединить", "Could not merge")), 4500); }
    });
  }

  function done(r) {
    const sh = document.createElement("div"); sh.className = "sheet-bg hm-sheet";
    sh.innerHTML = `<div class="sheet" role="dialog"><div class="hm-head"><button type="button" class="hm-back" data-close aria-label="${esc(tr("Назад", "Back"))}" title="${esc(tr("Назад", "Back"))}">${ic("back")}</button><h3>${tr("Готово", "Done")}</h3></div><div class="s-body"><p>${tr("Объединено: ", "Merged: ")}${r.done.length}${r.skipped.length ? " · " + tr("пропущено: ", "skipped: ") + r.skipped.length : ""}</p>
      <p class="hm-note">${tr("Передумали? «Отменить» вернёт всё как было.", "Changed your mind? Undo restores everything.")}</p></div>
      <div class="row2"><button class="btn ghost" type="button" id="hmUndo">${tr("Отменить", "Undo")}</button><button class="btn" type="button" data-close>${tr("Готово", "Done")}</button></div></div>`;
    document.body.append(sh);
    sh.addEventListener("click", (e) => { if (e.target === sh || e.target.closest("[data-close]")) sh.remove(); });
    sh.querySelector("#hmUndo").onclick = (e) => busy(e.currentTarget, "…", async () => {
      try { await call("/api/hub/match", { act: "undo", undo: r.undo }); sh.remove(); toast(tr("Возвращено как было", "Restored")); await load(false); }
      catch (err) { toast(errText(err, tr("Не получилось отменить", "Could not undo")), 4500); }
    });
  }

  await load(true);
}
