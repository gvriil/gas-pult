// Удаление проекта (пакет В, §6; T188): одно подтверждение «со всеми чатами» — в корзину на 30 дней; «перенести чаты» и
// «оставить чаты» — необязательные ссылки; «стереть навсегда» и «Чаты без проекта» — часть, а не ядро (из index.html).
// Папку проекта на диске не стираем ни в одном варианте.

// Убираем из открытого списка только удалённую строку: остальные проекты не пропадают, пока список обновляется
function dropRow(p) {
  if (projData?.projects) { projData = { ...projData, projects: projData.projects.filter((x) => x.id !== p.id) }; renderNav(); }
}

export async function del(p) {                      // удаление проекта: одно подтверждение, всё — в корзину на 30 дней (T188)
  let c; try { c = await api("/api/project/delete-preview?id=" + encodeURIComponent(p.id)); } catch (e) { return toast(e.message, 4500); }
  const send = async (mode) => {
    try {
      const d = await api("/api/project/delete", { id: p.id, mode, force: c.windows > 0 && mode === "all" });
      dropRow(p); await refresh();
      const text = mode === "all" ? `«${p.name}» — в корзине на 30 дней вместе с чатами (${d.chats_to_trash})` : `«${p.name}» — в корзине, чаты остались без проекта`;
      // «Отменить» — прямо здесь, без режима разработчика (UX-обзор T361); дальше — «Архив и корзина проектов» на экране «Проекты»
      undoBar(text, () => projUpdate(p.id, { archived: false, deleted: false }, "«" + p.name + "» — снова в списке"), () => {}, 10000);
    } catch (e) { toast("Не вышло: " + e.message, 5000); }
  };
  const note = `Он будет в корзине 30 дней — вернуть можно целиком: кнопка «Отменить» сразу после удаления или меню «⋯» → «Открыть архив и корзину проектов». Папка на диске и файлы проекта (${c.files}) не стираются.`
    + (c.windows ? ` Открытых окон: ${c.windows} — они закроются${c.busy ? `, в ${c.busy} идёт ответ — он прервётся` : ""}.` : "")
    + (c.others ? ` Чужие чаты (${c.others}) останутся на месте.` : "");
  confirmDanger(`Удалить проект «${p.name}» со всеми чатами (${c.chats})?\n${note}`, () => send("all"), {
    yes: "Удалить", no: "Отмена",
    alts: [{ label: "Перенести чаты в другой проект…", run: () => moveStep(p, sSheet(hv("sheet.project-delete"), `Перенести чаты проекта «${p.name}»`, "", () => {}), c) },
      ...(c.chats ? [{ label: "Оставить чаты без проекта", run: () => send("keep") }] : [])],
  });
}
function moveStep(p, bg, c) {                        // вариант «перенести чаты»: выбор проекта, предпросмотр, подтверждение
  const to = (projData?.projects || []).filter((x) => x.id !== p.id && !x.archived && !x.deleted && !x.no_folder && !x.space);
  const body = bg.querySelector(".s-body");
  if (!to.length) { body.innerHTML = `<p class="note">Нет другого рабочего проекта с папкой, куда можно перенести чаты. Привяжите папку проекту-получателю или выберите другой вариант.</p>`; return; }
  body.innerHTML = `<p class="note">Чаты проекта <b>${esc(p.name)}</b> (${c.chats}) переедут в выбранный проект с той же перепиской. Открытые окна и чужие чаты останутся на месте, прежние журналы лягут в корзину чатов на 30 дней.</p>
    <div class="field"><label for="pdTarget">Куда перенести</label><select id="pdTarget"><option value="">— выберите проект —</option>${to.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("")}</select></div>
    <div id="pdPreview" class="note" aria-live="polite" hidden></div>
    <button class="btn danger" type="button" id="pdGo" disabled>Перенести и убрать проект</button>`;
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
      bg.remove(); dropRow(p); await refresh();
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
    <button class="btn danger" type="button" data-ppok="1">Стереть навсегда</button>`, async (b) => {
    if (!b.dataset.ppok) return;
    try { const d = await api("/api/project/purge", { id: p.id, confirm: $("ppName").value }); bg.remove(); toast("Стёрто чатов: " + d.chats, 4000); }
    catch (e) { toast("Не стёрто: " + e.message, 5000); }
  });
}
