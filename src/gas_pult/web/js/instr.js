// «Инструкции» пространства и проекта пространства: описание (у пространства) и файлы-контекст, которые агент читает
// вместе с ним. Уровни складываются: пространство → проект → чат. Часть, а не ядро (из index.html).

export async function open({ level, id = "", title = "" }) {
  closePop(); navOpen(false);
  if (meta?.role === "viewer") return;
  const url = (x = "") => "/api/instr" + x + "?level=" + level + "&id=" + encodeURIComponent(id);
  let d; try { d = await api(url()); } catch (e) { return toast(e.message, 4500); }
  const space = level === "space";
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.project-about");
  bg.innerHTML = `<div class="sheet" role="dialog" aria-labelledby="inTitle"><h3 id="inTitle">Инструкции${title ? " · " + esc(title) : ""}</h3><div style="padding:4px 16px 0">
    <p class="note" style="margin:0 2px 8px">${space ? "Действуют во всех проектах и чатах пространства." : "Действуют во всех чатах проекта вместе с инструкциями пространства."} Агент читает их при запуске чата.</p>
    ${space ? `<div class="field"><label for="inText">Описание <span class="opt">· как отвечать, чего не делать</span></label>
      <textarea id="inText" rows="7" maxlength="8000" placeholder="Например: отвечай на «вы», коротко; цены — только в рублях"></textarea></div>` : ""}
    <div class="field"><label>Файлы-контекст <span class="opt">· md, txt, pdf, docx — агент читает их вместе с инструкциями</span></label>
      <ul id="inFiles" class="pa-files"></ul>
      <input type="file" id="inFile" accept=".md,.markdown,.txt,.pdf,.docx,.csv,.json,.xlsx,.pptx,.odt" hidden>
      <button class="btn ghost" type="button" id="inAdd">Загрузить файл</button>
      <p class="note" style="margin:6px 2px 0">Файлы применяются сразу${space ? ", описание — по «Сохранить»" : ""}. Идущие чаты подхватят их после перезапуска.</p></div>
    <p class="note" id="inErr" role="alert" style="margin:4px 2px 0;color:var(--status-danger)" hidden></p></div>
    <div class="row2"><button class="btn ghost" data-close>${space ? "Отмена" : "Готово"}</button>${space ? '<button class="btn" id="inOk">Сохранить</button>' : ""}</div></div>`;
  document.body.append(bg);
  const kb = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + " МБ" : Math.max(1, Math.round(n / 1024)) + " КБ";
  const paint = (x) => {
    $("inFiles").innerHTML = (x.files || []).map((f) => `<li><span>${esc(f.name)} <small>· ${kb(f.size)}</small></span>
      <button class="btn quiet" type="button" data-rm="${esc(f.id)}" aria-label="Убрать ${esc(f.name)}">Убрать</button></li>`).join("");
    $("inAdd").disabled = (x.files || []).length >= (x.limits?.files || 6);
  };
  const files = () => api(url()).then(paint).catch((e) => toast(e.message, 4500));
  paint(d);
  if (space) { $("inText").value = d.text || ""; $("inText").focus(); }
  $("inAdd").onclick = () => $("inFile").click();
  $("inFile").onchange = async () => {
    const f = $("inFile").files[0]; $("inFile").value = ""; if (!f) return;
    $("inAdd").disabled = true;
    try {
      const buf = new Uint8Array(await f.arrayBuffer()); let bin = "";
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
      paint(await api("/api/instr/file", { level, id, name: f.name, data: btoa(bin) })); toast("Файл «" + f.name + "» добавлен", 2500);
    } catch (e) { toast(e.message, 5000); files(); }
  };
  $("inFiles").onclick = async (e) => {
    const b = e.target.closest("[data-rm]"); if (!b) return; b.disabled = true;
    try { paint(await api("/api/instr/file/remove", { level, id, file: b.dataset.rm })); } catch (er) { toast(er.message, 4500); files(); }
  };
  if (space) {
    const save = () => busy($("inOk"), "Сохраняю…", async () => {
      try { await api("/api/instr/text", { level, id, text: $("inText").value }); bg.remove(); haptic("notificationOccurred", "success"); toast("Сохранено", 2500); }
      catch (e) { $("inErr").textContent = e.message; $("inErr").hidden = false; }
    });
    $("inOk").onclick = save;
    bg.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); } });
  }
  bg.addEventListener("keydown", (e) => { if (e.key === "Escape") bg.remove(); });
  let downBg = false;
  bg.addEventListener("pointerdown", (e) => { downBg = e.target === bg; });
  bg.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]")) return bg.remove();
    if (downBg && e.target === bg && (!space || $("inText").value === (d.text || ""))) bg.remove();   // с правками фон не закрывает
  });
}
