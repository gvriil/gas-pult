// «О проекте и инструкции» (пакет В, §3/§5): правка описания и инструкций после создания проекта. Описание хранится
// в projects.json, инструкции — в CLAUDE.md главной папки; прежний CLAUDE.md перед заменой уходит в бэкап на сервере.
// Часть, а не ядро (из index.html).

export async function open(p) {
  closePop(); navOpen(false);
  if (meta?.role === "viewer" || !p) return;
  let d; try { d = await api("/api/project?id=" + encodeURIComponent(p.id)); } catch (e) { return toast(e.message, 4500); }
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.project-about");
  bg.innerHTML = `<div class="sheet" role="dialog" aria-labelledby="paTitle"><h3 id="paTitle">О проекте и инструкции</h3><div style="padding:4px 16px 0">
    <div class="field"><label for="paAbout">О проекте <span class="opt">· чем занимается, что важно знать</span></label>
      <textarea id="paAbout" rows="3" maxlength="2000" placeholder="Например: сеть кофеен, 12 точек; сейчас готовим меню на зиму"></textarea></div>
    <div class="field"><label for="paInstr">Инструкции <span class="opt">· как работать в этом проекте (файл CLAUDE.md)</span></label>
      <textarea id="paInstr" rows="8" placeholder="Как отвечать, чего не делать, какие файлы главные"></textarea></div>
    <div class="field"><label>Файлы-контекст <span class="opt">· md, txt, pdf, docx — агент читает их вместе с инструкциями</span></label>
      <ul id="paFiles" class="pa-files"></ul>
      <input type="file" id="paFile" accept=".md,.markdown,.txt,.pdf,.docx,.csv,.json,.xlsx,.pptx,.odt" hidden>
      <button class="btn ghost" type="button" id="paAdd">Загрузить файл</button>
      <p class="note" id="paFnote" style="margin:6px 2px 0">Файлы применяются сразу, без «Сохранить».</p></div>
    <p class="note" style="margin:0 2px">Новые инструкции подхватят чаты, которые откроются после сохранения; идущие — после перезапуска. Прежний текст сохраняется в копии на сервере.</p>
    <p class="note" id="paErr" role="alert" style="margin:4px 2px 0;color:var(--status-danger)" hidden></p></div>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="paOk">Сохранить</button></div></div>`;
  document.body.append(bg);
  const about = $("paAbout"), instr = $("paInstr");
  about.value = d.about || ""; instr.value = d.instructions || "";
  if (d.instructions_cut) { instr.disabled = true; $("paErr").textContent = "Инструкции длиннее лимита показа — правьте файл CLAUDE.md в папке проекта."; $("paErr").hidden = false; }
  (d.about ? instr : about).focus();
  const kb = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + " МБ" : Math.max(1, Math.round(n / 1024)) + " КБ";
  const paint = (x) => {                                      // список файлов-контекста проекта
    $("paFiles").innerHTML = (x.files || []).map((f) => `<li><span>${esc(f.name)} <small>· ${kb(f.size)}</small></span>
      <button class="btn quiet" type="button" data-rm="${esc(f.id)}" aria-label="Убрать ${esc(f.name)}">Убрать</button></li>`).join("");
    $("paAdd").disabled = (x.files || []).length >= (x.limits?.files || 6);
    $("paFnote").textContent = x.has_folder === false ? "У проекта нет папки: файлы сохранены, до чата дойдут после привязки папки."
      : "Файлы применяются сразу, без «Сохранить».";
  };
  const files = () => api("/api/instr?level=project&id=" + encodeURIComponent(p.id)).then(paint).catch((e) => toast(e.message, 4500));
  files();
  $("paAdd").onclick = () => $("paFile").click();
  $("paFile").onchange = async () => {
    const f = $("paFile").files[0]; $("paFile").value = ""; if (!f) return;
    $("paAdd").disabled = true;
    try {
      const buf = new Uint8Array(await f.arrayBuffer()); let bin = "";
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
      paint(await api("/api/instr/file", { level: "project", id: p.id, name: f.name, data: btoa(bin) })); toast("Файл «" + f.name + "» добавлен", 2500);
    } catch (e) { toast(e.message, 5000); files(); }
  };
  $("paFiles").onclick = async (e) => {
    const b = e.target.closest("[data-rm]"); if (!b) return; b.disabled = true;
    try { paint(await api("/api/instr/file/remove", { level: "project", id: p.id, file: b.dataset.rm })); } catch (er) { toast(er.message, 4500); files(); }
  };
  const save = () => busy($("paOk"), "Сохраняю…", async () => {
    const body = { id: p.id, about: about.value, ...(instr.disabled ? {} : { instructions: instr.value }) };
    try {
      await api("/api/project/about", body);
      bg.remove(); haptic("notificationOccurred", "success"); toast("Сохранено", 2500);
      if (projInfo?.id === p.id) { projInfo = { ...projInfo, about: body.about, ...(body.instructions === undefined ? {} : { instructions: body.instructions }) }; renderProject(); }
    } catch (e) { $("paErr").textContent = e.message; $("paErr").hidden = false; }
  });
  $("paOk").onclick = save;
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape") bg.remove(); if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); } });
  let downBg = false;
  bg.addEventListener("pointerdown", (e) => { downBg = e.target === bg; });
  bg.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]")) return bg.remove();
    const same = about.value === (d.about || "") && instr.value === (d.instructions || "");   // с правками фон не закрывает
    if (downBg && e.target === bg && same) bg.remove();
  });
}
