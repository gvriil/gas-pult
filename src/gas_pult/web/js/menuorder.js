// «Изменить порядок» у меню и подменю (У2, владелец 19.12): перетаскивание и кнопки ↑ ↓ (для телефона); порядок — у каждого
// свой (/api/prefs → menu_order), «Вернуть как было» убирает свою расстановку. Часть по требованию: открывается из sheet().

const STYLE = `
.sheet.ord { padding-bottom: 8px; }
.ord-hint { margin: 2px 16px 8px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.ord-row { display: flex; align-items: center; gap: 8px; margin: 0 8px 4px; padding: 4px 4px 4px 8px; min-height: 48px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface); }
.ord-row.drag { opacity: .5; } .ord-row.over { border-color: var(--accent-primary); box-shadow: inset 0 0 0 1px var(--accent-primary); }
.ord-row .grip { flex: none; color: var(--text-muted); cursor: grab; touch-action: none; display: grid; place-items: center; width: 28px; height: 40px; }
.ord-row .t { flex: 1; min-width: 0; overflow-wrap: anywhere; font-size: calc(14px * var(--fz, 1)); }
.ord-row .icon-btn { flex: none; min-width: 44px; min-height: 44px; }
.ord-sep { margin: 10px 16px 4px; color: var(--text-secondary); font-size: calc(12px * var(--fz, 1)); font-weight: 600; }
.ord-acts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin: 12px 16px 4px; }
.ord-acts .btn { margin: 0; }
`;
if (typeof document !== "undefined" && !document.getElementById("ordCss")) {
  const s = document.createElement("style"); s.id = "ordCss"; s.textContent = STYLE; document.head.append(s);
}

export function edit(title, items, closeLabel, orig = items, opt = {}) {
  const mkey = opt.key || title;                                  // стабильный ключ меню (id), а не показанное название
  const rows = items.map((it) => ({ it, key: menuFixed(it) ? null : menuKey(it) }));       // порядок — только у пунктов; заголовки и разделители стоят на месте
  const bg = document.createElement("div"); bg.className = "sheet-bg";
  bg.innerHTML = `<div class="sheet ord hp" role="dialog" aria-labelledby="ordT"><h3 id="ordT"></h3><p class="ord-hint"></p><div class="ord-list"></div>
    <div class="ord-acts"><button type="button" class="btn ghost" data-reset></button><button type="button" class="btn" data-done></button></div></div>`;
  bg.querySelector("#ordT").textContent = title;
  bg.querySelector(".ord-hint").textContent = L("menu.order.hint", "Перетащите пункт или нажмите ↑ ↓. Порядок запомнится только у вас.");
  bg.querySelector("[data-reset]").textContent = L("menu.order.reset", "Вернуть как было");
  bg.querySelector("[data-done]").textContent = L("menu.order.done", "Готово");
  const list = bg.querySelector(".ord-list");
  let dragIdx = -1;
  const sib = (i, d) => { for (let j = i + d; j >= 0 && j < rows.length; j += d) { if (rows[j].key === null) return -1; return j; } return -1; };
  const paint = () => {
    list.replaceChildren();
    rows.forEach((r, i) => {
      if (r.key === null) {
        if (r.it.head) { const h = document.createElement("div"); h.className = "ord-sep"; h.textContent = r.it.head; list.append(h); }
        return;
      }
      const row = document.createElement("div"); row.className = "ord-row"; row.draggable = true; row.dataset.i = i;
      row.innerHTML = `<span class="grip" aria-hidden="true">${ic("grip")}</span><span class="t"></span>
        <button type="button" class="icon-btn" data-up aria-label="${esc(L("menu.up", "Выше"))}" title="${esc(L("menu.up", "Выше"))}">${ic("up", "s16")}</button>
        <button type="button" class="icon-btn" data-down aria-label="${esc(L("menu.down", "Ниже"))}" title="${esc(L("menu.down", "Ниже"))}">${ic("down", "s16")}</button>`;
      row.querySelector(".t").textContent = clean(r.it.label);
      row.querySelector("[data-up]").disabled = sib(i, -1) < 0; row.querySelector("[data-down]").disabled = sib(i, 1) < 0;
      list.append(row);
    });
  };
  const swap = (i, d) => { const j = sib(i, d); if (j < 0) return; [rows[i], rows[j]] = [rows[j], rows[i]]; paint(); };
  list.addEventListener("click", (e) => {
    const row = e.target.closest(".ord-row"), b = e.target.closest("button"); if (!row || !b) return;
    haptic("selectionChanged"); swap(+row.dataset.i, b.hasAttribute("data-up") ? -1 : 1);
  });
  list.addEventListener("dragstart", (e) => { const row = e.target.closest(".ord-row"); if (!row) return; dragIdx = +row.dataset.i; row.classList.add("drag"); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(dragIdx)); });
  list.addEventListener("dragover", (e) => { const row = e.target.closest(".ord-row"); if (!row || dragIdx < 0) return; e.preventDefault(); list.querySelectorAll(".over").forEach((x) => x.classList.remove("over")); row.classList.add("over"); });
  list.addEventListener("drop", (e) => {
    const row = e.target.closest(".ord-row"); if (!row || dragIdx < 0) return; e.preventDefault();
    const to = +row.dataset.i; let ok = to !== dragIdx; const step = to > dragIdx ? 1 : -1;
    for (let k = dragIdx; ok && k !== to; k += step) if (rows[k + step].key === null) ok = false;   // через заголовок — нельзя
    if (ok) { const [m] = rows.splice(dragIdx, 1); rows.splice(to, 0, m); }
    dragIdx = -1; paint();
  });
  list.addEventListener("dragend", () => { dragIdx = -1; paint(); });
  const finish = async (reset) => {
    const labels = rows.filter((r) => r.key !== null).map((r) => r.key);
    const o = menuOrder(); if (reset) delete o[mkey]; else o[mkey] = labels;
    try { if (!DEMO && meta) await api("/api/prefs", { menu_order: { [mkey]: reset ? null : labels } }); }
    catch (err) { toast(err.message || T("s.fail"), 4000); }
    bg.remove(); if (opt.pop) return toast(reset ? L("menu.order.reset.done", "Порядок сброшен") : L("menu.order.saved", "Порядок сохранён"), 2500);
    sheet(title, reset ? orig : rows.map((r) => r.it), closeLabel, mkey);
  };
  bg.addEventListener("click", (e) => {
    if (e.target.closest("[data-done]")) return finish(false);
    if (e.target.closest("[data-reset]")) return finish(true);
    if (e.target === bg) { bg.remove(); if (!opt.pop) sheet(title, orig, closeLabel, mkey); }
  });
  paint(); document.body.append(bg);
}
