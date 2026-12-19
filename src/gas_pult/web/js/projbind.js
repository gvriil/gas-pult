// «Привязать к папке» / «Отвязать» (пакет В, §2; docs/PROJECT_IDS.md): id проекта от папки не зависит, папка — поле,
// которое можно менять. Сначала предпросмотр (что изменится, сколько чатов, не занята ли папка), потом «Привязать».
// Прежняя главная папка остаётся у проекта — её чаты по-прежнему в нём. Часть, а не ядро (из index.html).

export function open(p) {
  closePop(); navOpen(false);
  if (meta?.role !== "owner" || !p) return;
  const root = projData?.new_root || "~/projects";
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.project-bind");
  bg.innerHTML = `<div class="sheet" role="dialog" aria-labelledby="pbTitle"><h3 id="pbTitle">${p.path ? "Папка проекта" : "Привязать к папке"}</h3><div style="padding:4px 16px 0">
    <p class="note" style="margin:0 2px 8px">${p.path ? `Сейчас: <code>${esc(p.path)}</code>. ` : "У проекта нет папки: чаты начнутся, когда она появится. "}Название и чаты не меняются.</p>
    <div class="field"><label for="pbFolder">Папка <span class="opt">· в ${esc(root)}</span></label>
      <input id="pbFolder" maxlength="41" autocapitalize="off" spellcheck="false" autocomplete="off" placeholder="например, magazin"></div>
    <label class="note" style="display:flex;gap:8px;align-items:center;margin:0 2px 8px"><input type="checkbox" id="pbCreate"> создать папку, если её нет</label>
    <div id="pbPreview" class="note" aria-live="polite" style="margin:4px 2px 8px" hidden></div>
    <p class="note" id="pbErr" role="alert" style="margin:0 2px;color:var(--status-danger)" hidden></p></div>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="pbGo">Показать, что изменится</button></div>
    ${p.path ? `<button class="btn wide ghost" type="button" id="pbUnbind" style="margin:8px 16px 0;width:calc(100% - 32px)">Отвязать от папки</button>` : ""}</div>`;
  document.body.append(bg);
  const folder = $("pbFolder"), go = $("pbGo"), pv = $("pbPreview"), err = $("pbErr");
  let ready = null;                                              // тело запроса, которое показали в предпросмотре
  folder.focus();
  const body = (unbind) => ({ id: p.id, folder: unbind ? "" : folder.value.trim(), create: $("pbCreate").checked });
  const show = (d, b) => {
    err.hidden = true; pv.hidden = false;
    pv.innerHTML = [d.to ? `Папка: <b>${esc(d.to)}</b>${d.create ? " — будет создана" : ""}` : "Папка: <b>без папки</b>",
      `Чатов в проекте: ${d.chats_before} → ${d.chats_after}${d.chats_lost ? ` (<b>пропадёт ${d.chats_lost}</b>)` : " — ничего не пропадёт"}`,
      d.kept_folders.length ? `Прежние папки останутся у проекта: ${d.kept_folders.map((x) => `<code>${esc(x)}</code>`).join(", ")}` : "",
      d.conflict ? `<span style="color:var(--status-danger)">Эта папка уже у проекта «${esc(d.conflict)}» — проекты не сливаются.</span>` : ""].filter(Boolean).join("<br>");
    ready = d.conflict ? null : b;
    go.textContent = ready ? (b.folder ? "Привязать" : "Отвязать") : "Показать, что изменится";
  };
  const run = async (unbind) => {
    const b = body(unbind);
    go.disabled = true;
    try {
      if (ready && JSON.stringify(ready) === JSON.stringify(b)) {            // то, что показали, — подтверждаем
        await api("/api/project/bind", { ...b, apply: true });
        bg.remove(); haptic("notificationOccurred", "success"); projData = null; await refresh();
        return toast(b.folder ? "Папка привязана — чаты на месте" : "Проект отвязан от папки — чаты на месте", 3500);
      }
      ready = null; show(await api("/api/project/bind", b), b);
    } catch (e) { pv.hidden = true; err.textContent = e.message; err.hidden = false; }
    go.disabled = false;
  };
  go.onclick = () => run(false);
  $("pbUnbind")?.addEventListener("click", () => { folder.value = ""; run(true); });
  folder.oninput = $("pbCreate").onchange = () => { ready = null; go.textContent = "Показать, что изменится"; };
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape") bg.remove(); if (e.key === "Enter" && e.target === folder) { e.preventDefault(); run(false); } });
  bg.addEventListener("click", (e) => { if (e.target.closest("[data-close]") || e.target === bg) bg.remove(); });
}
