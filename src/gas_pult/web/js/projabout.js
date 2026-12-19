// «О проекте и инструкции» (пакет В, §3/§5): правка описания и инструкций после создания проекта. Описание хранится
// в projects.json, инструкции — в CLAUDE.md главной папки; прежний CLAUDE.md перед заменой уходит в бэкап на сервере.
// Часть, а не ядро (из index.html).

export async function open(p) {
  closePop(); navOpen(false);
  if (meta?.role !== "owner" || !p) return;
  let d; try { d = await api("/api/project?id=" + encodeURIComponent(p.id)); } catch (e) { return toast(e.message, 4500); }
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.project-about");
  bg.innerHTML = `<div class="sheet" role="dialog" aria-labelledby="paTitle"><h3 id="paTitle">О проекте и инструкции</h3><div style="padding:4px 16px 0">
    <div class="field"><label for="paAbout">О проекте <span class="opt">· чем занимается, что важно знать</span></label>
      <textarea id="paAbout" rows="3" maxlength="2000" placeholder="Например: сеть кофеен, 12 точек; сейчас готовим меню на зиму"></textarea></div>
    <div class="field"><label for="paInstr">Инструкции <span class="opt">· как работать в этом проекте (файл CLAUDE.md)</span></label>
      <textarea id="paInstr" rows="8" placeholder="Как отвечать, чего не делать, какие файлы главные"></textarea></div>
    <p class="note" style="margin:0 2px">Новые инструкции подхватят чаты, которые откроются после сохранения; идущие — после перезапуска. Прежний текст сохраняется в копии на сервере.</p>
    <p class="note" id="paErr" role="alert" style="margin:4px 2px 0;color:var(--status-danger)" hidden></p></div>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="paOk">Сохранить</button></div></div>`;
  document.body.append(bg);
  const about = $("paAbout"), instr = $("paInstr");
  about.value = d.about || ""; instr.value = d.instructions || "";
  if (d.instructions_cut) { instr.disabled = true; $("paErr").textContent = "Инструкции длиннее лимита показа — правьте файл CLAUDE.md в папке проекта."; $("paErr").hidden = false; }
  (d.about ? instr : about).focus();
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
