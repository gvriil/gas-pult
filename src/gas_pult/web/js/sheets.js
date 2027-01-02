// Редкие листы и экраны ядра, вынесенные из index.html (T165, потолок размера страницы; §19 «lazy loading»).
// Грузятся при первом открытии: в index.html остался вызов-заглушка с тем же именем — она ждёт часть (`part("sheets")`)
// и зовёт настоящую функцию. Тела — без изменений; общие имена ядра (`$`, `sheet`, `api`, `meta`…) берутся из
// глобальной области страницы. Первый вызов — на сотню миллисекунд позже (один запрос, дальше — из кэша браузера).

function sessionSheet(id) {
  const s = sessions.find((x) => x.id === id); if (!s) return;
  helpSheet("sheet.session");
  const devItems = [
    ...[{ label: "Показать подробности", icon: "eye", sub: "модель, папка, контекст, расход, экран", run: () => chatDetails(id) }],
    ...(meta?.role !== "viewer" && !FOCUS_DEMO() ? [{ label: "Команды агента", icon: "bolt", sub: "сжать разговор, очистить, статус — /compact, /clear, /status", run: () => ACTIONS.commands() }] : []),   // из «4 квадратов» (Gemini №2)
    ...(!FOCUS && !POP_KIND ? [{ label: "Открыть в отдельном окне", icon: "ext", sub: "этот чат в новом окне браузера — здесь всё остаётся",
      run: () => window.open("/w/chat/" + encodeURIComponent(id), "_blank") }] : []),
    ...(!FOCUS && (s.harness || "claude") === "claude" ? [{ label: "Шаги агента", icon: "tasks", sub: "что делал агент: сообщение → инструменты → ответ", run: () => part("steps").then((m) => m.open(s)) }] : []),
    ...(canRepos(s) ? [{ label: "Репозитории GitHub", icon: "folder", sub: s.repos?.length ? "подключено: " + s.repos.map((r) => r.name).join(", ") : "подключить репозиторий GitHub к этому чату — без перезапуска", run: () => repoSheet(id) }] : []),
    ...(s.space || FOCUS ? [] : [{ label: "Сделать чат активным", sub: "ответы в чате бота будут от этого чата", icon: "place", run: () => api("/api/active", { w: id }).then(() => { toast("Теперь активная: " + s.name); refresh(); }) }]),
  ];
  sheet(dn(s), shortMenu(menuOrder([
    ...(!FOCUS && !split() ? [{ label: "Настройки", icon: "settings", sub: "тема, вход, подключения, команда", run: () => $("settingsBtn").click() }] : []),   // телефон: шапка чата без ⚙ — вход здесь (отзыв 21.12)
    ...(isBoss() && !FOCUS && !split() ? [{ label: "Пользователи", icon: "place", sub: "кто входит в пульт, роли и что видят сотрудники", run: () => peopleSheet() }] : []),
    { label: "Тур по экрану", icon: "spark", sub: "что есть на этом экране — по шагам", run: () => FOCUS ? part("focustour").then((m) => m.start()) : startTour(tourKind(), true) },
    ...(SLINK ? [{ label: "Сохранить вход", icon: "lock", sub: "почта, Telegram или Face ID — потом откроется без ссылки", run: () => part("focusauth").then((m) => m.save()) }] : []),   // ссылка на пространство
    ...(!FOCUS_DEMO() ? [{ label: "Сообщить об ошибке", icon: "bug", sub: "команда получит задачу и снимок экрана", run: () => part("bugreport").then((m) => m.open(id)) }] : []),   // и в «⋯» — рядом с туром (владелец 23.11: все функции видны)
    ...(cleanTop() && dev() && tab === "chat" ? [{ label: "Экран терминала", icon: "term", run: () => setTab("screen") }] : []),
    // телефон: «Экран», «Задачи» и «Входящие» из шапки чата — сюда (T332)
    ...(matchMedia("(max-width: 520px)").matches && !FOCUS ? [
      ...($("screenBtn") && !$("screenBtn").hidden && !(cleanTop() && dev() && tab === "chat") ? [{ label: "Показать экран терминала", icon: "term", run: () => $("screenBtn").click() }] : []),
      ...($("tasksTop") && !$("tasksTop").hidden ? [{ label: "Открыть задачи", icon: "tasks", run: () => $("tasksTop").click() }] : []),
      ...($("inboxBtn") ? [{ label: "Открыть входящие", icon: "bell", run: () => $("inboxBtn").click() }] : []),
      { label: "Изменить тему и размер текста…", icon: "settings", run: () => ACTIONS.ease() }] : []),
    ...(cleanTop() && (FOCUS_PROJ() || FOCUS_MULTI()) ? [{ label: FOCUS_PROJ() ? `Чаты проекта «${meta.focus.name}»` : "Чаты по ссылке", icon: "folder", run: () => focusProjSheet() }] : []),
    ...(cleanTop() && FOCUS && meta?.focus?.exp ? [{ info: true, label: (FOCUS_DEMO() ? "Демо до " : "Вход по ссылке — до ") + new Date(meta.focus.exp * 1000).toLocaleDateString("ru-RU", { day: "numeric", month: "long" }), icon: "lock" }] : []),
    ...(dev() && devItems.length ? [{ label: "Для разработчика", icon: "term", sub: "подробности, команды агента, шаги, репозитории", run: () => sheet("Для разработчика", shortMenu(devItems), undefined, "sheet.session.dev") }] : []),
    ...(["owner", "admin"].includes(meta?.role) && !FOCUS && !s.space && (s.harness || "claude") === "claude" ? [{ label: "Интеграции чата", icon: "puzzle", sub: s.mcp_off?.length ? "выключено: " + s.mcp_off.length : "все включены", run: () => part("newchat").then((m) => m.chatMcp(s)) }] : []),
    ...(s.space && meta?.role === "owner" && !FOCUS ? [{ label: "Подключиться", sub: "читать и писать в сессию тестировщика; он увидит «Владелец подключился»", icon: "flask", run: () => spaceConnect(id) }] : []),
    ...((meta?.role === "owner" || (meta?.role !== "viewer" && s.own)) && !FOCUS && s.notify ? [{ label: "Уведомления: " + NOTIFY_T[s.notify], sub: s.notify_own ? "своя настройка этого чата" : "как в настройках бота", icon: "bell", run: () => notifySheet(s) }] : []),
    ...(meta?.role !== "viewer" && !FOCUS && !s.space ? [pinItem(s, { w: id }, s.title || s.name)] : []),
    ...(meta?.role !== "viewer" && !FOCUS ? [{ label: "Корзина чатов", icon: "trash", sub: "удалённые чаты — вернуть; скрытые — показать снова", run: () => chatTrash() }] : []),
    ...(meta?.role !== "viewer" && !FOCUS_DEMO() ? [{ label: "Переименовать", icon: "edit", run: () => renameSession(s) }] : []),
    ...((meta?.role === "owner" || (meta?.role !== "viewer" && (s.own || s.space))) && !FOCUS && (s.harness || "claude") === "claude" && projOn() ? [{ label: "Перенести в проект…", icon: "folder", sub: "переписка та же — чат продолжится в папке другого проекта", run: () => part("chatmove").then((m) => m.open(s)) }] : []),
    ...(FOCUS && !FOCUS_DEMO() ? [{ label: "Открыть на другом устройстве", icon: "qr", sub: "компьютер или планшет — QR и ссылка на 15 минут", run: focusDev }] : []),
    ...(FOCUS && meta?.focus?.browser ? [{ label: "Подключить браузер", icon: "monitor", sub: "пульт будет работать в Chrome/Edge на вашем компьютере", run: () => part("bridge").then(() => bridgeSheet()) }] : []),
    ...((meta?.role === "owner" || (meta?.role !== "viewer" && s.own)) && !FOCUS ? [{ label: "Создать фокус-ссылку", icon: "qr", sub: "только этот чат на другом устройстве — ссылка и QR, без входа в пульт", run: () => focusLink(id) }] : []),
    ...(s.schedule && meta?.role !== "viewer" ? [{ label: "Настроить расписание", icon: "cal", sub: s.schedule.text + " · " + schedLabel(s.schedule), run: () => scheduleSheet(s) }] : []),
    ...(meta?.role === "owner" && !s.space ? [{ label: "Завершить чат", sub: "Claude выйдет штатно, переписка сохранится", icon: "power", run: () => confirmClose(id) }] : []),
    ...(meta?.role === "owner" && s.schedule ? [{ label: "Удалить", icon: "x", danger: true, sub: "расписание выключится навсегда, папка — в корзину", run: () => moduleDelete(s) }] : []),
    ...((meta?.role === "owner" || (meta?.role !== "viewer" && s.own)) && !s.space && !s.schedule && !FOCUS ? [{ label: "Удалить", icon: "trash", danger: true, sub: "окно закроется, переписка — в корзину пульта; можно вернуть", run: () => chatDelete({ w: id }, s.title || s.name) }] : []),
    ...(meta?.role === "owner" && s.status === "stopped" && !FOCUS ? [stoppedItem()] : []),
    ...(s.space && meta?.role !== "viewer" ? [
      { label: T("ss.close.item"), sub: T("ss.close.sub"), icon: "power", run: () => ssClose(s) },
      { label: T("ss.del.item"), sub: T("ss.del.sub"), icon: "trash", danger: true, run: () => part("spacedel").then((m) => m.chat(s)) },
      { label: T("ss.list.title"), sub: T("ss.list.sub"), icon: "folder", run: () => ssClosed(s.space) },
      { label: T("sf.title"), sub: T("sf.sub"), icon: "file", run: () => sfFiles(s.id) }] : []),
  ])));
}

// «⋯» чата: сначала действия над самим чатом, потом общие разделы («Настройки», «Пользователи», «Корзина чатов»), «Удалить» — строго последним (T452)
const MENU_NOUNS = new Set(["Настройки", "Пользователи", "Корзина чатов"]);
const menuOrder = (xs) => [...xs.filter((x) => !x.danger && !MENU_NOUNS.has(x.label)), ...xs.filter((x) => !x.danger && MENU_NOUNS.has(x.label)), ...xs.filter((x) => x.danger)];

function loginSheet(l, w) {
  const name = sessions.find((x) => x.id === w)?.name || w, who = l.service || LOGIN_KIND[l.kind] || "сервис";
  const host = (() => { try { return new URL(l.url).host; } catch (e) { return ""; } })();
  const asks = l.wants === "url" ? { ph: "http://localhost:…/callback?code=…", t: "Страница после входа не загрузится — так и должно быть. Скопируйте её адрес и вставьте:" }
    : l.wants === "code" || l.kind === "claude" ? { ph: "Код со страницы входа", t: "Сайт покажет код — скопируйте его и вставьте сюда:" } : null;
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.classList.add("login-bg"); bg.dataset.help = hv("sheet.login");
  bg.innerHTML = `<div class="sheet" role="dialog" aria-labelledby="loginH"><h3 id="loginH">Нужен вход: ${esc(who)}</h3>
    <p class="note" style="margin:0 16px 8px">Окно «${esc(name)}» просит войти. Пароль вводится на сайте ${esc(host || "сервиса")} — панель его не видит.</p>
    <ol class="login-steps">
      ${l.code ? `<li><p class="lt">Код для страницы входа:</p><div class="login-code"><code id="loginOtp">${esc(l.code)}</code><button class="btn sm ghost" type="button" data-la="copy">${ic("copy")}Копировать</button></div></li>` : ""}
      <li><p class="lt">${l.code ? "Откройте страницу и введите этот код:" : "Откройте страницу входа и войдите как обычно:"}</p>
        ${alr(l.url, 'data-la="open"')}<div class="login-url">${esc(l.url)}</div></li>
      ${asks ? `<li><p class="lt">${esc(asks.t)}</p><div class="login-in"><input id="loginIn" type="text" autocomplete="one-time-code" spellcheck="false" maxlength="512" placeholder="${esc(asks.ph)}" aria-label="${esc(asks.ph)}">
        <button class="btn sm ghost" type="button" data-la="send">${ic("send")}В окно</button></div></li>` : ""}
      <li><p class="lt">Вошли — проверим, что окно больше не ждёт:</p><button class="btn sm ghost" type="button" data-la="check">${ic("check")}Готово — проверить</button><div id="loginRes"></div></li>
    </ol>
    <button class="cancel" data-close>Закрыть</button></div>`;
  document.body.append(bg);
  const res = (ok, text) => { bg.querySelector("#loginRes").innerHTML = `<div class="result ${ok ? "ok" : "bad"}">${ic(ok ? "check" : "warn")}<span>${esc(text)}</span></div>`; };
  bg.addEventListener("click", async (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) return bg.remove();
    const b = e.target.closest("[data-la]"); if (!b) return;
    if (b.dataset.la === "copy") return copyText(l.code, "Код скопирован");
    if (b.dataset.la === "open") return openUrl(l.url);
    if (b.dataset.la === "send") {
      const inp = bg.querySelector("#loginIn"), code = inp.value.trim();
      if (!code) { inp.focus(); return toast(l.wants === "url" ? "Вставьте адрес страницы после входа" : "Вставьте код со страницы входа"); }
      if (/[\u0000-\u001f\u007f]/.test(code) || code.length > 512) return toast("Нужна одна строка до 512 знаков");
      return busy(b, "Отправляю…", async () => {
        try { await api("/api/login/code", { w, code }); inp.value = ""; toast("Отправлено в окно"); } catch (err) { res(false, err.message); }
      });
    }
    if (b.dataset.la === "check") return busy(b, "Проверяю…", async () => {
      try {
        const d = await api("/api/login/check", { w, kind: l.kind });
        res(d.ok, d.text); haptic("notificationOccurred", d.ok ? "success" : "error");
        if (d.ok) setTimeout(() => bg.remove(), 1500);
      } catch (err) { res(false, err.message); }
    });
  });
}

function openHelp() {
  useMark("stuck.help:" + (USE.cur || "home"));
  if (document.querySelector(".help-bg")) return;
  const bg = document.createElement("div"); bg.className = "sheet-bg help-bg"; bg.ctx = helpContext();
  bg.innerHTML = `<div class="sheet help" role="dialog" aria-label="${esc(L("help.title", "Помощник"))}"><h3>${ic("help", "s16")}${esc(L("help.title", "Помощник"))}</h3><div class="hwhere"></div>
    <div class="hmsgs" aria-live="polite"></div><div class="hchips"></div><div class="hmore">${view === "login" ? "" : `<button class="btn ghost sm htour" data-tour-here>${ic("spark", "s16")}${SIM.on ? esc(L("help.tour", "Показать тур")) : "Показать тур по этому экрану"}</button>`}${view === "login" ? "" : `<button class="btn ghost sm htour" data-legend-here>${ic("help", "s16")}${esc(L("help.legend", "Что значат значки и точки"))}</button>`}${meta?.role === "owner" && !SIM.on && view !== "login" ? `<button class="btn ghost sm htour" data-demo-here>${ic("flask", "s16")}Демо и тесты</button>` : ""}</div>
    <form class="hrow"><input name="q" maxlength="500" autocomplete="off" enterkeyhint="send" placeholder="${esc(L("help.ask", "Спросите, что непонятно…"))}" aria-label="${esc(L("help.ask.aria", "Вопрос помощнику"))}">
      <button class="hsend" type="submit" aria-label="${esc(L("help.send", "Спросить"))}">${ic("send")}</button></form>
    <button class="cancel" data-close>${esc(L("help.close", "Закрыть"))}</button></div>`;
  bg.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (e.target === bg || b?.hasAttribute("data-close")) return bg.remove();   // лист под ним остаётся
    if (!b) return;
    if (b.hasAttribute("data-legend-here")) { bg.remove(); return legend(); }
    if (b.hasAttribute("data-tour-here")) { bg.remove(); return SIM.on ? part("ladtour").then((m) => m.start()) : startTour(tourKind(), true); }
    if (b.hasAttribute("data-demo-here")) { bg.remove(); return demoSheet(); }   // «Демо и тесты» — здесь (#203)
    const id = b.closest(".ha")?.dataset.id;
    if (b.dataset.chip) return helpAsk(bg, { chip: b.dataset.chip }, b.textContent);
    if (b.dataset.fb) {
      b.parentElement.querySelectorAll(".hfb").forEach((x) => x.classList.toggle("on", x === b));
      api("/api/help/feedback", { id, useful: b.dataset.fb === "1" }).catch(() => {});
      return toast(b.dataset.fb === "1" ? L("help.thanks", "Спасибо!") : L("help.thanks.bad", "Спасибо — поправим подсказку"));
    }
    if (b.dataset.go) {
      api("/api/help/feedback", { id, action: b.dataset.go }).catch(() => {}); haptic("selectionChanged");
      return b.dataset.enable ? enableAndGo(b.dataset.enable, b.dataset.go) : go(b.dataset.go);
    }
  });
  bg.querySelector("form").addEventListener("submit", (e) => {
    e.preventDefault(); const inp = e.target.q, q = inp.value.trim(); if (!q) return inp.focus();
    inp.value = ""; helpAsk(bg, { q }, q);
  });
  document.body.append(bg);
  helpAsk(bg, { chip: "what" });
}

function moduleView(m) {
  if (!m) return;
  show("mcpForm"); formBack = modulesView; formHelp = hv("module"); helpModule = m.id; $("title").textContent = m.title; setSub(`<span>модуль · ${esc(m.industry)}</span>`);
  const can = meta?.role !== "viewer";
  $("mcpForm").innerHTML = `<div class="mod">
    <div class="hero"><span class="mono">${ic("puzzle")}</span><h2 class="serif">${esc(m.title)}</h2><p>${esc(m.about)}</p></div>
    ${m.description ? `<div class="panel"><p style="margin:0">${esc(m.description)}</p></div>` : ""}
    <div class="section">Подключения</div><div class="panel" id="modIntegr">${moduleIntegr(m)}</div>
    ${m.data_sources?.length ? `<div class="section">Откуда данные</div><div class="panel">${m.data_sources.map((x) => `<div class="mrow">${ic("file")}<div class="ctext"><b>${esc(x.title)}</b><small>${esc(x.kind_title)}${x.about ? " · " + esc(x.about) : ""}</small></div></div>`).join("")}
      <p class="note" style="margin:8px 0 0">Только официальные API и выгрузки клиента.</p></div>` : ""}
    <div class="section">Расписание</div><div class="panel">${m.schedule.length ? m.schedule.map((x) => `<div class="mrow">${ic("wait")}<div class="ctext"><b>${esc(x.when || x.at)} · ${esc(daysText(x.days))}</b><small>${esc(x.title)}</small></div></div>`).join("")
      + '<p class="note" style="margin:8px 0 0">В это время пульт отправит задание в сессию пространства; окна нет — откроет его и сообщит в боте.</p>' : '<p class="note" style="margin:0">Без расписания — работает, когда вы пишете.</p>'}</div>
    ${m.decisions.length ? `<div class="section">Решения кнопками</div><div class="panel">${m.decisions.map((x) => `<div class="mrow">${ic("help")}<div class="ctext"><b>${esc(x.question)}</b>${x.when ? `<small>${esc(x.when)}</small>` : ""}
      <div class="opts">${x.options.map((o) => `<span class="chip accent">${esc(o)}</span>`).join("")}</div></div></div>`).join("")}
      <p class="note" style="margin:8px 0 0">Агент спрашивает вариантами — кнопки приходят в Telegram и появляются в панели.</p></div>` : ""}
    <div class="section">Что будет в папке</div><div class="panel"><div class="conn">${[...m.files, ...(m.skills.length ? [".claude/skills/"] : []), ...(m.agents?.length ? [".claude/agents/"] : [])].map((f) => `<span class="chip">${esc(f)}</span>`).join("")}</div>
      ${m.skills.length ? `<p class="note" style="margin:8px 0 0">Навыки: ${esc(m.skills.join(", "))}${m.uses?.length ? " · общие блоки: " + esc(m.uses.map((u) => u.title).join(", ")) : ""}</p>` : ""}
      ${m.agents?.length ? `<p class="note" style="margin:8px 0 0">Проверяющие: ${m.agents.map((a) => `<b>${esc(a.title)}</b> — ${esc(a.about)}`).join(" ")} Позовите словами: «отдай на слепую проверку».</p>` : ""}</div>
    ${can && m.existing?.length ? `<div class="section">Уже есть</div><div class="panel">${m.existing.map((x) => `<button class="btn ghost" data-mopen="${x.i ?? ""}" data-mw="${esc(x.open || "")}">${ic("folder")}Открыть «${esc(x.folder)}»</button>
      <p class="note" style="margin:-2px 0 10px">${esc(x.path)}${x.changed && agoText(x.changed) ? " · изменено " + esc(agoText(x.changed, nowSec(), true)) : ""}${x.open ? " · чат открыт" : ""}${x.schedule ? " · расписание: " + esc(x.schedule.text) + " — " + esc(schedLabel(x.schedule)) : ""}</p>`).join("")}</div>` : ""}
    ${can ? `<div class="section">${m.existing?.length ? "Создать ещё одно" : "Создать пространство"}</div><div class="panel">
      <div class="field"><label for="modName">Имя папки</label><input id="modName" value="${esc(m.folder)}" autocapitalize="off" spellcheck="false" autocomplete="off">
        <div class="hint">Латиница, цифры, дефис. Папка появится в «${esc(modData?.root || "projects")}»; существующие не перезаписываются.</div></div>
      <button class="btn${m.existing?.length ? " ghost" : ""}" id="modCreate" data-id="${esc(m.id)}">${ic("plus")}${m.existing?.length ? "Создать ещё одно пространство" : "Создать и открыть чат"}</button></div>` : '<p class="viewonly">У вас доступ только на просмотр.</p>'}</div>`;
  if (can && mcpData === null && m.integrations.some((x) => x.kind !== "manual")) api("/api/mcp").then((d) => { mcpData = d; if (view === "mcpForm" && $("modIntegr")) $("modIntegr").innerHTML = moduleIntegr(m); })
    .catch(() => { mcpData = { servers: [], connectors: [], presets: [] }; if ($("modIntegr")) $("modIntegr").innerHTML = moduleIntegr(m); });
}

async function keysSheet() {
  let d; try { d = await api("/api/passkeys"); } catch (e) { return toast(e.message, 4000); }
  const day = (t) => t ? new Date(t * 1000).toLocaleDateString("ru-RU") : "";
  const add = async () => {
    try {
      const r = await api("/api/passkeys/options", {});
      const cred = await pkCall("create", pkCreation(r.options));
      await api("/api/passkeys/add", { id: r.id, credential: pkJson(cred), name: deviceName() });
      haptic("notificationOccurred", "success"); toast("Ключ добавлен"); keysSheet();
    } catch (e) { toast(pkError(e), 5000); }
  };
  const drop = (k) => confirmDanger(`Удалить ключ «${k.name}»? Войти с ним больше не получится.`, () => api("/api/passkeys/remove", { id: k.id }).then(() => { toast("Ключ удалён"); keysSheet(); }).catch((e) => toast(e.message, 4000)));
  helpSheet("settings.keys");
  sheet("Ключи входа", [
    ...(!d.enabled ? [{ info: true, icon: "warn", label: "Не настроено на этом пульте", sub: "владелец включает ключи в config.toml ([passkeys]) — инструкция в docs/AUTH.md" }]
      : !passkeyHere() ? [{ info: true, icon: "warn", label: "Этот браузер не умеет ключи входа", sub: "откройте панель в Safari, Chrome или Edge" }]
      : tg?.initData ? [{ info: true, icon: "ext", label: "Откройте панель в браузере", sub: "в Telegram ключи входа не работают — добавьте ключ из Safari или Chrome по адресу панели" }]
      : [{ label: "Добавить ключ этого устройства", icon: "plus", sub: "Face ID, отпечаток или PIN — закрытый ключ остаётся в устройстве", run: add }]),
    ...d.keys.map((k) => ({ label: k.name, icon: "key", sub: `добавлен ${day(k.created)}` + (k.last_used ? ` · вход ${day(k.last_used)}` : " · ещё не входили") + " — нажмите, чтобы удалить", run: () => drop(k) })),
    ...(d.keys.length ? [] : [{ info: true, icon: "lock", label: "Ключей пока нет", sub: "с ключом можно войти в панель без Telegram" }]),
  ]);
}

function costSheet() {
  const c = costInfo, own = meta?.role === "owner";
  if (!c) return toast("Расход появится после первого ответа Claude");
  const lim = c.limits || {};
  helpSheet("settings.cost");
  sheet("Расход", [
    ...(c.budget ? [{ info: true, icon: "coin", label: c.budget.text, sub: T("bud.sub", { r: usd(c.budget.reserve), d: c.budget.period_days }) }] : []),
    { info: true, icon: "coin", label: `Сегодня: ${c.today.usd == null ? "цена неизвестна" : usd(c.today.usd)}${estTag(c.today)} · ${tok(c.today.total)} токенов`, sub: COST_WHAT + ". " + tokLine(c.today) + (c.today.pending ? ` · ${c.today.pending} отв. ждут счёта OpenRouter` : c.today.unknown ? " · часть ответов — модели без цены" : "") },
    ...(own ? [{ info: true, icon: "pause", label: `Лимит на чат: ${lim.session ? "$" + lim.session : "выключен"}`, sub: "превысила — пауза и вопрос вам в боте и здесь" },
               { info: true, icon: "wait", label: `Лимит на день: ${lim.day ? "$" + lim.day : "выключен"}`, sub: "по вашей учётке за сегодня (местное время сервера)" },
               { label: "Изменить лимиты", icon: "edit", run: limitsForm }] : []),
    { info: true, icon: "help", label: "Как считаем", sub: `По журналам Claude Code. Модели Claude — по прайсу API Anthropic (сверено ${c.prices_checked}); с подпиской Pro/Max это оценка, а не счёт. OpenRouter — по его счёту за каждый ответ (приходит через несколько секунд). GLM (Z.ai) и DeepSeek — оценка: токены × цены поставщика${c.provider_prices_checked ? " (сверено " + c.provider_prices_checked + ")" : ""}. Цену, которую показывает сам Claude Code для чужих моделей, не берём — он считает их по тарифам Anthropic. Шлюзы GigaChat и YandexGPT — только токены. ${own ? "Сессии участников на их собственных учётках сюда не входят." : "Здесь — только ваша учётка Claude."}` },
  ]);
}

function capsSheet() {                                // «Возможности панели»: тумблеры по-человечески и смена роли
  if (!UI) return;
  if (UI.preview) return sSheet(hv("settings.caps"), T("caps.title"), `<p>Это временный просмотр — возможности меняются в «Моём пространстве».</p>
    <div class="scn-opts">${sChip(true, 'data-mine="1"', "Вернуться в моё пространство", ic("back"))}</div>`, () => location.reload());
  const ceil = new Set(UI.ceiling), mine = UI.own_space, rows = UI.catalog.caps.map((c, i, all) => {
    const on = UI.caps.includes(c.id), fixed = (UI.fixed || []).includes(c.id), locked = !ceil.has(c.id) || fixed, soon = !c.ready;
    const note = fixed ? "в вашем пространстве всегда" : locked ? T("caps.locked") : soon ? T("caps.soon") : "";
    const head = c.dev && !all[i - 1]?.dev ? `<p class="s-lbl">${esc(T("caps.dev"))}</p>` : "";
    return `${head}<div class="scn-opts">${sChip(on, `data-cap="${esc(c.id)}"${locked || soon ? " disabled" : on ? "" : ' aria-pressed="false"'}`, c.title, on ? ic("check") : "")}${note ? `<span class="note">${esc(note)}</span>` : ""}</div>`;
  }).join("");
  const html = `<p class="note">${esc(T("caps.sub"))}</p>${rows}
    <p class="s-lbl">${esc(T("caps.role", { role: personaTitle(UI.persona) }))}</p>
    <div class="scn-opts">${sChip(false, 'data-role="1"', mine ? "Посмотреть как другая роль" : T("caps.change"), ic("refresh"))}</div><p class="note">${esc(mine ? "Временно, только в этой вкладке: ваши настройки не меняются, перезагрузка вернёт в ваше пространство." : T("caps.change.sub"))}</p>`;
  sSheet(hv("settings.caps"), T("caps.title"), html, async (b, bg) => {
    if (b.dataset.role) { bg.remove(); return showPersona(true); }
    if (!b.dataset.cap) return;
    const was = UI.simple, on = !UI.caps.includes(b.dataset.cap);
    try { UI = await api("/api/persona", { add: { [b.dataset.cap]: on } }); haptic("selectionChanged"); }
    catch (e) { return toast(e.message, 4000); }
    if (UI.simple !== was) return DEMO ? location.replace(demoUrl()) : location.reload();   // сменился экран целиком
    applyCaps(); bg.remove(); capsSheet();
  });
}

// «Новая папка» — своё поле ввода (prompt() в Telegram на iPhone ненадёжен); имя — как у 📁 в боте.
function newFolder(profile) {
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.new-folder");
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>Новая папка</h3>
    <div class="field" style="margin:4px 16px 0"><input id="nfName" maxlength="41" autocapitalize="off" spellcheck="false" autocomplete="off" placeholder="например, shop-bot"></div>
    <p class="note" id="nfErr" style="margin:6px 16px 0">Латиница в нижнем регистре, цифры, дефис. Папка — в первом корне проектов, сразу с git.</p>
    <button class="btn" id="nfOpen" hidden style="margin:8px 16px 0"></button>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="nfOk">Создать и открыть</button></div></div>`;
  document.body.append(bg);
  const inp = $("nfName"); inp.focus();
  const bad = (t) => { $("nfErr").textContent = t; $("nfErr").style.color = "var(--status-danger)"; $("nfOpen").hidden = true; };
  const taken = (name, i, wid) => {                 // имя занято — не ошибка: открыть существующую папку
    bad(`Папка «${name}» уже есть — откройте её или введите другое имя.`); const b = $("nfOpen");
    b.hidden = false; b.innerHTML = ic("folder") + `Открыть «${esc(name)}»`; b.onclick = () => { bg.remove(); openFolder(i < 0 ? null : i, wid, b); };
  };
  const go = async (pid) => {
    toast("Создаю папку и запускаю Claude…", 3000);
    try {
      const d = await api("/api/folder", { name: inp.value.trim().toLowerCase(), profile: pid });
      if (d.exists) return taken(d.folder, d.i, d.open);
      bg.remove(); haptic("notificationOccurred", "success"); await refresh(); openSession(d.id); toast("Папка " + d.folder + " создана"); focusAfterNew(d.id);
    } catch (e) { bad(e.message); }
  };
  const save = () => {
    const name = inp.value.trim().toLowerCase();
    if (!/^[a-z0-9][a-z0-9-]{1,40}$/.test(name)) return bad("Имя: латиница в нижнем регистре, цифры, дефис (2–41 знак)");
    if (meta.projects.includes(name)) return taken(name, meta.projects.indexOf(name), sessions.find((x) => x.path?.split("/").pop() === name && x.status !== "stopped")?.id);
    profile ? go(profile) : pickProfile(go);
  };
  $("nfOk").onclick = save;
  inp.onkeydown = (e) => { if (e.key === "Enter") save(); if (e.key === "Escape") bg.remove(); };
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) bg.remove(); });
}

// «OpenAI (Codex)» (владелец 30.11): Codex — участник работы пульта по подписке ChatGPT владельца. Вход — только
// строкой «по подписке» (ключи не показываем); модели — «Убрать» и «Вернуть» флагом; данные Google — нет.
async function codexCard() {
  const box = $("codexCard"); if (!box) return;
  let d; try { d = await api("/api/codex"); } catch (e) { box.innerHTML = ""; return; }
  if (!d.installed) { box.innerHTML = ""; return; }
  const on = d.models.filter((m) => !m.hidden), off = d.models.filter((m) => m.hidden);
  const row = (m) => `<div class="chk"><span>${esc(m.id)}</span><button class="btn ghost sm" style="width:auto;margin-left:auto" data-cx="${esc(m.id)}" data-off="${m.hidden ? 0 : 1}">${m.hidden ? "Вернуть" : "Убрать"}</button></div>`;
  box.innerHTML = `<div class="card stcard"><div class="row">${mono("OpenAI (Codex)", "openai")}<div class="ctext"><div class="name">OpenAI (Codex)</div>
      <div class="meta">${d.login ? "Вход: по подписке ChatGPT — активен" : "Вход не выполнен — войдите в один шаг без терминала"}</div></div></div>
    ${d.login ? "" : `<p><button class="btn sm" type="button" id="cxLoginBtn" style="width:auto">${ic("key")}Войти в Codex</button></p><div id="cxLoginOut"></div>`}
    <p class="note">Новый чат → агент «Codex». Только у вас: людям по ссылкам Codex не показывается — подписка личная.</p>
    <p class="note">Данные Google: нет — OpenAI не в списке разрешённых для данных Google, окна Codex без Google Диска. Ваш Telegram — только по вашему разрешению.</p>
    ${on.map(row).join("")}${off.length ? `<div class="section">Убранные — вернуть можно</div>${off.map(row).join("")}` : ""}</div>`;
  box.onclick = async (e) => {
    if (e.target.closest("#cxLoginBtn")) {
      const btn = e.target.closest("#cxLoginBtn"), out = $("cxLoginOut");
      return busy(btn, "Готовлю вход Codex…", async () => {
        try {
          const r = await api("/api/codex/login", {});
          if (out) out.innerHTML = (r.url ? alr(r.url) : "") + (r.code ? `<p class="note">Код подтверждения: <b>${esc(r.code)}</b></p>` : "") + (!r.url ? `<p class="note">${esc(r.note || "Не удалось получить ссылку входа")}</p>` : "");
        } catch (er) { if (out) out.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(er.message)}</span></div>`; }
      });
    }
    const b = e.target.closest("[data-cx]"); if (!b) return;
    try { await api("/api/codex/model", { id: b.dataset.cx, hidden: b.dataset.off === "1" }); toast(b.dataset.off === "1" ? "Модель убрана — вернуть можно ниже" : "Модель возвращена"); codexCard(); }
    catch (er) { toast(er.message, 4500); }
  };
}

function renderFallback() {
  const opt = Object.fromEntries(fb.options.map((o) => [o.id, o])), title = (id) => opt[id]?.title || id;
  const rest = fb.options.filter((o) => !fb.chain.includes(o.id) && !(o.denied ?? /стран|регион/.test(o.why)));
  const voice = (k) => fb.voice[k].map(esc).join(" → ");
  $("fbBox").innerHTML = `<div class="section">Запасные</div>
    <p class="note">Поставщик не ответил (ключ, лимит, сбой, нет связи) — сессия сама продолжит разговор у первого подходящего по списку, и вы получите одну строку в Telegram.${fb.countries?.length ? ` Страны проверки — ${esc(fb.countries.join(", "))} (ваша и сервера): поставщики не для этих стран не выбираются.` : fb.region ? ` Страна сервера — ${esc(fb.region)}: поставщики не для этой страны не выбираются.` : ""}</p>
    ${fb.subs?.length && fb.chain.length ? `<p class="note">В ваших чатах сначала — подписки: ${esc(fb.subs.join(", "))}. Список ниже — после них.</p>` : ""}
    <div class="panel">
      ${fb.chain.length ? fb.chain.map((id, i) => `<div class="fb-row"><span class="fb-n">${i + 1}</span>
        <div class="ctext"><div class="name">${esc(title(id))}</div>${opt[id]?.why ? `<div class="meta fb-why">${esc(opt[id].why)} — пропускается</div>` : ""}</div>
        <button class="icon" data-fb-up="${i}" aria-label="Выше" ${i ? "" : "disabled"}>${ic("up")}</button>
        <button class="icon" data-fb-down="${i}" aria-label="Ниже" ${i < fb.chain.length - 1 ? "" : "disabled"}>${ic("down")}</button>
        <button class="icon" data-fb-rm="${i}" aria-label="Убрать">${ic("x")}</button></div>`).join("")
        : '<p class="note" style="margin:0">Список пуст — пульт не переключает сессии сам.</p>'}
      ${rest.length ? `<div class="fb-add"><select id="fbAdd" aria-label="Добавить запасного">${rest.map((o) => `<option value="${esc(o.id)}">${esc(o.title)}${o.why ? " · " + esc(o.why) : ""}</option>`).join("")}</select>
        <button class="btn ghost sm" id="fbAddBtn">${ic("plus")}Добавить</button></div>` : ""}
      ${fb.log.length ? `<div class="section" style="margin:16px 0 4px">Последние переключения</div>
        <ul class="fb-log">${fb.log.slice(-3).reverse().map((x) => `<li><time>${esc(x.t || "")}</time>${esc(x.text || "")}</li>`).join("")}</ul>` : ""}
    </div>
    <div class="panel" style="margin-top:8px">
      <div class="name">Голос — переключается сам</div>
      <div class="hint">Озвучка: ${voice("tts")}<br>Распознавание: ${voice("stt")}</div>
      ${fb.voice_note ? `<div class="result wait">${ic("warn")}<span>${esc(fb.voice_note)}</span></div>` : ""}
    </div>`;
}

async function sNewAgent() {                          // отрасль → агент → «Подключить»: пространство из модуля, язык ответов — наш
  if (!canNew()) return;
  if (meta?.space) {                                 // тестировщик демо-пространства: новая сессия — только в нём
    return ssNew(async (id) => { await sLoad(); sPick(id); });
  }
  if (LANG !== "ru") {                               // каталог модулей пока только на русском
    return sSheet(hv("simple.new-agent"), T("s.new"), `<p>${esc(T("s.new.ru_only"))}</p><div class="scn-opts">${sChip(false, 'data-lang="ru"', T("set.lang.ru"))}</div>`,
      (b, bg) => { if (b.dataset.lang) { bg.remove(); setLang("ru").then(sNewAgent); } });
  }
  let d; try { d = await api("/api/modules"); } catch (e) { return toast(T("s.fail"), 3500); }
  const mods = d.modules || [], inds = [...new Set(mods.map((m) => m.industry || ""))];
  let ind = inds.length === 1 ? inds[0] : null, pick = null, sure = false;   // sure — «Точно создать ещё одного?»
  const bg = sSheet(hv("simple.new-agent"), T("s.new"), "", (b) => {
    if (b.dataset.ind !== undefined) { ind = b.dataset.ind; pick = null; haptic("selectionChanged"); return paint(); }
    if (b.dataset.mod) { pick = b.dataset.mod; sure = false; haptic("selectionChanged"); return paint(); }
    if (b.dataset.sopen) return openOld(b);
    if (b.dataset.go) { const m = mods.find((x) => x.id === pick); if (m?.existing?.length && !sure) { sure = true; return paint(); } return create(b); }
  });
  const body = bg.querySelector(".s-body");
  function paint() {
    if (!mods.length) { body.innerHTML = `<p>${esc(T("s.new.empty"))}</p>`; return; }
    const m = mods.find((x) => x.id === pick);
    body.innerHTML = `<p class="s-lbl">${esc(T("s.new.industry"))}</p><div class="scn-opts">${inds.map((x) => sChip(ind === x, `data-ind="${esc(x)}"`, x || T("s.new.common"))).join("")}</div>`
      + (ind !== null ? `<p class="s-lbl">${esc(T("s.new.module"))}</p><div class="scn-opts">${mods.filter((x) => (x.industry || "") === ind).map((x) => sChip(pick === x.id, `data-mod="${esc(x.id)}"`, x.title)).join("")}</div>` : "")
      + (m ? `<p class="note">${esc(m.about || "")}</p>` + (m.existing?.length
        ? `<p class="note">${esc(T("s.new.exists", { f: m.existing[0].folder, t: agoText(m.existing[0].changed, nowSec(), true) }))}</p><div class="scn-opts">${sChip(true, 'data-sopen="1"', T("s.new.open"), ic("folder"))}${sChip(false, 'data-go="1"', T(sure ? "s.new.again.sure" : "s.new.again"), ic("plus"))}</div>`
        : `<div class="scn-opts">${sChip(true, 'data-go="1"', T("s.new.go"), ic("plus"))}</div>`) : "");
  }
  async function openOld(b) {                       // уже есть — открыть его, а не плодить папки
    const x = mods.find((m) => m.id === pick).existing[0];
    await busy(b, T("s.new.wait"), async () => {
      try {
        const r = x.open ? { id: x.open } : await api("/api/new", { i: x.i, profile: "" });
        bg.remove(); await sLoad(); if (r.id) sPick(r.id);
      } catch (e) { toast(failText(e, T("s.fail")), 5000); }
    });
  }
  async function create(b) {
    await busy(b, T("s.new.wait"), async () => {
      try {
        const r = await api("/api/modules/create", { id: pick, name: "", lang: LANG, again: sure });
        bg.remove(); toast(T("s.new.done"), 3500);
        await sLoad(); if (r.id) sPick(r.id);
      } catch (e) { toast(failText(e, T("s.fail")), 5000); }
    });
  }
  paint();
}

function sSettings() {
  const mode = params.get("theme") || store("theme") || "auto";
  const curS = SIM.list.find((x) => x.id === SIM.w), curEff = curS?.effort || "auto";
  const html = `<p class="s-lbl">${esc(T("set.lang"))}</p><div class="scn-opts">${LANGS.map((l) => sChip(l === LANG, `data-lang="${l}"`, T("set.lang." + l))).join("")}</div>
    ${SIM.w && meta?.role !== "viewer" && !meta?.space && (curS?.harness || "claude") === "claude" && (curS?.profile || "claude") === "claude"
      ? `<p class="s-lbl">${esc(T("set.mode"))}</p><div class="scn-opts">${["auto", "low", "medium", "high"].map((v) => sChip(curEff === v, `data-seff="${v}"`, T("set.mode." + v))).join("")}</div>` : ""}
    ${SIM.w && canNew() ? `<div class="scn-opts">${sChip(false, 'data-reply="1"', T("set.answers"), ic("chat"))}</div><p class="note">${esc(T("set.answers.sub"))}</p>` : ""}
    ${meta?.role !== "viewer" ? `<div class="scn-opts">${sChip(false, 'data-conn="1"', T("s.conn"), ic("mail"))}</div>` : ""}
    ${SLINK ? `<div class="scn-opts">${sChip(false, 'data-fsave="1"', "Сохранить вход", ic("lock"))}</div><p class="note">Почта, Telegram или Face ID — и эта панель откроется на новом устройстве без ссылки.</p>` : ""}
    ${meta?.lgd?.label ? `<div class="scn-opts">${sChip(false, 'data-ver="1"', meta.lgd.label + " · " + T("set.ver"), ic("spark"))}</div>` : ""}
    ${meta?.role !== "viewer" && !FOCUS ? `<div class="scn-opts">${sChip(false, 'data-stt="1"', T("set.stt"), ic("mic"))}</div><p class="note">${esc(T("set.stt.sub"))}</p>` : ""}
    <p class="s-lbl">${esc(T("set.theme"))}</p><div class="scn-opts">${["auto", "light", "dark"].map((m) => sChip(m === mode, `data-theme="${m}"`, T("set.theme." + m))).join("")}</div>
    <div class="scn-opts">${sChip(false, 'data-font="1"', T("set.font"), ic("edit"))}</div>
    ${UI ? `<p class="s-lbl">${esc(T("caps.title"))}</p><p class="note">${esc(T("caps.entry.sub", { role: personaTitle(UI.persona) }))}</p>
    <div class="scn-opts">${sChip(false, 'data-caps="1"', T("caps.open"), ic("settings"))}</div>` : `<p class="s-lbl">${esc(T("set.simple"))}</p><p class="note">${esc(T("set.simple.sub"))}</p>
    <div class="scn-opts">${sChip(false, 'data-full="1"', T("set.simple.off"))}</div><p class="note">${esc(T("set.simple.off.sub"))}</p>`}
    ${meta?.space && meta?.role !== "owner" ? `<p class="s-lbl">${esc(T("dev.title"))}</p><p class="note">${esc(T("dev.sub"))}</p><div class="scn-opts">${sChip(false, 'data-device="1"', T("dev.open"), ic("phone"))}</div>` : ""}
    ${[["inboxBtnS", "set.inbox", "bell"], ["hubBtnS", "set.hub", "chat"]].filter(([id]) => document.getElementById(id)).length ? `<div class="scn-opts">${[["inboxBtnS", "set.inbox", "bell"], ["hubBtnS", "set.hub", "chat"]].filter(([id]) => document.getElementById(id)).map(([id, k, i]) => sChip(false, `data-via="${id}"`, T(k) + (document.getElementById(id).querySelector(".bdg:not([hidden])")?.textContent ? " · " + document.getElementById(id).querySelector(".bdg").textContent : ""), ic(i))).join("")}</div>` : ""}
    ${SIM.w ? `<div class="scn-opts">${sChip(false, 'data-bug="1"', T("set.bug"), ic("bug"))}</div>` : ""}
    <div class="scn-opts">${sChip(false, 'data-reload="1"', T("set.reload"), ic("refresh"))}${meta?.via === "browser" ? sChip(false, 'data-logout="1"', T("set.logout"), ic("power")) : ""}</div>`;
  sSheet(hv("simple.settings"), T("set.title"), html, async (b, bg) => {
    if (b.dataset.lang) { haptic("selectionChanged"); await setLang(b.dataset.lang); bg.remove(); return sSettings(); }
    if (b.dataset.seff && SIM.w) { haptic("selectionChanged"); try { await api("/api/effort", { w: SIM.w, level: b.dataset.seff }); if (curS) curS.effort = b.dataset.seff; toast(T("set.mode.ok")); bg.remove(); return sSettings(); } catch (e) { return toast(e.message, 4000); } }
    if (b.dataset.theme) { store("theme", b.dataset.theme); applyTheme(); bg.remove(); return sSettings(); }
    if (b.dataset.font) { bg.remove(); return part("zoom").then(() => fontSheet()); }   // «Размер текста» A− / A+ и в простом режиме (T471)
    if (b.dataset.via) { bg.remove(); return document.getElementById(b.dataset.via)?.click(); }   // «Мессенджер» и «Входящие» — из шапки на телефоне сюда (T636)
    if (b.dataset.reply) { bg.remove(); return sReply(); }
    if (b.dataset.full) { bg.remove(); return switchMode(false); }
    if (b.dataset.conn) { bg.remove(); return part("sconnect").then((m) => m.open()); }
    if (b.dataset.fsave) { bg.remove(); return part("focusauth").then((m) => m.save()); }
    if (b.dataset.ver) { bg.remove(); return part("whatsnew").then((m) => m.open()); }
    if (b.dataset.stt) { bg.remove(); return part("settings").then((m) => m.sttSheet()); }
    if (b.dataset.caps) { bg.remove(); return capsSheet(); }
    if (b.dataset.device) { bg.remove(); return deviceSheet(); }
    if (b.dataset.bug) { bg.remove(); return part("bugreport").then((m) => m.open(SIM.w)); }
    if (b.dataset.reload) return reloadPanel();
    if (b.dataset.logout) { try { await api("/api/logout", {}); } catch (e) {} location.reload(); }
  });
}

// Проекты и чаты (задача 49): проект → открытые чаты, «Новый чат», «Прошлые чаты» (перечитать и продолжить).
function sProjects(pid) {
  const cur = SIM.list.find((x) => x.id === SIM.w);
  let pick = pid || cur?.project || SIM.projects[0]?.id, past = null;
  const bg = sSheet(hv("simple.agents"), T("pj.sheet"), "", async (b) => {
    if (b.dataset.pj) { pick = b.dataset.pj; past = null; haptic("selectionChanged"); return paint(); }
    if (b.dataset.w) { bg.remove(); return sPick(b.dataset.w); }
    if (b.dataset.ssclosed) { bg.remove(); return ssClosed(); }
    if (b.dataset.pjnew) return busy(b, T("pj.new.wait"), async () => {
      try { const r = await api("/api/project/session", { id: pick }); bg.remove(); toast(T("pj.new.done"), 3000); await sLoad(); sPick(r.id); }
      catch (e) { toast(failText(e, T("s.fail")), 5000); }
    });
    if (b.dataset.pjpast) return busy(b, T("s.loading"), async () => {
      try { past = await api("/api/project/sessions?id=" + encodeURIComponent(pick)); paint(); } catch (e) { toast(T("s.fail"), 3500); }
    });
    if (b.dataset.past) { const c = past?.chats.find((x) => x.sid === b.dataset.past); if (c) sPast(pick, c, bg); return; }
    if (b.dataset.snew) { bg.remove(); return sNewAgent(); }
  });
  const body = bg.querySelector(".s-body");
  function paint() {
    const p = SIM.projects.find((x) => x.id === pick), chats = SIM.list.filter((x) => x.project === pick);
    body.innerHTML = `<p class="note">${esc(T("pj.hint"))}</p><p class="s-lbl">${esc(T("pj.projects"))}</p>
      <div class="scn-opts">${SIM.projects.map((x) => sChip(x.id === pick, `data-pj="${esc(x.id)}"`, x.name, x.waiting ? '<i class="sdot s-approval"></i>' : "")).join("")}</div>`
      + (p ? `<p class="s-lbl">${esc(T("pj.chats", { p: p.name }))}</p>`
        + (chats.length ? `<div class="scn-opts">${chats.map((x) => sChip(x.id === SIM.w, `data-w="${esc(x.id)}"`, sName(x), sDot(x))).join("")}</div>` : `<p class="note">${esc(T("pj.none"))}</p>`)
        + `<div class="scn-opts">${canNew() ? sChip(true, 'data-pjnew="1"', T("pj.new"), ic("plus")) : ""}${sChip(false, 'data-pjpast="1"', T("pj.past"), ic("folder"))}</div>`
        + (past ? (past.chats.length ? `<div class="scn-opts">${past.chats.map((c) => sChip(false, `data-past="${esc(c.sid)}"`, c.title)).join("")}</div>` : `<p class="note">${esc(T("pj.past.none"))}</p>`)
          + (past.keep_days < 366 ? `<p class="note">${esc(T("pj.past.keep", { n: past.keep_days }))}</p>` : "") : "") : "")
      + (canNew() || meta?.space ? `<div class="scn-opts">${canNew() ? sChip(false, 'data-snew="1"', T("s.new"), ic("plus")) : ""}${meta?.space ? sChip(false, 'data-ssclosed="1"', T("ss.trash"), ic("trash")) : ""}</div>` : "");
  }
  paint();
}
async function sPast(pid, c, parent) {                // прошлый чат — только чтение; «Продолжить» откроет его снова
  const bg = sSheet(hv("simple.past"), c.title || T("pj.past.title"), `<div class="chat s-past"><p class="note">${esc(T("s.loading"))}</p></div>`
    + (canNew() && c.mine ? `<div class="scn-opts">${sChip(true, 'data-resume="1"', T("pj.resume"), ic("play"))}</div>` : ""), (b) => {
    if (b.dataset.resume) return busy(b, T("pj.resume.wait"), async () => {
      try { const r = await api("/api/project/resume", { id: pid, sid: c.sid }); bg.remove(); parent?.remove(); await sLoad(); sPick(r.id); }
      catch (e) { toast(T("s.fail"), 3500); }
    });
  });
  try {
    const d = await api(`/api/project/history?id=${encodeURIComponent(pid)}&sid=${encodeURIComponent(c.sid)}`);
    const box = bg.querySelector(".s-past");
    box.innerHTML = d.items.map(sMsg).join("") || `<p class="note">${esc(T("pj.past.none"))}</p>`;
    box.querySelectorAll(".bubble").forEach(linkify);    // ссылки — и в завершённом чате простого режима
    box.querySelectorAll("table").forEach((t) => { const w = document.createElement("div"); w.className = "tbl"; t.replaceWith(w); w.append(t); });
    codeCopy(box);
  } catch (e) { bg.querySelector(".s-past").innerHTML = `<p class="note">${esc(T("s.fail"))}</p>`; }
}

Object.assign(window, { sessionSheet, loginSheet, openHelp, moduleView, keysSheet, costSheet, capsSheet, newFolder, codexCard, renderFallback, sNewAgent, sSettings, sProjects });
