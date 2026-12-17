// «Google Antigravity» — часть по требованию (#191): карточка в «Настройки → Поставщики». Antigravity (agy) — исполнитель
// в окне, а не поставщик API. Вход у каждого свой (аккаунт Google); данные — только открытые (PUBLIC): Google читает
// запросы и ответы. Исключение — переключатель владельца «Полный доступ» (решение 08.12): выключен по умолчанию, включается
// после текста подтверждения. Проверка agy идёт в фоне на сервере — карточка читает кэш (GET /api/agy) и перечитывает
// недолго. Сервер: routes/agy.py, agy_journal.py; пути — /api/agy и /api/agy/prefs.

let tries = 0, cleanFailed = false;                          // cleanFailed: флажок снят, а Google из настроек agy убрать не вышло

export async function card(alone) {
  let box = $("agyCard");                                   // карточку кладём в конец списка «Поставщики»
  if (!box) { if (view !== "mcpForm" || !$("mcpForm")) return; box = document.createElement("div"); box.id = "agyCard"; $("mcpForm").append(box); }
  let d; try { d = await api("/api/agy"); } catch (e) { box.innerHTML = alone ? `<div class="result bad">${ic("warn")}<span>${esc(e.message)}</span></div>` : ""; return; }
  if (!d.installed) { box.innerHTML = alone ? `<div class="result bad">${ic("warn")}<span>${esc(d.line)}. ${esc(d.action)}</span></div>` : ""; return; }
  if ((d.checking || d.models_checking || (d.state === "unknown" && !d.checked_at)) && tries++ < 6) setTimeout(() => box.isConnected && card(alone), 3000);
  else if (!d.checking && !d.models_checking) tries = 0;
  const opt = (v, t, cur) => `<option value="${esc(v)}"${v === cur ? " selected" : ""}>${esc(t)}</option>`;
  const bad = ["login", "quota", "region"].includes(d.state);
  const q = d.quota?.summary ? `<div class="meta">${esc(d.quota.summary)}</div>` : "";
  box.innerHTML = `<div class="card stcard"><div class="row">${mono("Google Antigravity", "google")}<div class="ctext"><div class="name">Google Antigravity${d.version ? " " + esc(d.version) : ""}</div>
      <div class="meta">${esc(d.line)}</div>${d.state === "ready" ? "" : q}</div></div>
    ${bad || d.state === "unknown" ? `<div class="result ${bad ? "bad" : ""}">${ic(bad ? "warn" : "wait")}<span>${esc(d.action)}</span></div>` : ""}
    ${(d.warnings || []).map((w) => `<div class="result bad">${ic("warn")}<span>${esc(w)}</span></div>`).join("")}
    <p class="note">Новый чат → агент «Antigravity». Вход у каждого свой — в аккаунте Google; людям по фокус-ссылкам Antigravity не показывается.</p>
    <p class="note">${esc(d.data_note)}</p>
    ${d.state === "ready" || d.state === "quota" ? `<div class="field"><label for="agyModel">Модель для новых чатов</label><select id="agyModel">${opt("", "По умолчанию программы", d.prefs.model)}${(d.models || []).map((m) => opt(m.id, m.title, d.prefs.model)).join("")}</select></div>
    <div class="field"><label for="agyEffort">Усилие (глубина размышления)</label><select id="agyEffort">${opt("", "По умолчанию модели", d.prefs.effort)}${(d.efforts || []).map((e) => opt(e, e, d.prefs.effort)).join("")}</select></div>
    ${d.full ? `<label class="chk" style="display:flex;gap:8px;align-items:center;margin:8px 0"><input type="checkbox" id="agyMcp" checked disabled><span>Передаются все ваши интеграции, включая Google (полный доступ включён). Ключи, пароли и серверы со входом через браузер — никогда</span></label>`
    : `<label class="chk" style="display:flex;gap:8px;align-items:center;margin:8px 0"><input type="checkbox" id="agyMcp"${d.prefs.mcp ? " checked" : ""}><span>Передавать Antigravity проверенные интеграции: ${esc((d.mcp_allowed || []).join(", "))} (Диск, почта и календарь Google — никогда)</span></label>`}` : ""}
    ${d.auto?.on === false ? `<p class="note">Автоподтверждение выключено в настройках сервера: программа спрашивает о каждом действии.</p>`
    : d.auto && !d.auto.ok ? `<div class="result" id="agyAuto">${ic("help")}<span>Безопасные команды пульт разрешает сам. Остальные программа пока спрашивает чаще, чем могла бы: система запрещает ей песочницу. Один раз выполните в терминале сервера: <code class="sel">${esc(d.auto.cmd)}</code></span></div>` : ""}
    ${"members" in d ? `<label class="chk" style="display:flex;gap:8px;align-items:center;margin:8px 0"><input type="checkbox" id="agyMembers"${d.members ? " checked" : ""}><span>Открыть Antigravity участникам (у каждого свой вход Google). Файлы сервера им не изолированы — включайте, когда участникам можно доверять</span></label>` : ""}
    ${cleanFailed && !d.full ? `<div class="result bad">${ic("warn")}<span>Полный доступ выключен, но Google не удалось убрать из настроек agy. <button type="button" class="btn ghost" id="agyFullRetry">Убрать ещё раз</button></span></div>` : ""}
    ${d.full_confirm ? `<div id="agyFullBox" style="margin:12px 0 4px"><label class="chk" style="display:flex;gap:8px;align-items:flex-start;margin:8px 0"><input type="checkbox" id="agyFull"${d.full ? " checked" : ""}><span><b>${esc(d.full_label)}</b>: отдать Antigravity все мои интеграции, включая Диск, почту и календарь Google. Выключено по умолчанию; участникам Google закрыт всегда</span></label>
      <p class="note" id="agyFullPlan">${d.full_plan ? `Агент получит ваши серверы MCP: ${esc(d.full_plan.keep.join(", ") || "нет подходящих")}.${Object.keys(d.full_plan.skip).length ? " Не передаётся: " + esc(Object.entries(d.full_plan.skip).map(([n, w]) => n + " (" + w + ")").join("; ")) + "." : ""} Серверы отдельных папок — при запуске окна в папке.` : ""}</p>
      <div class="result bad" id="agyFullAsk" role="alertdialog" aria-live="polite" hidden>${ic("warn")}<span>${esc(d.full_confirm)}</span></div>
      <div id="agyFullBtns" style="display:flex;gap:8px;margin:8px 0" hidden><button type="button" class="btn ghost" id="agyFullNo">Оставить закрытым</button><button type="button" class="btn" id="agyFullYes">Включить полный доступ</button></div>
      <p class="note">Пульт не передаёт агенту базу паролей и файлы ключей. Но сама программа работает под пользователем сервера и видит его файлы: от них пульт её не изолирует.</p></div>` : ""}</div>`;
  const setFull = async (on) => {                           // «Полный доступ»: сервер сам проверит, что это владелец, и запишет в журнал
    try {
      const r = await api("/api/agy/prefs", on ? { full: true, ack: true } : { full: false });
      cleanFailed = !on && r.cleaned === false;
      toast(on ? "Полный доступ включён — подействует на новые и перезапущенные окна Antigravity"
        : r.cleaned === false ? "Выключено, но файл настроек agy не обновился — выключите ещё раз"
        : "Полный доступ выключен. Открытые окна Antigravity перезапустите: до этого они сохраняют доступ", 5500);
    } catch (er) { toast(er.message, 4500); }
    try { meta.agents = (await api("/api/meta")).agents; } catch (e) { /* меню «Настройки» покажет прежнюю подпись до перезагрузки */ }
    card(alone);
  };
  box.onclick = (e) => {
    const t = e.target.closest("#agyFullYes,#agyFullNo,#agyFullRetry"); if (!t) return;
    if (t.id === "agyFullYes") return setFull(true);
    if (t.id === "agyFullRetry") return setFull(false);
    $("agyFullAsk").hidden = $("agyFullBtns").hidden = true;
  };
  box.onchange = async (e) => {
    const t = e.target.closest("#agyModel,#agyEffort,#agyMcp,#agyMembers,#agyFull"); if (!t) return;
    if (t.id === "agyFull") {                                // включить — только после текста и кнопки «Включить»; выключить — сразу
      if (!t.checked) return setFull(false);
      t.checked = false; $("agyFullAsk").hidden = $("agyFullBtns").hidden = false; return;
    }
    const body = t.id === "agyModel" ? { model: t.value } : t.id === "agyEffort" ? { effort: t.value }
      : t.id === "agyMembers" ? { members: t.checked } : { mcp: t.checked };
    try { await api("/api/agy/prefs", body); toast("Сохранено — подействует на новые и перезапущенные чаты Antigravity"); }
    catch (er) { toast(er.message, 4500); card(alone); }
  };
}

// «Настройки → Antigravity»: отдельный экран — у владельца и у участников, которым владелец открыл агента.
export async function open() {
  show("mcpForm"); formHelp = hv("form.providers"); helpModule = ""; tries = 0;
  if (typeof ensureLogos === "function") await ensureLogos();
  $("title").textContent = "Antigravity"; setSub("<span>агент Google · вход у каждого свой</span>");
  $("mcpForm").innerHTML = '<div id="agyCard"><div class="empty">…</div></div>';
  await card(true);
}
