// «Переименовать» (GAS-13 п.3; пользователь фокус-ссылки 19.11: «моя сессия называется „papasan-1329 · Ожидание
// формулировки задачи“… мне нужно переименовать вторую часть»). Главное — название чата: своё хранится на сервере
// (/api/title), автоматика его не перетирает, «Сбросить» возвращает авто-тему. Имя окна (papasan-1329) — мелкой
// строкой ниже; менять его может владелец, не по фокус-ссылке.

const red = (t) => { $("renErr").textContent = t; $("renErr").style.color = "var(--status-danger)"; };

export function rename(s) {
  navOpen(false);
  const winOk = !FOCUS && meta?.role !== "viewer";
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.rename");
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>Название чата</h3>
    <div class="field" style="margin:4px 16px 0"><input id="renName" maxlength="60" autocomplete="off" value="${esc(s.title || "")}" placeholder="О чём этот чат"></div>
    <p class="note" id="renErr" style="margin:6px 16px 0">${s.title_own ? 'Ваше название — автоматика его не меняет. · <a href="#" id="renReset">сбросить на авто</a>' : "Сейчас — автоматическое, по разговору."}</p>
    ${winOk ? `<p class="note" style="margin:6px 16px 0">Имя окна: <b>${esc(s.wname || s.name)}</b> · <a href="#" id="renWin">изменить</a></p>` : ""}
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="renOk">Сохранить</button></div></div>`;
  document.body.append(bg);
  const inp = $("renName"); inp.focus(); inp.select();
  const close = () => { bg.remove(); document.removeEventListener("keydown", onEsc); };
  const onEsc = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onEsc);
  const done = async (title) => {
    close(); toast(title ? "Теперь: " + title : "Название — снова автоматическое"); haptic("notificationOccurred", "success");
    await refresh(); if (s.id === current) paintSession(cur());
  };
  const put = (title) => busy($("renOk"), "Сохраняю…", async () => {
    try { const d = await api("/api/title", { w: s.id, title }); await done(d.own ? d.title : ""); } catch (e) { red(e.message); }
  });
  $("renOk").onclick = () => { const t = inp.value.trim().replace(/\s+/g, " "); if (!t) return red(s.title_own ? "Напишите название или нажмите «сбросить на авто»" : "Напишите название чата"); put(t); };
  $("renReset")?.addEventListener("click", (e) => { e.preventDefault(); put(""); });
  $("renWin")?.addEventListener("click", (e) => { e.preventDefault(); close(); renameWindow(s); });
  inp.onkeydown = (e) => { if (e.key === "Enter") $("renOk").click(); };
  // Баг #26 (papasan 10.12): выделение текста с отпусканием мыши вне листа не должно закрывать окно
  let downBg = false;
  bg.addEventListener("pointerdown", (e) => { downBg = e.target === bg; });
  bg.addEventListener("click", (e) => { if (e.target.closest("[data-close]") || (e.target === bg && downBg)) close(); });
}

function renameWindow(s) {                            // имя окна tmux — как раньше: до 40 знаков, без «:» и «.»
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.rename");
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>Имя окна</h3>
    <div class="field" style="margin:4px 16px 0"><input id="renName" maxlength="40" autocomplete="off" value="${esc(s.wname || s.name)}"></div>
    <p class="note" id="renErr" style="margin:6px 16px 0">До 40 знаков, без «:» и «.» — по нему сессию находит бот.</p>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="renOk">Сохранить</button></div></div>`;
  document.body.append(bg);
  const inp = $("renName"); inp.focus(); inp.select();
  const close = () => { bg.remove(); document.removeEventListener("keydown", onEsc); };
  const onEsc = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onEsc);
  const save = () => busy($("renOk"), "Сохраняю…", async () => {
    const name = inp.value.trim().replace(/\s+/g, " ");
    if (!name || /[:.]/.test(name)) return red("До 40 знаков, без «:» и «.»");
    try { await api("/api/rename", { w: s.id, name }); close(); toast("Теперь: " + name); haptic("notificationOccurred", "success"); await refresh(); if (s.id === current) paintSession(cur()); }
    catch (e) { red(e.message); }
  });
  $("renOk").onclick = save;
  inp.onkeydown = (e) => { if (e.key === "Enter") save(); };
  let downBg = false;
  bg.addEventListener("pointerdown", (e) => { downBg = e.target === bg; });
  bg.addEventListener("click", (e) => { if (e.target.closest("[data-close]") || (e.target === bg && downBg)) close(); });
}
