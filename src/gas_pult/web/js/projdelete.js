// Удаление проекта (пакет В, §6): окно со счётчиками и выбором, «стереть навсегда» и «Чаты без проекта» — часть, а не
// ядро (из index.html). Папку проекта на диске не стираем ни в одном варианте.

export async function del(p) {                      // удаление проекта: выбор из вариантов и счётчики (пакет В, §6); папку не стираем
  let c; try { c = await api("/api/project/delete-preview?id=" + encodeURIComponent(p.id)); } catch (e) { return toast(e.message, 4500); }
  const bg = sSheet(hv("sheet.project-delete"), "Удалить проект «" + p.name + "»?", `
    <ul class="note del-count"><li>Чатов: <b>${c.chats}</b>${c.others ? ` (ещё ${c.others} чужих — останутся на месте)` : ""}</li><li>Файлов проекта: <b>${c.files}</b></li>
    <li>Открытых окон: <b>${c.windows}</b>${c.busy ? ` (в ${c.busy} сейчас идёт ответ)` : ""}</li></ul>
    <p class="note">Папка на диске <code>${esc(p.path || p.folder || "")}</code> и файлы <b>не стираются</b> ни в одном варианте. Вернуть проект можно в «⋯» → «Открыть архив проектов».</p>
    <button class="btn wide" type="button" data-pdel="keep">Убрать проект, чаты оставить</button>
    <p class="note" style="margin:2px 2px 10px">Чаты останутся как были: их можно открыть и продолжить.</p>
    <button class="btn wide" type="button" data-pdel="move">Перенести чаты в другой проект…</button>
    <p class="note" style="margin:2px 2px 10px">Выберете проект — увидите, сколько чатов перенесётся; потом проект уйдёт в корзину.</p>
    <button class="btn wide danger" type="button" data-pdel="all">Убрать проект вместе с чатами</button>
    <p class="note" style="margin:2px 2px 0">Чаты уйдут в корзину на ${30} дней${c.windows ? "; открытые окна закроются" : ""}. «Вернуть» проект вернёт и чаты.</p>`, async (b) => {
    const mode = b.dataset.pdel; if (!mode) return;
    if (mode === "move") return moveStep(p, bg, c);
    b.disabled = true;
    try {
      const d = await api("/api/project/delete", { id: p.id, mode, force: c.windows > 0 && mode === "all" });
      bg.remove(); projData = null; await refresh();
      toast(mode === "all" ? `«${p.name}» — в корзине вместе с чатами (${d.chats_to_trash})` : `«${p.name}» — в корзине, чаты на месте`, 4000);
    } catch (e) { b.disabled = false; toast("Не вышло: " + e.message, 5000); }
  });
}
function moveStep(p, bg, c) {                        // вариант «перенести чаты»: выбор проекта, предпросмотр, подтверждение
  const to = (projData?.projects || []).filter((x) => x.id !== p.id && !x.archived && !x.deleted && !x.no_folder && !x.space);
  const body = bg.querySelector(".s-body");
  if (!to.length) { body.innerHTML = `<p class="note">Нет другого рабочего проекта с папкой, куда можно перенести чаты. Привяжите папку проекту-получателю или выберите другой вариант.</p>`; return; }
  body.innerHTML = `<p class="note">Чаты проекта <b>${esc(p.name)}</b> (${c.chats}) переедут в выбранный проект с той же перепиской. Открытые окна и чужие чаты останутся на месте, прежние журналы лягут в корзину чатов на 30 дней.</p>
    <div class="field"><label for="pdTarget">Куда перенести</label><select id="pdTarget"><option value="">— выберите проект —</option>${to.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("")}</select></div>
    <div id="pdPreview" class="note" aria-live="polite" hidden></div>
    <button class="btn wide danger" type="button" id="pdGo" disabled>Перенести и убрать проект</button>`;
  const sel = $("pdTarget"), pv = $("pdPreview"), go = $("pdGo");
  sel.onchange = async () => {
    go.disabled = true; pv.hidden = !sel.value;
    if (!sel.value) return;
    pv.textContent = "Считаю…";
    try {
      const d = await api(`/api/project/delete-preview?id=${encodeURIComponent(p.id)}&target=${encodeURIComponent(sel.value)}`);
      pv.innerHTML = `Перенесётся чатов: <b>${d.move.chats}</b> → «${esc(d.move.target_name)}»${d.move.open_stay ? `<br>Останутся на месте (открыты в окнах): ${d.move.open_stay}` : ""}${d.others ? `<br>Чужих чатов (останутся): ${d.others}` : ""}<br>Папка проекта и файлы не стираются.`;
      go.disabled = false;
    } catch (e) { pv.textContent = e.message; }
  };
  go.onclick = async () => {
    go.disabled = true;
    try {
      const d = await api("/api/project/delete", { id: p.id, mode: "move", target: sel.value });
      bg.remove(); projData = null; await refresh();
      toast(`«${p.name}» убран, чатов перенесено: ${d.chats_moved} → «${d.to_name}»`, 4500);
    } catch (e) { go.disabled = false; toast("Не вышло: " + e.message, 6000); }
  };
}
export async function orphans() {                       // чаты проектов, убранных вариантом «чаты оставить»: открыть и продолжить как прежде
  const out = [];
  for (const o of projData?.orphans || []) {
    try { const d = await api("/api/project/sessions?id=" + encodeURIComponent(o.id)); out.push(...(d.chats || []).map((c) => ({ ...c, pid: o.id, pname: o.name }))); }
    catch (e) { toast(e.message, 4000); }
  }
  helpSheet("sheet.orphan-chats");
  sheet("Чаты без проекта", out.length ? out.map((c) => ({ label: c.title || "Без названия", icon: "chat", sub: c.pname + " · проект убран, чат остался",
    run: () => chatView(c.sid, c.pid, c) })) : [{ info: true, icon: "chat", label: "Чатов нет" }]);
}
export function purge(p) {                              // второе подтверждение: название проекта; стирается только переписка из корзины
  const bg = sSheet(hv("sheet.project-delete"), "Стереть переписку навсегда?", `<p class="note">Чаты проекта <b>${esc(p.name)}</b>, лежащие в корзине, будут стёрты без возврата. Папка и файлы на диске останутся.</p>
    <div class="field"><label for="ppName">Чтобы подтвердить, введите название проекта</label><input id="ppName" autocomplete="off"></div>
    <button class="btn wide danger" type="button" data-ppok="1">Стереть навсегда</button>`, async (b) => {
    if (!b.dataset.ppok) return;
    try { const d = await api("/api/project/purge", { id: p.id, confirm: $("ppName").value }); bg.remove(); toast("Стёрто чатов: " + d.chats, 4000); }
    catch (e) { toast("Не стёрто: " + e.message, 5000); }
  });
}
