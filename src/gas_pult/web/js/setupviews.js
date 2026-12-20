// Экран «Claude не готов» и проверка установки. Вынесено из index.html (потолок размера ядра; образец — sheets.js): в ядре — заглушки.
function renderSetup() {
  const box = $("setupView"), d = setupData;
  box.hidden = !(d && !d.ready && homeView === "sessions");
  if (box.hidden) return;
  const lg = d.login, inst = d.claude?.installed;
  box.innerHTML = `<div class="card setup"><div class="name">Claude не готов</div>
    <div class="meta">${inst ? "Claude Code установлен, но вход не выполнен. Бот и панель работают — войдите, чтобы открывать сессии." : "Claude Code на сервере не установлен. Установите его и нажмите «Проверка»."}</div>
    ${(d.checks || []).map((c) => `<div class="chk ${c.ok ? "" : "bad"}">${ic(c.ok ? "check" : "warn", "s16")}<span>${esc(c.name)}${c.hint ? `<small>${esc(c.hint)}</small>` : ""}</span></div>`).join("")}
    ${lg?.url ? `<div class="section">Вход в Claude</div>
      <p class="note">1. Откройте страницу входа и войдите в аккаунт Claude. 2. Скопируйте код со страницы и вставьте сюда.</p>
      ${alr(lg.url, 'data-su="open"')}
      <div class="field" style="margin-top:10px"><div class="inp"><input id="suCode" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="код со страницы входа">
        <button class="btn sm" style="width:auto" data-su="code">Отправить</button></div></div>` : ""}
    <div id="suResult">${setupMsg}</div>
    <div class="acts">
      ${inst ? `<button class="btn sm" data-su="login">${ic("key", "s16")}${lg?.url ? "Начать заново" : "Войти в Claude"}</button>` : ""}
      <button class="btn quiet sm" data-su="int">${ic("plus", "s16")}Подключения</button>
      <button class="btn quiet sm" data-su="keys">${ic("key", "s16")}Ключ провайдера</button>
      <button class="btn quiet sm" data-su="check">${ic("refresh", "s16")}Проверка</button>
      <button class="btn ghost sm" data-su="doc">${ic("book", "s16")}Инструкция</button></div></div>`;
}

function setupSheet() {
  const d = setupData;
  helpSheet("settings.setup");
  sheet(d?.ready ? "Claude Code готов" : "Claude не готов", [
    ...(d?.checks || []).map((c) => ({ info: true, icon: c.ok ? "check" : "warn", label: c.name, sub: c.hint })),
    ...(d && !d.ready && d.claude?.installed ? [{ label: "Войти в Claude", icon: "key", run: () => { show("home"); setHome("sessions"); setupAct("login"); } }] : []),
    ...(d?.claude?.installed ? [{ label: "Выйти везде и войти заново", icon: "power", sub: "мягко закроет подписочные процессы Claude во всех проектах с бэкапом и сразу откроет новый вход", run: () => confirmDanger("Выйти из аккаунта Claude во всех проектах (окна, история и фокус-ссылки сохранятся, бэкап создастся автоматически) и сразу открыть новый вход?", async () => {
      try {
        const r = await api("/api/setup/logout", {});
        toast(`Выход выполнен (окон: ${r.exited || 0}). Готовлю новый вход…`, 4500);
        await loadSetup(true); show("home"); setHome("sessions"); setupAct("login");
      } catch (e) { toast("Не вышло: " + e.message, 5000); }
    }) }] : []),
    { label: "Проверить ещё раз", icon: "refresh", run: async () => { await loadSetup(true); setupSheet(); } },
    { label: "Инструкция: если вход через пульт невозможен", icon: "book", run: () => openUrl(d?.doc || "https://github.com/gvriil/gas-pult/blob/main/docs/SETUP-CLAUDE.md") },
  ]);
}

async function setupAct(act, btn) {
  const say = (cls, text) => { setupMsg = suNote(cls, text); renderSetup(); };
  if (act === "open") return openUrl(setupData.login.url);
  if (act === "doc") return openUrl(setupData.doc);
  if (act === "int" || act === "keys") { setHome("integrations"); if (act === "keys") setTimeout(() => $("modelsBox")?.scrollIntoView({ behavior: "smooth" }), 300); return; }
  if (act === "check") { setupMsg = ""; return busy(btn, "Проверяю…", () => loadSetup(true)); }
  if (act === "login") {
    say("wait", "Запускаю вход в отдельном окне tmux — до 20 секунд…");
    try {
      const r = await api("/api/setup/login", {});
      setupData = { ...setupData, login: r };
      setupMsg = r.url ? "" : suNote("bad", "Claude Code не показал ссылку входа. " + (r.lines || []).slice(-3).join(" · "));
    } catch (e) { setupMsg = suNote("bad", e.message); }
    return renderSetup();
  }
  if (act === "code") {
    const code = $("suCode").value.trim(); if (!code) return $("suCode").focus();
    return busy(btn, "Проверяю…", async () => {
      try {
        const r = await api("/api/setup/code", { code });
        if (r.ok) { setupMsg = ""; toast("Вход в Claude выполнен"); await loadSetup(true); return; }
        say("bad", "Вход не подтвердился" + (r.error ? ": " + r.error : "") + ". Проверьте код и отправьте ещё раз.");
      } catch (e) { say("bad", e.message); }
    });
  }
}

Object.assign(window, { renderSetup, setupSheet, setupAct });
