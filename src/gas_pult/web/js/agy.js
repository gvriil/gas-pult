// «Google Antigravity» — часть по требованию (#191): карточка в «Настройки → Поставщики». Antigravity (agy) — исполнитель
// в окне, а не поставщик API. Вход у каждого свой (аккаунт Google); данные — только открытые (PUBLIC): Google читает
// запросы и ответы. Проверка agy идёт в фоне на сервере — карточка читает кэш (GET /api/agy) и перечитывает недолго.
// Сервер: routes/agy.py, agy_journal.py; пути — /api/agy и /api/agy/prefs.

let tries = 0;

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
    <label class="chk" style="display:flex;gap:8px;align-items:center;margin:8px 0"><input type="checkbox" id="agyMcp"${d.prefs.mcp ? " checked" : ""}><span>Передавать Antigravity проверенные интеграции: ${esc((d.mcp_allowed || []).join(", "))} (Диск, почта и календарь Google — никогда)</span></label>` : ""}
    ${"members" in d ? `<label class="chk" style="display:flex;gap:8px;align-items:center;margin:8px 0"><input type="checkbox" id="agyMembers"${d.members ? " checked" : ""}><span>Открыть Antigravity участникам (у каждого свой вход Google). Файлы сервера им не изолированы — включайте, когда участникам можно доверять</span></label>` : ""}</div>`;
  box.onchange = async (e) => {
    const t = e.target.closest("#agyModel,#agyEffort,#agyMcp,#agyMembers"); if (!t) return;
    const body = t.id === "agyModel" ? { model: t.value } : t.id === "agyEffort" ? { effort: t.value }
      : t.id === "agyMembers" ? { members: t.checked } : { mcp: t.checked };
    try { await api("/api/agy/prefs", body); toast("Сохранено — подействует на новые и перезапущенные чаты Antigravity"); }
    catch (er) { toast(er.message, 4500); card(alone); }
  };
}

// «Настройки → Antigravity»: отдельный экран — у владельца и у участников, которым владелец открыл агента.
export async function open() {
  show("mcpForm"); formHelp = hv("form.providers"); helpModule = ""; tries = 0;
  $("title").textContent = "Antigravity"; setSub("<span>агент Google · вход у каждого свой</span>");
  $("mcpForm").innerHTML = '<div id="agyCard"><div class="empty">…</div></div>';
  await card(true);
}
