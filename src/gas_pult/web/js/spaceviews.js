// Листы пространства и чата: закрытые сессии, задача, устройства, файлы, расписание, уведомления, корзина, приглашение,
// удаление, загрузка «Подключений». Вынесено из index.html (потолок размера ядра; образец — sheets.js): в ядре — заглушки.
async function ssClosed(slug) {                          // «Закрытые и корзина»
  let d; try { d = await api("/api/space/sessions" + (meta?.role === "owner" && slug ? "?space=" + encodeURIComponent(slug) : "")); } catch (e) { return toast(errText(e, "Не получилось"), 5000); }
  const now = nowSec();
  const closed = (d.closed || []).map((x) => `<div class="ss-row"><b>${esc(x.folder)}</b><small>${esc(T("ss.list.when", { t: agoText(x.changed, now, true) }))}${x.draft ? " · " + esc(T("ss.list.draft")) : ""}</small>
      <div class="scn-opts">${sChip(true, `data-ssres="${esc(x.folder)}"`, T(x.history ? "ss.res.go" : "ss.res.open"), ic("refresh"))}${sChip(false, `data-ssdel="${esc(x.folder)}"`, T("ss.del.short"), ic("trash"))}</div></div>`).join("");
  const trash = (d.trash || []).map((x) => `<div class="ss-row"><b>${esc(x.folder)}</b><small>${esc(T("ss.trash.until", { d: ssDate(x.until) }))}</small>
      <div class="scn-opts">${sChip(false, `data-ssrest="${esc(x.id)}"`, T("ss.trash.restore"), ic("refresh"))}</div></div>`).join("");
  const gone = new Set((d.trash || []).map((x) => x.folder)), live = new Set((d.closed || []).map((x) => x.folder));
  const ctrash = (d.chat_trash || []).map((x) => `<div class="ss-row"><b>${esc(T("sd.trash.chat", { t: x.title || x.folder }))}</b><small>${esc(T("sd.trash.chat.sub", { f: x.folder, d: ssDate(x.until) }))}</small>
      <div class="scn-opts">${sChip(false, `data-sscrest="${esc(x.id)}"`, T(gone.has(x.folder) && !live.has(x.folder) ? "ss.trash.restore.with" : "ss.trash.restore"), ic("refresh"))}</div></div>`).join("");
  sSheet(hv("sheet.space-closed"), T("ss.list.title"), `<p class="note">${esc(T("ss.list.hint"))}</p>${closed || `<p class="note">${esc(T("ss.list.empty"))}</p>`}
    ${trash || ctrash ? `<p class="s-lbl">${esc(T("ss.trash.title", { d: d.keep_days }))}</p>${trash}${ctrash}` : ""}`, async (b, bg) => {
    if (b.dataset.ssres) return ssResume(slug, b.dataset.ssres, b);
    if (b.dataset.ssdel) { bg.remove(); return part("spacedel").then((m) => m.project({ id: `s:${slug || ""}:${b.dataset.ssdel}`, name: b.dataset.ssdel })); }
    if (b.dataset.sscrest) return busy(b, T("ss.res.wait"), async () => {
      try { const r = await api("/api/chat/restore", ssBody(slug, { id: b.dataset.sscrest })); bg.remove(); toast(T("sd.back", { n: r.title || r.folder }) + (r.project_restored ? " " + T("ss.trash.with", { f: r.project_restored }) : ""), 4000); await refresh(); ssClosed(slug); }
      catch (e) { toast(errText(e, "Не получилось"), 5000); }
    });
    if (b.dataset.ssrest) return busy(b, T("ss.res.wait"), async () => {
      try { const r = await api("/api/space/restore", ssBody(slug, { id: b.dataset.ssrest })); bg.remove(); toast(T("ss.trash.done", { n: r.folder }), 4000); ssClosed(slug); }
      catch (e) { toast(errText(e, "Не получилось"), 5000); }
    });
  });
}

function spaceTaskForm() {
  const list = (spacesInfo?.tenants || []).filter((t) => t.ready !== false);
  if (!list.length) return toast("Нет готовых пространств — docs/TENANTS.md", 4000);
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.space-task");
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>Поставить задачу в пространстве</h3>
    <div class="field" style="margin:4px 16px 10px"><label for="stSpace">Пространство</label><select id="stSpace">${list.map((t) => `<option value="${esc(t.slug)}">${esc(t.title)}</option>`).join("")}</select></div>
    <div class="field" style="margin:0 16px 10px"><label for="stName">Название сессии — так её увидит тестировщик</label><input id="stName" maxlength="60" autocomplete="off" placeholder="Сверка счетов за октябрь"></div>
    <div class="field" style="margin:0 16px 0"><label for="stTask">Задание — первое сообщение агенту</label><textarea id="stTask" rows="4" placeholder="Разбери выгрузку в папке inbox и составь реестр"></textarea></div>
    <p class="note" id="stErr" style="margin:8px 16px 0">Сессия откроется в пространстве; задание уйдёт, как только агент будет готов.</p>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="stOk">Поставить</button></div></div>`;
  document.body.append(bg);
  $("stOk").onclick = () => busy($("stOk"), "Открываю…", async () => {
    try { const r = await api("/api/space/task", { space: $("stSpace").value, name: $("stName").value, task: $("stTask").value });
          bg.remove(); toast("Сессия «" + r.name + "» открыта в пространстве"); await refresh(); openSession(r.id); }
    catch (e) { $("stErr").textContent = errText(e, "Не получилось"); $("stErr").style.color = "var(--status-danger)"; }
  });
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) bg.remove(); });
}

async function deviceSheet() {
  let pk = false; try { pk = (await api("/api/login/methods")).passkey && passkeyOk(); } catch (e) { /* без ключей */ }
  const bg = sSheet(hv("settings.device"), T("dev.title"), `<p class="note">${esc(T("dev.note"))}</p>
    <div class="scn-opts">${pk ? sChip(false, 'data-pk="1"', T("dev.passkey"), ic("key")) : ""}${sChip(false, 'data-link="1"', T("dev.link"), ic("phone"))}${isGuest() ? sChip(false, 'data-tg="1"', T("dev.tg"), ic("send")) : ""}</div>
    ${isGuest() ? `<p class="note">${esc(T("dev.tg.note"))}</p>` : ""}<div id="devOut"></div>`, async (b) => {
    const out = $("devOut");
    if (b.dataset.cp) return copyText(b.dataset.cp, T("dev.copied"));
    if (b.dataset.pk) {
      try {
        const r = await api("/api/passkeys/options", {});
        const cred = await pkCall("create", pkCreation(r.options));
        await api("/api/passkeys/add", { id: r.id, credential: pkJson(cred), name: deviceName() });
        haptic("notificationOccurred", "success"); out.innerHTML = `<div class="result ok">${ic("check")}<span>${esc(T("dev.pk.done"))}</span></div>`;
      } catch (e) { out.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(pkError(e))}</span></div>`; }
    }
    if (b.dataset.link) {
      try {
        const r = await api("/api/invite/device", {}), link = location.origin + r.path;
        out.innerHTML = `<p class="note">${esc(T("dev.link.ready"))}</p>${invQr(link)}<p class="note">${esc(T("dev.link.code"))}</p>
          <div class="inv-codebig">${esc(r.code)}</div><div class="inv-url">${esc(link)}</div><div class="scn-opts">${sChip(false, `data-cp="${esc(link)}"`, T("dev.copy"), ic("copy"))}</div>`;
      } catch (e) { out.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(errText(e, "Не получилось"))}</span></div>`; }
    }
    if (b.dataset.tg) return linkTelegram(out, bg);
  });
}

async function sfFiles(w) {
  if (!w) return;
  let d; try { d = await api("/api/space/files?w=" + encodeURIComponent(w)); } catch (e) { return toast(errText(e, "Не получилось"), 5000); }
  const now = nowSec();
  const rows = (d.files || []).map((x) => `<div class="ss-row"><b>${esc(x.name)}</b><small>${esc(sfSize(x.size))} · ${esc(agoText(x.changed, now, true))}</small>
      <div class="scn-opts">${sChip(false, `data-sfget="${esc(x.name)}"`, T("sf.get"), ic("down"))}</div></div>`).join("");
  const bg = sSheet(hv("sheet.space-files"), T("sf.title"), `<p class="note">${esc(T("sf.hint"))}${d.free != null ? " " + esc(T("sf.free", { n: sfSize(d.free) })) : ""}</p>
    <button class="btn" type="button" data-sfup="1">${ic("attach")}${esc(T("sf.up"))}</button><input type="file" multiple hidden data-sfin>
    ${rows || `<p class="note">${esc(T("sf.empty"))}</p>`}`, (b) => {
    if (b.dataset.sfget) return sfGet(w, b.dataset.sfget, b);
    if (b.dataset.sfup) bg.querySelector("[data-sfin]").click();
  });
  bg.querySelector("[data-sfin]").onchange = async (e) => {
    const list = [...e.target.files]; e.target.value = "";
    const b = bg.querySelector("[data-sfup]"), done = [];
    await busy(b, T("sf.up.wait"), async () => {
      for (const f of list) { try { done.push((await sfPut(w, f)).name); } catch (err) { toast(T("sf.up.fail", { n: f.name, e: errText(err, "Не получилось") }), 6000); } }
    });
    if (!done.length) return;
    bg.remove(); toast(T("sf.up.done", { n: done.join(", ") }), 4000);
    const inp = meta?.space && SIM.on ? $("sInput") : $("input");          // сказать агенту — одним касанием «Отправить»
    if (inp) { inp.value = (inp.value ? inp.value + "\n" : "") + T("sf.msg", { n: done.join(", ") }); fitLines(inp); sync(); inp.focus(); }
  };
}

function ssClose(s, done) {                              // s: {id, name, space}; done — после закрытия (например, «Удалить»)
  sSheet(hv("sheet.space-close"), T("ss.close.title", { n: s.name }), `<ul class="s-notes"><li>${esc(T("ss.close.what"))}</li>
    <li>${esc(T("ss.close.keep"))}</li><li>${esc(T("ss.close.lost"))}</li></ul>
    <button class="btn" type="button" data-ssok="1">${ic("power")}${esc(T("ss.close.go"))}</button>`, (b, bg) => b.dataset.ssok && run(b, bg, false));
  function run(b, bg, force) {
    return busy(b, T("ss.close.wait"), async () => {
      try {
        const d = await api("/api/space/close", ssBody(s.space, { w: s.id, force }));
        bg.remove();
        if (d.result === "busy" && !force) {          // агент работает — спросить «прервать работу?»
          return sSheet(hv("sheet.space-close"), T("ss.busy.title"), `<p>${esc(T("ss.busy.text"))}</p>
            <button class="btn danger" type="button" data-ssforce="1">${ic("stop")}${esc(T("ss.busy.go"))}</button>`, (b2, bg2) => b2.dataset.ssforce && run(b2, bg2, true), T("ss.busy.no"));
        }
        if (d.result !== "closed") return toast(T("ss.close.not"), 5000);
        toast(d.draft ? T("ss.close.draft") : T("ss.close.done"), 5000);
        if (FOCUS) return focusGone();
        if (s.id === current) back(); else refresh();
        if (meta?.space) window.sLoad?.();
        done && done(d.folder);
      } catch (e) { toast(errText(e, "Не получилось"), 5000); }
    });
  }
}

// «Удалить» сессию модуля: расписание выключается навсегда, папка — в корзину пульта; второе подтверждение — именем папки.
function moduleDelete(s) {
  const name = (s.path || "").split("/").pop();
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.module-delete");
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>Удалить «${esc(name)}»?</h3>
    <p class="note" style="margin:4px 16px 8px">Сессия закроется, расписание агента выключится навсегда, папка с файлами уйдёт в корзину пульта (вернуть — перенести обратно). Чтобы удалить, введите имя папки: <b>${esc(name)}</b></p>
    <div class="field" style="margin:0 16px"><input id="mdName" autocomplete="off" autocapitalize="off" spellcheck="false"></div>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn danger" id="mdOk" disabled>Удалить</button></div></div>`;
  document.body.append(bg);
  const inp = $("mdName"), ok = $("mdOk"); inp.focus();
  inp.oninput = () => { ok.disabled = inp.value.trim() !== name; };
  ok.onclick = () => busy(ok, "Удаляю…", async () => {
    try { const r = await api("/api/module/delete", { w: s.id, confirm: inp.value.trim() }); bg.remove(); toast("Удалено, расписание выключено. Папка — в " + r.trash, 6000); if (s.id === current) back(); else refresh(); }
    catch (e) { toast(errText(e, "Не получилось"), 5000); }
  });
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) bg.remove(); });
}

function scheduleSheet(s, after) {
  const sc = s.schedule; if (!sc) return;
  const set = async (state) => {
    try { const r = await api("/api/module/schedule", { w: s.id, state }); s.schedule = r; toast(state === "on" ? "Расписание включено: " + schedLabel(r) : state === "paused" ? "Расписание приостановлено — включите, когда нужно" : "Расписание выключено", 4500); refresh(); after?.(); }
    catch (e) { toast(errText(e, "Не получилось"), 5000); }
  };
  helpSheet("sheet.schedule");
  sheet(`Расписание «${s.name}»`, [
    { info: true, icon: "cal", label: sc.text, sub: sc.state === "on" ? schedLabel(sc) : sc.state === "paused" ? "приостановлено: агент не запускается, пока не включите" : "выключено: агент сам не запускается" },
    { label: "Включено", icon: "play", on: sc.state === "on", sub: "агент запускается сам в это время", run: () => set("on") },
    { label: "Приостановить", icon: "pause", on: sc.state === "paused", sub: "не запускать, пока не включу", run: () => set("paused") },
    { label: "Выключить", icon: "x", on: sc.state === "off", sub: "сам больше не запускается; включить можно здесь же", run: () => set("off") },
  ]);
}

function notifySheet(s) {
  helpSheet("sheet.session");
  const set = (level) => api("/api/notify/level", { w: s.id, level }).then((d) => { toast("Уведомления: " + NOTIFY_T[d.notify]); refresh(); }, (e) => toast(errText(e, "Не получилось"), 4000));
  const me = meta?.role !== "owner";                 // человек: свои уведомления на телефон (people.json), не бот владельца
  sheet("Уведомления: " + (s.title || s.name), [
    { label: "Все", sub: me ? "ответы и вопросы — приходят на телефон" : "ответы, вопросы и ошибки", icon: "bell", on: s.notify_own && s.notify === "all", run: () => set("all") },
    { label: me ? "Только вопросы" : "Только вопросы и ошибки", sub: me ? "когда Claude ждёт вашего ответа" : "Claude спрашивает или что-то сломалось", icon: "bell", on: s.notify_own && s.notify === "input", run: () => set("input") },
    { label: "Тихо", sub: me ? "ничего на телефон; в панели всё видно" : "ничего в Telegram; в панели всё видно", icon: "bell", on: s.notify_own && s.notify === "muted", run: () => set("muted") },
    { label: me ? "Как обычно (все)" : "Как в настройках бота", sub: "убрать свою настройку", icon: "refresh", on: !s.notify_own, run: () => set("inherit") },
    ...(isGuest() ? [{ label: "Получать ответы в Telegram", sub: "подключить — ответы придут, даже когда страница закрыта", icon: "send", run: () => part("invite").then((m) => m.tgConnect()) }] : []),
    ...(me ? [{ label: "Включите уведомления на телефоне", sub: "Настройки → Уведомления: без этого пуши не придут", icon: "phone", run: () => part("push").then((m) => m.open()) }] : [])]);
}

async function chatTrash() {  // «Корзина чатов»: удалённые (вернуть) и скрытые (показать снова)
  let d; try { d = await api("/api/chat/trash"); } catch (e) { return toast(errText(e, "Не получилось"), 4000); }
  const when = (ts) => ts ? new Date(ts * 1000).toLocaleString(LANG === "en" ? "en-GB" : "ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
  helpSheet("sheet.chat-trash");
  sheet("Корзина чатов", [
    { info: true, icon: "help", label: "Удалённые чаты лежат в корзине пульта", sub: `через ${d.keep_days || 30} дней удаляются окончательно; «Вернуть» — переписка снова в проекте` },
    ...(d.trash.length ? [{ head: "Удалённые" }, ...d.trash.map((x) => ({ label: x.title || "Без названия", icon: x.warn ? "warn" : "chat",
      sub: [x.warn ? (x.days_left > 0 ? `удалится через ${x.days_left} дн.` : "удалится сегодня") : "", x.project_name, "удалён " + when(x.at), x.warn ? "нажмите — «Вернуть»" : "нажмите — вернуть"].filter(Boolean).join(" · "), run: () => chatRestore(x.id) }))] : [{ info: true, icon: "trash", label: "Удалённых нет" }]),
    ...(d.hidden.length ? [{ head: "Скрытые" }, ...d.hidden.map((x) => ({ label: x.title || "Без названия", icon: "chat", sub: [x.project_name, "нажмите — показать в списке"].filter(Boolean).join(" · "),
      run: () => api("/api/project/chat", { id: x.project, sid: x.sid, hidden: false }).then(() => { toast("Чат снова в списке"); projDone = null; if (proj && projTab === "done") loadDone(); }, (e) => toast(errText(e, "Не получилось"), 4000)) }))] : []),
  ]);
}

function inviteReady(r, title, who) {             // владелец: приглашение (или ссылка входа человека) готово
  const link = location.origin + r.path, hint = r.hint || r.path.split("/").pop().slice(0, 6);
  copyText(link, "Ссылка скопирована");
  sSheet(hv("sheet.invite-ready"), who ? "Вход на другом устройстве: " + who : "Приглашение в «" + title + "»",
    `<p class="note">${who ? "Отправьте человеку ссылку или покажите QR — он откроет её на новом устройстве и сразу войдёт."
      : "Отправьте человеку ссылку или покажите QR — пусть наведёт камеру телефона. Можно продиктовать код: экран входа → «Есть код приглашения?». Telegram не нужен."}</p>
    ${invQr(link)}<div class="inv-codebig">${esc(r.code || "")}</div><div class="inv-url">${esc(link)}</div>
    <div class="scn-opts">${sChip(false, 'data-cp="link"', "Скопировать ссылку", ic("copy"))}${sChip(false, 'data-cp="code"', "Скопировать код", ic("copy"))}</div>
    <p class="note">${esc(r.uses !== undefined && invTerms ? invTerms(r) : "24 часа, один вход: после него ссылка и код сгорают.")} Отозвать — gas-pult invite revoke ${esc(hint)}</p>`,
    (b) => { if (b.dataset.cp) copyText(b.dataset.cp === "code" ? r.code : link, b.dataset.cp === "code" ? "Код скопирован" : "Ссылка скопирована"); });
}

// «Удалить» сессию (окно) или завершённый чат — плашкой «Отменить» вместо окна «Вы уверены?» (план UX, пункт 9).
// Запрос уходит на сервер СРАЗУ (#179 P1.4: раньше — через 5 с, и закрытая за это время панель не удаляла ничего,
// сессия «возвращалась»). «Отменить» — вернуть переписку из корзины пульта. Фоновые задачи — «Удалить
// принудительно»; другая причина отказа — текстом сервера, не молча.
async function chatDelete(body, name) {
  if (!body.confirmed) return part("chatdel").then((m) => m.ask(body, name, body.w ? "open" : ""));   // сначала понятное «да»
  const label = name || "чат", done = () => proj && projTab === "done" && loadDone();
  if (body.w) { NAV.gone.add(body.w); sessions = sessions.filter((x) => x.id !== body.w); }
  else if (projDone?.chats) { projDone = { ...projDone, chats: projDone.chats.filter((c) => c.sid !== body.sid) }; renderProject(); }
  if (body.w && body.w === current && view === "session") back(); else renderNav();
  let d;
  try { d = await api("/api/chat/delete", body); }
  catch (e) {
    if (body.w) NAV.gone.delete(body.w); projDone = null; await refresh(); done();
    if (e.code === "force") return helpSheet("session.menu"), sheet(`Удалить «${label}»?`, [
      { info: true, icon: "warn", label: errText(e, "Не получилось"), sub: "фоновые задачи остановятся; переписка уйдёт в корзину пульта" },
      { label: "Удалить принудительно", icon: "trash", danger: true, run: () => chatDelete({ ...body, force: true }, name) }]);
    return toast("Не удалено. " + errText(e, "Повторите"), 5000);
  }
  if (body.w) NAV.gone.delete(body.w); projDone = null; refresh(); done();
  const why = d.kept ? ` · переписка осталась: она открыта в «${d.kept}»` : d.schedule === "paused" ? " · расписание на паузе" : "";
  if (d.trash) undoBar(`Удалено: «${label}»${why}${d.draft ? " · неотправленный текст — в корзине вместе с перепиской" : ""}`, () => chatUndo(d.trash, !!body.w, label), () => {}, d.draft ? 12000 : 8000);
  else if (d.draft) toast("В поле ввода был неотправленный текст — он в корзине вместе с перепиской", 4500);
  else toast(`Удалено: «${label}»${why}`, 4000);
}

async function loadMcp(fresh) {
  const t0 = performance.now();
  await dictReady;                                     // разделы и подписи — из словаря
  [LOGOS, CONN] = await Promise.all([LOGOS || part("logos").catch(() => null), CONN || part("connections").catch(() => null), part("connfold").catch(() => null)]);   // складывание — до первой отрисовки
  if (!CONN) { $("integrationsView").innerHTML = `<div class="result bad">${ic("warn")}<span>«Подключения» не загрузились — проверьте связь и обновите страницу</span></div>`; return; }
  const owner = meta?.role === "owner" && !FOCUS;      // участнику — только его сервисы; модели, ключи и голос — владельцу
  if (view === "home") setSub(owner ? "<span>голос, ключи API и сервисы</span>" : "<span>ваши сервисы</span>");
  const box = $("integrationsView");
  box.innerHTML = (owner ? '<div id="healthBox" data-owner></div>' : "") + '<div id="mcpBox" data-tour="integrations"></div>' + (owner ? '<div id="fbBox" data-owner></div><div id="voiceBox"></div>' : "");   // «Модели» — раздел «ИИ-модели и агенты» каталога
  const first = mcpData?.presets && mcpData.cats ? { ...mcpData, servers: fresh ? null : mcpData.servers } : CONN.cached();
  if (first) { mcpData = first; renderMcp(); } else $("mcpBox").innerHTML = CONN.skeleton();
  if (owner) { $("fbBox").innerHTML = '<div class="section">Запасные</div>' + skelCard; $("voiceBox").innerHTML = skelCard; part("connhealth").then((m) => m.section($("healthBox"))).catch(() => {}); }   // состояние подключений: проверка работой (T072 п.8)
  box.dataset.paint = Math.round(performance.now() - t0);   // замер: до первого вида каталога, мс
  const q = (u) => api(u).then((v) => ({ v }), (e) => ({ e }));
  const bad = (el, e) => {
    if (!$(el)) return;
    $(el).innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(errText(e, "Не получилось"))}</span></div><button type="button" class="btn ghost sm" data-retry="1" style="width:auto;margin-top:8px">Повторить</button>`;   // T717
    $(el).querySelector("[data-retry]").onclick = (ev) => busy(ev.currentTarget, "Загружаю…", () => loadMcp(true));
  };
  const full = q("/api/mcp" + (fresh ? "?fresh=1" : ""));
  const rest = owner ? Promise.all([q("/api/providers"), q("/api/voice/cards"), q("/api/fallback")]) : null;
  if (!first) {
    const c = await q("/api/mcp?catalog=1");
    if (!box.isConnected) return;
    if (c.v && !mcpData?.servers) { mcpData = c.v; CONN.remember(c.v); renderMcp(); box.dataset.paint = Math.round(performance.now() - t0); }
  }
  full.then((m) => {
    if (!box.isConnected) return;
    if (m.e) { if (mcpData?.presets) toast("Статусы подключений не загрузились. " + errText(m.e, "Повторите позже"), 6000, { label: "Повторить", run: () => loadMcp(true) }); else bad("mcpBox", m.e); return; }
    const had = !!$("connQ"); mcpData = m.v; CONN.remember(m.v); renderMcp(had); box.dataset.full = Math.round(performance.now() - t0);
  });
  if (!rest) return;
  const [pr, vc, f] = await rest;
  if (!box.isConnected) return;
  if (f.e) $("fbBox").innerHTML = `<div class="section">Запасные</div><div class="result bad">${ic("warn")}<span>${esc(errText(f.e, "Не получилось"))}</span></div>`; else { fb = f.v; renderFallback(); }
  if (pr.e || vc.e) bad("voiceBox", pr.e || vc.e); else { prov = pr.v; vcards = vc.v; renderVoice(); }
}

Object.assign(window, { ssClosed, spaceTaskForm, deviceSheet, sfFiles, ssClose, moduleDelete, scheduleSheet, notifySheet, chatTrash, inviteReady, chatDelete, loadMcp });
