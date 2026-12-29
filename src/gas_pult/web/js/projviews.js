// Проекты: список, открытый проект, завершённые чаты, продолжение. Вынесено из index.html (потолок размера ядра; образец — tourrun.js):
// в ядре — заглушки; данные и состояние (proj, projData, projTab, projDone…) и карточки (projCard, projMatch) остались в ядре.
function renderProjects() {                           // список проектов или открытый проект — в #projectsView
  const box = $("projectsView");
  if (proj && !projOf(proj) && projData) proj = null;  // проект пропал (папку удалили) — к списку
  if (proj) return renderProject();
  if (box.dataset.mode !== "list") {  // поиск и фильтр — один раз: перерисовка раз в 3 с не сбивает ввод
    box.dataset.mode = "list";
    box.innerHTML = `<div class="plist-head"><h2 class="serif">Проекты</h2><button type="button" class="btn ghost sm" data-pallchats>Все чаты</button></div>
      <div class="field psearch"><input id="projQ" type="search" placeholder="Поиск по проектам и чатам" aria-label="Поиск по проектам и чатам" autocomplete="off" value="${esc(projListQ)}"></div>
      ${meta?.role !== "viewer" && !FOCUS ? `<div class="scn-opts" style="margin:0 0 10px"><button class="btn ghost" type="button" data-pnew style="min-height:44px;margin:0">${ic("plus", "s16")}Новый проект</button>${meta?.role === "owner" ? `<button class="btn quiet" type="button" data-parch style="min-height:44px;margin:0">${ic("archive", "s16")}Архив и корзина</button>` : ""}</div>` : ""}
      <div class="summary" id="projChips"></div><div id="projList"></div>`;
    $("projQ").oninput = (e) => { projListQ = e.target.value; renderProjects(); };
    box.querySelector("[data-pallchats]").onclick = () => { setMode("chats"); setHome("sessions"); };   // возврат ко всем чатам (T451)
  }
  const all = projData?.projects || [], q = projListQ.trim().toLowerCase();
  const waiting = all.filter((p) => p.waiting).length;
  setHTML($("projChips"), `<button class="chip${projFilter === "all" ? " accent" : ""}" data-pf="all">Все <b>${all.length}</b></button>`
    + `<button class="chip${projFilter === "wait" ? " accent" : " s-approval"}" data-pf="wait">Ждут ответа <b>${waiting}</b></button>${costSummary()}`);
  const list = all.filter((p) => (projFilter !== "wait" || p.waiting) && projMatch(p, q));
  const mine = (x) => meta?.role === "owner" && x.space;
  morph($("projList"), notifyCard() + (list.length ? pinGroups(list, projCard)
    : `<div class="empty">${all.length ? "Ничего не нашлось" : "Проектов пока нет — нажмите «Новый чат»: папка станет проектом."}</div>`)
    + spacesGroup([...sessions].sort(byChange).filter(mine)));
}
async function openProject(id, t) {
  proj = id; projTab = t || "active"; projQ = ""; projDone = null; projDoneQ = null; projInfo = null;
  $("projectsView").dataset.mode = "";
  setHome("sessions"); scrollToY(0);
  try { projInfo = await api("/api/project?id=" + encodeURIComponent(id)); if (proj === id) renderProject(); } catch (e) { toast(e.message, 4000); }
  if (projTab === "done") loadDone();
}
function renderProject() {
  const box = $("projectsView"), p = projOf(proj); if (!p) return;
  if (box.dataset.mode !== "proj:" + proj) {
    box.dataset.mode = "proj:" + proj;
    box.innerHTML = `<div class="phead"><button class="btn quiet sm" data-pback>${ic("back", "s16")}Все проекты</button></div>
      <h2 class="serif ptitle" id="projName"></h2><div class="note pinfo" id="projInfo"></div>
      <div class="field psearch"><input id="projSearch" type="search" placeholder="Поиск в чатах проекта" autocomplete="off"></div>
      <div class="seg" id="projSeg"><button data-pt="active"></button><button data-pt="done"></button></div>
      <div id="projChats"></div>`;
    $("projInfo").onclick = (e) => { if (e.target.closest("[data-pabout]")) { e.preventDefault(); part("projabout").then((m) => m.open(projOf(proj))); } };
    $("projSearch").oninput = (e) => { projQ = e.target.value; if (projTab === "done") { clearTimeout(renderProject.t); renderProject.t = setTimeout(loadDone, 400); } renderProject(); };
  }
  $("projName").textContent = p.name;
  if (view === "home" && !split()) $("title").textContent = p.name;
  const inf = projInfo && projInfo.id === proj ? projInfo : null;
  const first = inf?.instructions?.split("\n").map((x) => x.replace(/^[#>*\-\s]+/, "").trim()).find(Boolean) || "";
  setHTML($("projInfo"), inf ? `<a href="#" data-pabout>${first ? "Инструкции: «" + esc(first.slice(0, 80)) + "»" : "Инструкций нет — добавить"}</a> · <span>Файлы: ${inf.files.length}</span> · <span class="ppath">${p.path ? esc(p.path) : "без папки"}</span>` : "");
  const act = sessions.filter((s) => s.project === proj).sort(byChange), q = projQ.trim().toLowerCase();
  const doneN = projDone && projDoneQ === "" ? projDone.chats.length + (projDone.more ? "+" : "") : p.chats - act.filter((s) => s.sid).length;
  setHTML($("projSeg"), `<button data-pt="active" class="${projTab === "active" ? "on" : ""}">Активные ${act.length}</button><button data-pt="done" class="${projTab === "done" ? "on" : ""}">Завершённые ${Math.max(0, +doneN || 0) || doneN || 0}</button>`);
  if (projTab === "active") {
    const shown = act.filter((s) => !q || [s.title, s.name, s.preview].some((x) => String(x || "").toLowerCase().includes(q)));
    morph($("projChats"), shown.length ? pinGroups(shown, (s) => card(s, true))
      : `<div class="empty">${act.length ? "Ничего не нашлось" : "Активных чатов нет — нажмите «Новый чат» или откройте «Завершённые»."}</div>`);
    return;
  }
  const d = projDone;
  if (!d) { morph($("projChats"), skelCards(2)); return; }
  const note = `<div class="note">${d.keep_days < 366 ? `Чаты старше ${d.keep_days} дней Claude Code удаляет сам — в списке их не будет. ` : ""}${d.cut ? "Поиск по тексту — не по всем чатам: уточните запрос." : ""}</div>`;
  morph($("projChats"), (d.chats.length ? pinGroups(d.chats, (c) => `<div class="card dchat" data-chat="${esc(c.sid)}" role="button" tabindex="0" aria-label="${esc(c.title)}">
      <div class="row">${ic("chat")}<div class="ctext"><div class="name">${pinMark(c)}${esc(c.title)}</div><div class="meta">${esc(msgWord(c.msgs))}${c.mine ? "" : " · другая учётка"}</div></div>${agoAt(c.last || c.mtime)}
        <button class="kebab" data-chat-more="${esc(c.sid)}" aria-label="Действия с чатом">${ic("more")}</button></div>
      </div>`)
    : `<div class="empty">${projQ ? "Ничего не нашлось" : "Завершённых чатов нет."}</div>`)
    + (d.more ? '<button class="btn quiet" data-done-more>Показать ещё</button>' : "") + note
    + (meta?.role !== "viewer" && !meta?.space && !FOCUS ? `<button class="btn quiet" data-chat-trash>${ic("trash", "s16")}Корзина и скрытые чаты</button>` : ""));
}
async function loadDone(more) {
  const id = proj, q = projQ.trim();
  try {
    const d = await api(`/api/project/sessions?id=${encodeURIComponent(id)}&q=${encodeURIComponent(q)}${more && projDone?.before ? "&before=" + projDone.before : ""}`);
    if (proj !== id || projQ.trim() !== q) return;
    projDone = more && projDone ? { ...d, chats: [...projDone.chats, ...d.chats] } : d; projDoneQ = q;
    renderProject();
  } catch (e) { toast(e.message, 4000); }
}
async function projectNew() {
  const p = projOf(proj); if (!p) return;
  toast("Запускаю новый чат в «" + p.name + "»…", 3000);
  try { const d = await api("/api/project/session", { id: p.id }); await refresh(); openSession(d.id); focusAfterNew(d.id); }
  catch (e) { toast("Не вышло: " + e.message, 4500); }
}
async function projectResume(sid, btn) {
  const p = projOf(proj); if (!p) return;
  document.querySelectorAll(".sheet-bg").forEach((x) => x.remove());
  if (btn) btn.disabled = true;
  toast("Продолжаю чат…", 3000);
  try { const d = await api("/api/project/resume", { id: p.id, sid }); projDone = null; await refresh(); openSession(d.id); if (projTab === "done") loadDone(); return d.id; }
  catch (e) { toast("Не вышло: " + e.message, 5000); }
  finally { if (btn) btn.disabled = false; }
}
// Завершённый чат не заканчивается (владелец 20.11): пишете — окно поднимается с этим разговором (--resume), сообщение
// уходит, когда Claude готов; пустое — просто открыть чат.
async function resumeWith(sid, text, bg) {
  const p0 = projOf(bg?.dataset.pid || proj), btn = bg?.querySelector("[data-go-resume]"); if (!p0) return;
  if (btn) btn.disabled = true;
  let d; try { d = await api("/api/project/resume", { id: p0.id, sid }); }
  catch (e) { if (btn) btn.disabled = false; return toast("Не вышло: " + e.message, 5000); }   // шторка и текст на месте
  bg?.remove(); projDone = null; await refresh(); openSession(d.id); if (projTab === "done") loadDone();
  const id = d.id; if (!text) return;
  const p = { text, state: "waking", id: msgId(), w: id }; pending.push(p); renderChat(true);
  for (let n = 0; n < 12 && !["idle", "dialog"].includes(sessions.find((x) => x.id === id)?.status); n++) { await new Promise((r) => setTimeout(r, 1500)); await refresh(); }
  p.after = lastNo(hist, histRev); p.state = "sending"; renderChat(true); deliver(p);   // лента уже загружена
}

Object.assign(window, { renderProjects, openProject, renderProject, loadDone, projectNew, projectResume, resumeWith });
