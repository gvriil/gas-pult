// Условия при первом входе и листы фокус-ссылки на проект. Вынесено из index.html (потолок размера ядра; образец — sheets.js):
// в ядре — заглушки.
// Условия использования: при первом входе и после смены версии. До «Принимаю» панель не показывает остальное.
async function showTerms() {
  if (view === "terms") return;
  start.poll = null;                 // фоновые запросы — после согласия
  show("terms"); $("title").textContent = brandName(); setSub("<span>условия использования</span>");
  let d; try { d = await api("/api/terms"); } catch (e) { $("termsBox").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(e.message)}</span></div>`; return; }
  $("termsBox").innerHTML = `<h2 class="serif">${esc(d.title)}</h2><p class="ver">Версия от ${esc(d.version.split("-").reverse().join("."))} · прочитайте перед началом работы</p>
    <ol>${d.points.map((p) => `<li>${esc(p)}</li>`).join("")}</ol>
    <a class="full" href="/terms" target="_blank" rel="noopener">${ic("book", "s16")}Соглашение простым языком (RU, EN)</a>
    <a class="full" href="${esc(d.url)}" target="_blank" rel="noopener">${ic("book", "s16")}Полный текст условий</a>
    <div class="btn-row"><button class="btn" id="termsOk">${ic("check")}Принимаю</button>
    ${meta?.via === "browser" ? '<button class="btn ghost" id="termsOut">Не принимаю — выйти</button>' : ""}</div>
    <div id="termsResult"></div>`;
  $("termsOk").onclick = (e) => busy(e.currentTarget, "Сохраняю…", async () => {
    try { await api("/api/terms/accept", { version: d.version }); haptic("notificationOccurred", "success"); await start(); }
    catch (err) { $("termsResult").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(err.message)}</span></div>`; }
  });
  if ($("termsOut")) $("termsOut").onclick = async () => { try { await api("/api/logout", {}); } catch (e) {} showLogin(); };
}

async function focusProjSheet() {
  const f = meta.focus;
  let done = [], failed = false;
  if (FOCUS_PROJ() && !FOCUS_DEMO()) { try { done = await focusChatsDone(); } catch (e) { failed = true; } }
  const live = [...sessions].map((x) => ({ at: lastMsg(x), item: { label: x.title || x.name, dot: (ST[x.status] || ST.idle).cls, on: x.id === current,
      sub: (ST[x.status] || ST.idle).label + (isNew(x) ? " · новый ответ" : "") + (lastMsg(x) ? " · " + agoText(lastMsg(x)) : ""), run: () => openSession(x.id) } }));
  const sleep = done.map((c) => ({ at: c.last || c.mtime || 0, item: { label: c.title || "Без названия", dot: ST.sleep.cls,
      sub: `${ST.sleep.label} · ${c.msgs} ${plural(c.msgs, ["сообщение", "сообщения", "сообщений"])}${c.last || c.mtime ? " · " + agoText(c.last || c.mtime) : ""} · продолжить`,
      run: async () => { try { const r = await api("/api/project/resume", { id: f.proj, sid: c.sid }); await refresh(); openSession(r.id); } catch (e) { toast("Не вышло: " + e.message, 4500); } } } }));
  const list = [...live, ...sleep].sort((a, b) => b.at - a.at).map((x) => x.item);
  helpSheet("sheet.focus-proj");
  sheet((FOCUS_PROJ() ? `Проект «${f.name}»` : "Чаты по ссылке") + (sleep.length ? ` · ${list.length} ${plural(list.length, ["чат", "чата", "чатов"])}, спят ${sleep.length}` : ""), [
    ...list,
    ...(failed ? [{ info: true, icon: "warn", label: "Спящие чаты не загрузились", sub: "закройте список и откройте снова" }] : []),
    ...(list.length || failed ? [] : [{ info: true, icon: "chat", label: "Чатов пока нет", sub: FOCUS_DEMO() ? "демо — только просмотр" : "начните новый" }]),
    ...(FOCUS_DEMO() || !FOCUS_PROJ() ? [] : [{ label: "Создать чат в проекте", icon: "plus", sub: (meta.agents || []).length ? "выбрать агента или модель в папке проекта" : "ещё одно окно Claude в папке проекта", run: () => focusProjNew() }])]);
}

async function focusProjNew(btn) {
  const start = (profile, model) => {
    const go = async () => { try { const d = await api("/api/project/session", { id: meta.focus.proj, ...(profile ? { profile } : {}), ...(model ? { model } : {}) }); await refresh(); await openSession(d.id); } catch (e) { toast("Не вышло: " + e.message, 4500); } };
    return btn ? busy(btn, "Запускаю…", go) : go();
  };
  return (meta.agents || []).length || meta.focus.pick ? pickProfile(start, undefined, { all: true }) : start("");
}

// Один список чатов по ссылке (владелец 01.12: «все чаты одним списком по времени использования; уснувшая — серая, «сон»»):
// живые окна и завершённые чаты, начатые по этой ссылке, вместе; новые сверху. Завершённый — серая точка и «сон»,
// нажатие — «Продолжить» на месте. Чаты не пропадают: список берётся из записи ссылки, а не из того, что сейчас в tmux.
async function focusChatsDone() {                     // все завершённые чаты ссылки (страницы по 20, не больше 10 страниц)
  const id = encodeURIComponent(meta.focus.proj), out = [];
  let before = "";
  for (let i = 0; i < 10; i++) {
    const d = await api("/api/project/sessions?id=" + id + before);
    out.push(...d.chats);
    if (!d.more || !d.before) break;
    before = "&before=" + d.before;
  }
  return out;
}

Object.assign(window, { showTerms, focusProjSheet, focusProjNew, focusChatsDone });
