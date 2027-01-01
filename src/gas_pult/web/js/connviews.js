// Экраны «Подключения»: карточка сервиса, «Ещё», форма MCP, модули. Вынесено из index.html (потолок размера ядра; образец —
// sheets.js): грузится при первом открытии, в ядре — заглушки с теми же именами.
function connectorView(c) {
  show("mcpForm"); formHelp = hv("form.connector"); $("title").textContent = c.title; setSub("<span>подключение сервиса</span>");
  const on = isOn(c);
  $("mcpForm").innerHTML = `<div class="panel">
    <div class="hero">${mono(c.title, c.id)}<h2 class="serif">${esc(c.title)}</h2><p>${esc(c.about)}</p></div>
    ${on ? "" : `<ol class="steps">
      <li>${alr(mcpData.connectors_url, 'id="openClaude"')}
        <div class="hint">Откройте «Коннекторы» claude.ai (удобнее сразу в браузере пульта). Если попросит войти — тем же аккаунтом Claude, ${mcpData.personal ? "которым вы вошли в своей сессии пульта" : "что и на сервере"}.</div></li>
      <li>Нажмите <b>«Подключить»</b> у <b>${esc(c.title)}</b> и вернитесь сюда — отметка появится сама.</li></ol>`}
    ${connAlt(c)}
    <div id="connStatus" class="result ${on ? "ok" : "wait"}">${on ? `${ic("check")}<span>${esc(c.title)} подключён</span>` : `${ic("wait")}<span>Жду подключения — проверяю каждые 10 секунд…</span>`}</div>
    <div id="connNext">${on ? tryButton(c) : '<button class="btn ghost" id="connCheck">Проверить сейчас</button>'}</div>
    <details style="margin-top:10px"><summary class="note" style="display:inline">Не получается?</summary>
      <p class="note">Отметка не появляется 2–3 минуты — нажмите «Проверить сейчас». В claude.ai нет ${esc(c.title)} — «Другой сервис» → «Для продвинутых». Открытые сессии увидят сервис после перезапуска, новые — сразу.</p></details></div>`;
  $("openClaude")?.addEventListener("click", async () => {   // согласие — до перехода в claude.ai (consents.py)
    if (await consentOk({ what: "connector:" + c.id, id: c.id, title: c.title, about: c.about, kind: "коннектор claude.ai вашего аккаунта Claude" })) openUrl(mcpData.connectors_url);
  });
  $("connCheck")?.addEventListener("click", (e) => busy(e.target, "Проверяю…", () => checkConn(c)));
  clearInterval(connTimer);
  if (!on) connTimer = setInterval(() => { if (view !== "mcpForm") return clearInterval(connTimer); checkConn(c); }, 10000);
}

function moreView() {
  show("mcpForm"); formHelp = hv("form.more"); $("title").textContent = "Другой сервис"; setSub("<span>каталог и ручное подключение</span>");
  $("mcpForm").innerHTML = `<div class="panel">
    ${mcpData.connectors_url ? `<p style="margin-top:0">Сотни сервисов подключаются так же — через каталог claude.ai: найдите свой и нажмите «Подключить».</p>
    <button class="btn" id="openCatalog">${ic("ext")}Открыть каталог claude.ai</button>
    <p class="note">После подключения сервис появится в «Подключено» («Обновить список»).</p>` : ""}
    ${mcpData.presets.length ? '<div class="section">Для продвинутых</div>' : ""}
    ${mcpData.presets.map((p, i) => `<button class="card" data-p2="${i}"><div class="row">${mono(p.title, p.id)}<div class="ctext"><div class="name">${esc(p.title)}</div><div class="meta" style="white-space:normal">${esc(p.about)}</div></div></div></button>`).join("")}
    ${(mcpData.servers || []).filter((s) => !s.ok && /auth/i.test(s.state) && s.removable).map((s) => `<button class="btn ghost" data-login="${esc(s.name)}">${ic("key")}Войти в ${esc(s.name)} через сервер</button>`).join("")}</div>`;
  if ($("openCatalog")) $("openCatalog").onclick = () => { openUrl(mcpData.connectors_url); };
}

function mcpForm(p) {
  show("mcpForm"); formHelp = hv("form.preset"); $("title").textContent = p.title; setSub("<span>подключение</span>");
  const fields = p.fields.map((f) => `<div class="field"><label for="f_${f.key}">${esc(f.label)}${f.optional ? ' <span class="opt">— необязательно</span>' : ""}</label>
      <div class="inp">${f.options ? `<select id="f_${f.key}">${f.options.map((o) => `<option value="${esc(o.v)}">${esc(o.t)}</option>`).join("")}</select>` : f.multiline ? `<textarea id="f_${f.key}" rows="3" placeholder="${esc(f.placeholder || "")}"></textarea>`
        : `<input id="f_${f.key}" type="${f.secret ? "password" : "text"}" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${esc(f.placeholder || "")}">`}
      ${f.secret && !f.multiline ? `<button class="icon" type="button" data-eye="f_${f.key}" aria-label="Показать">${ic("eye")}</button>` : ""}</div>
      ${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ""}</div>`).join("");
  // Уже есть, может быть под другим именем (names, mcp.py): сначала состояние и одно нужное действие, форма — свёрнута
  const have = ["http", "stdio"].includes(p.id) ? null : CONN?.serverOf?.(p, mcpData?.servers), login = have && !have.ok && /auth/i.test(have.state);
  if (have) part("connectcard").catch(() => {});         // вид .cc-adv
  const form = `${p.id === "http" || p.id === "stdio" ? `<div class="field"><label for="f__name">Короткое название (латиницей)</label><input id="f__name" placeholder="например: crm" autocapitalize="off" spellcheck="false">
        <div class="hint">Как инструмент будет называться у Claude. Это не логин — логин и пароль здесь не нужны.</div></div>` : `<input id="f__name" type="hidden" value="${esc(p.id)}">`}
      ${!p.fields.length ? `<div class="result ok">${ic("check")}<span>Ключ не нужен. Нажмите «Подключить и войти» — вход откроется сразу.</span></div>` : ""}
      ${p.key_url || p.fields.some((f) => f.options?.some((o) => o.key_url)) ? `<button class="btn ghost" id="keyPage" type="button">${ic("ext")}Открыть страницу, где взять ключ</button>` : ""}
      ${fields}
      ${p.after ? `<div class="result wait"><span>После подключения: ${esc(clean(p.after))}</span></div>` : ""}
      <button class="btn" id="mcpAdd">${!p.fields.length ? ic("key") + "Подключить и войти" : "Подключить"}</button>`;
  $("mcpForm").innerHTML = `<div class="panel">
      <div class="hero">${mono(p.title, p.id)}<h2 class="serif">${esc(p.title)}</h2><p>${esc(p.about)}</p></div>
      ${!have ? form : `<div class="result ${have.ok ? "ok" : "bad"}" id="mcpHave">${ic(have.ok ? "check" : "warn")}<span>${have.ok
        ? `Уже подключено и работает: «${esc(have.name)}». Второй раз подключать не нужно.` : `Уже добавлено: «${esc(have.name)}», но ${login ? "нужен вход" : "сейчас не отвечает"}.`}</span></div>
      ${login ? `<button class="btn" type="button" data-login="${esc(have.name)}">${ic("key")}Войти в ${esc(p.title)}</button>` : have.ok ? "" : '<button class="btn" type="button" id="mcpRecheck">Проверить ещё раз</button>'}
      <details class="cc-adv"><summary>Другой ключ или аккаунт</summary>${form}</details>`}
      <div id="mcpResult"></div>
      <p class="note">Ключи сохраняются только на вашем сервере и в панели больше не показываются.</p></div>`;
  $("mcpRecheck")?.addEventListener("click", (e) => busy(e.currentTarget, "Проверяю…", async () => {
    try { mcpData = await api("/api/mcp?fresh=1"); } catch (err) { return toast(errText(err, "Не получилось проверить"), 5000); }
    if (view === "mcpForm" && $("mcpRecheck")) mcpForm(mcpData.presets.find((x) => x.id === p.id) || p);   // ушёл с экрана — не возвращаем
  }));
  $("mcpForm").querySelectorAll("[data-eye]").forEach((b) => b.onclick = () => { const i = $(b.dataset.eye); i.type = i.type === "password" ? "text" : "password"; });
  $("keyPage")?.addEventListener("click", () => {
    const opt = p.fields.filter((f) => f.options).map((f) => f.options.find((o) => o.v === $("f_" + f.key).value)).find((o) => o?.key_url);
    if (opt) return openUrl(opt.key_url);                // ключ выбранного сервиса (веб-поиск: Яндекс, Brave…)
    const base = ($("f_base")?.value || "").trim().replace(/\/$/, "");
    if (p.key_url.includes("{base}") && !base) return toast("Сначала впишите адрес " + p.title + " — поле ниже", 4000);
    const url = p.key_url.replace("{base}", base);
    openUrl(url);
  });
  $("mcpAdd").onclick = async (e) => { const btn = e.currentTarget;   // согласие — перед каждым подключением
    if (!(await consentOk({ what: "mcp:" + p.id, id: p.id, title: p.title, about: p.about, kind: "сервер MCP в вашей папке Claude Code" }))) return;
    busy(btn, "Подключаю и проверяю…", async () => {
    const values = Object.fromEntries(p.fields.map((f) => [f.key, $("f_" + f.key).value]));
    try {
      const name = $("f__name").value.trim();
      const d = await api("/api/mcp/add", { preset: p.id, name, values });
      const needLogin = /не отвечает|вход/i.test(d.result) || !p.fields.length;
      $("mcpResult").innerHTML = `<div class="result ok">${ic("check")}<span>${esc(clean(d.result.split(". Если")[0].split(". Вход")[0]))}</span></div>` +
        (needLogin ? `<button class="btn" id="mcpAutoLogin" data-login="${esc(name)}">${ic("key")}Войти в ${esc(p.title)}</button>` : "") +
        `<button class="btn ghost" id="mcpDone">Готово — к списку</button>`;
      if (formBack?.fam) formBack = null;              // подключено: «‹ Назад» — в список, в листе способов осталось бы старое состояние
      $("mcpDone").onclick = back; haptic("notificationOccurred", "success");
      if (needLogin && $("mcpAutoLogin")) startLogin(name, $("mcpAutoLogin"));   // 1–2 шага: сразу выдаём ссылку входа
    } catch (err) { if (err.code === "consent") CONN?.reset(); $("mcpResult").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(err.message)}</span></div>`; haptic("notificationOccurred", "error"); }
  }); };
}

async function modulesView() {
  show("mcpForm"); formBack = goSessions; formHelp = hv("modules"); helpModule = ""; $("title").textContent = "Из модуля"; setSub("<span>готовые агенты под задачу</span>");
  $("mcpForm").innerHTML = '<div class="empty">Загружаю модули…</div>';
  await dictReady;                                   // «изменено N назад» — из словаря
  try { modData = await api("/api/modules"); } catch (e) { $("mcpForm").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(e.message)}</span></div>`; return; }
  await scnLoad().catch(() => null);               // сценарии — для «Как это выглядит в работе» у отрасли; нет — без ссылок
  const groups = [...new Set(modData.modules.map((m) => m.industry))];
  const scnLink = (g) => scnData?.scenarios.some((x) => x.industries.includes(g)) ? `<button class="scn-link" data-scn-ind="${esc(g)}">Как это выглядит в работе${ic("chevron")}</button>` : "";
  $("mcpForm").innerHTML = `<div class="mods">
    <p class="note">Модуль — готовое пространство: агент с ролью и правилами, навыки, пример данных, расписание и решения кнопками. Создаётся новой папкой в «${esc(modData.root)}» — ваши папки не трогаются.</p>
    ${scnData ? `<button class="scn-entry" data-scn-entry>${ic("eye")}<span class="ctext"><b>Примерить на себя</b> — день с агентом по ролям: до создания пространства</span>${ic("chevron")}</button>` : ""}
    ${groups.map((g) => `<div class="section">${esc(g)}</div>${scnLink(g)}` + modData.modules.filter((m) => m.industry === g).map((m) =>
      `<button class="card" data-mod="${esc(m.id)}"><div class="row"><span class="mono">${ic("puzzle")}</span><div class="ctext"><div class="name">${esc(m.title)}</div>
        <div class="meta">${esc(m.about)}</div>${m.schedule.length ? `<span class="chip">${ic("wait", "s16")}${esc(m.schedule.map((x) => x.when || x.at).join(", "))}</span>` : ""}</div>${ic("chevron")}</div></button>`).join("")).join("")}
    ${modData.errors?.length && meta?.role === "owner" ? `<div class="result bad">${ic("warn")}<span>Не загружены: ${esc(modData.errors.join("; "))}</span></div>` : ""}</div>`;
}

function moduleCreate(btn) {
  const m = modData.modules.find((x) => x.id === btn.dataset.id), name = $("modName").value.trim().toLowerCase();
  if (!/^[a-z0-9][a-z0-9-]{1,40}$/.test(name)) return toast("Имя папки: латиница в нижнем регистре, цифры, дефис (2–41 знак)", 4500);
  const again = !!m.existing?.length;                  // уже есть — ещё одно только после подтверждения
  if (again && !btn.dataset.sure) return confirmDanger(`Создать ещё одно пространство «${name}»? Этот модуль уже есть в «${m.existing[0].folder}» — его можно просто открыть.`,
    () => { btn.dataset.sure = "1"; moduleCreate(btn); });
  pickProfile((profile) => busy(btn, "Создаю пространство…", async () => {
    try {
      const d = await api("/api/modules/create", { id: m.id, name, profile, again }); haptic("notificationOccurred", "success");
      toast(`Пространство «${d.folder}» создано — агент получит первое задание, когда Claude будет готов`, 4500);
      modData = null; await refresh(); openSession(d.id);
    } catch (err) { toast("Не вышло: " + err.message, 5000); haptic("notificationOccurred", "error"); }
  }));
}

Object.assign(window, { connectorView, moreView, mcpForm, modulesView, moduleCreate });
