// Форма поставщика моделей (ключ, адрес шлюза, модели, вход в OpenRouter, каталог моделей) — часть по требованию:
// ядро держит только вызов (бюджет ядра index.html, test_ui_parts).
import * as connectCard from "./connectcard.js";
let orLink = null, orTimer = null;
export function profileForm(p, connected) {
  show("mcpForm"); formHelp = hv("form.provider"); helpModule = ""; $("title").textContent = p.title; setSub("<span>модели поставщика</span>");
  clearInterval(orTimer);
  const what = "key:" + p.id, on = !!(connected || p.key), bad = on && p.not_ready;
  // Один-два шага и ссылка «куда зайти» (js/connectcard.js): вход, шлюз или ключ — главное действие одно
  const how = p.oauth ? [`Нажмите «Войти через ${p.title}» — откроется сайт: войдите (Google, GitHub или почта) и нажмите «Authorize»`, "Ключ вернётся сам — копировать ничего не нужно"]
    : p.gateway ? [{ text: `Поднимите свой шлюз для ${p.short} и впишите его адрес`, link: p.guide ? { url: p.guide, label: "Как поднять шлюз" } : null }, "Вставьте ключ шлюза и нажмите «Подключить»"]
    : [{ text: `Создайте ключ у ${p.title}`, link: p.key_url ? { url: p.key_url, label: "Где взять ключ" } : null }, "Вставьте ключ ниже и нажмите «Подключить»"];
  const keyField = `<div class="field"><label for="profKey">${p.key ? "Заменить ключ (сейчас " + esc(p.key.tail) + ")" : p.gateway ? "Ключ шлюза" : "Ключ"}</label>
      <div class="inp"><input id="profKey" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="вставьте ключ">
      <button class="icon" type="button" data-eye="profKey" aria-label="Показать">${ic("eye")}</button></div>
      <div class="hint">Хранится только на сервере (права 600) и в панель больше не возвращается — копию держите в менеджере паролей.</div></div>`;
  $("mcpForm").innerHTML = `<div class="panel">
    <div class="hero">${mono(p.title, p.id)}<h2 class="serif">${esc(p.title)}</h2><p>${esc(p.about)}</p></div>
    <div class="cc-st" id="ccStatus"></div>
    ${connected ? `<div class="result ok">${ic("check")}<span>${esc(p.title)} подключён — ключ сохранён на сервере.</span></div>
      <button class="btn ghost" id="profStart0">${ic("newsess")}Новый чат с ${esc(p.title)}</button>` : ""}
    <div class="result wait">${ic("warn")}<span>${p.gateway ? `Код и переписка сессий уходят на ваш шлюз и дальше — ${esc(p.short)}; оплата — по тарифу поставщика. Только для России: шлюз и сервер пульта — в России.`
      : `Код и переписка сессий с ${esc(p.title)} уходят ${esc(p.title)}; оплата — по их тарифу.`}</span></div>
    <div class="section">${on ? "Заменить" : "Как подключить"}</div>
    ${p.oauth && p.key ? `<div class="panel" id="orAcct" style="box-shadow:none"><span class="note">Проверяю аккаунт…</span></div>` : ""}
    ${p.gateway ? `<div class="field"><label for="profUrl">Адрес шлюза</label><input id="profUrl" type="url" autocapitalize="off" spellcheck="false" value="${esc(p.base_url || "")}" placeholder="https://шлюз.пример:8090">
        <div class="hint">${p.base_url ? "Задан — действует для новых сессий." : `Пока не задан — сессии с ${esc(p.short)} не запускаются.`}</div></div>
      <button class="btn quiet sm" id="profUrlSave">Сохранить адрес</button>` : ""}
    ${p.oauth ? `<div id="orWait" hidden></div>` : ""}
    ${p.oauth ? `${connectCard.agreeRow("profAgree")}<button class="btn cc-main" id="orLogin" disabled>${ic("ext")}${p.key ? "Войти заново" : "Войти через " + esc(p.title)}</button>
      <details class="manual"><summary class="note" style="display:inline">Или вставить ключ вручную</summary>${keyField}
        <button class="btn ghost" id="profSave" disabled>Сохранить ключ</button></details>`
      : `${keyField}${connectCard.agreeRow("profAgree")}<button class="btn cc-main" id="profSave" disabled>Подключить</button>`}
    <div id="profResult"></div>
    ${p.key ? '<button class="btn danger sm" id="profDel">Удалить ключ</button>' : ""}
    ${p.limits?.length || p.unsure?.length ? `<details class="cc-adv"><summary>Что работает на этом поставщике</summary>${gapsHtml(p)}</details>` : ""}
    <details class="cc-adv"><summary>Модели</summary>
      <div class="field"><label for="profMain">Основная</label><input id="profMain" autocapitalize="off" spellcheck="false" ${p.id === "openrouter" ? "readonly" : ""} value="${esc(p.main)}" placeholder="${esc(p.default_main || "")}">
        <div class="hint">Для opus и sonnet. ${esc(p.hint || "")}</div>
        ${p.oauth ? `<button class="btn quiet sm" style="margin-top:8px" data-cat="profMain">${ic("grid", "s16")}Выбрать из каталога</button>` : ""}</div>
      <div class="field"><label for="profFast">Быстрая</label><input id="profFast" autocapitalize="off" spellcheck="false" ${p.id === "openrouter" ? "readonly" : ""} value="${esc(p.fast)}" placeholder="${esc(p.default_fast || "")}">
        <div class="hint">Для haiku, фоновых задач и субагентов.</div>
        ${p.oauth ? `<button class="btn quiet sm" style="margin-top:8px" data-cat="profFast">${ic("grid", "s16")}Выбрать из каталога</button>` : ""}</div>
      <button class="btn ghost sm" id="profModels">Сохранить модели</button>
      <button class="btn quiet sm" id="profDefaults">Вернуть по умолчанию</button>
      <p class="note">Изменения моделей и ключа действуют для новых сессий и после «Сменить поставщика».</p></details></div>`;
  $("ccStatus").innerHTML = connectCard.status(bad ? "err" : on ? "on" : "off");
  if (!on) $("mcpForm").querySelector(".section").insertAdjacentHTML("afterend", connectCard.steps(how));
  $("mcpForm").querySelectorAll("[data-eye]").forEach((b) => b.onclick = () => { const i = $(b.dataset.eye); i.type = i.type === "password" ? "text" : "password"; });
  $("profUrlSave")?.addEventListener("click", () => api("/api/models", { profile: p.id, main: p.main, fast: p.fast, base_url: $("profUrl").value.trim() })
    .then((d) => { meta.profiles = d.profiles; toast($("profUrl").value.trim() ? "Адрес шлюза сохранён" : "Адрес шлюза убран"); profileForm(profileOf(p.id)); }).catch((err) => toast(connectCard.human(err.message), 4500)));
  // согласие — галочкой над главной кнопкой (один экран вместо отдельного листа); нет согласия — кнопка не нажимается
  const main = $(p.oauth ? "orLogin" : "profSave"), item = { what, id: p.id, title: p.title };
  let agree = { ok: () => false };
  const ready = () => p.oauth || !!$("profKey").value.trim() || p.gateway && !!p.key;
  connectCard.wireAgree(what, main, { id: "profAgree", ready }).then((a) => { agree = a; });
  $("profKey")?.addEventListener("input", () => { agree.sync?.(); if (p.oauth) $("profSave").disabled = !$("profKey").value.trim(); });
  $("profSave").onclick = (e) => { const btn = e.currentTarget;
    if (!agree.ok()) return toast("Поставьте галочку «Принимаю» над кнопкой", 3500);
    busy(btn, "Проверяю ключ…", async () => {
    try {
      await (await part("connections")).agree(item);
      const d = await api("/api/keys", { provider: p.id, key: $("profKey").value });
      await reloadProfiles(); haptic("notificationOccurred", "success");
      $("profResult").innerHTML = `<div class="result ok">${ic("check")}<span>${d.checked ? "Ключ работает" : "Ключ сохранён — проверится при первом запуске сессии"}.</span></div>
        <button class="btn ghost" id="profStart">${ic("newsess")}Новый чат с ${esc(p.title)}</button>`;
      $("profStart").onclick = () => newSession(p.id); $("profKey").value = "";
    } catch (err) { $("profResult").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(connectCard.human(err.message))}</span></div>`; haptic("notificationOccurred", "error"); }
  }); };
  $("profDel")?.addEventListener("click", () => confirmDanger(`Удалить ключ ${p.title}? Уже открытые сессии доработают, новые с ним не запустятся.`, async () => {
    await api("/api/keys/remove", { provider: p.id }); await reloadProfiles(); toast("Ключ удалён"); profileForm(profileOf(p.id));
  }));
  const saveModels = (main, fast) => api("/api/models", { profile: p.id, main, fast }).then((d) => { meta.profiles = d.profiles; toast("Модели сохранены"); profileForm(profileOf(p.id)); }).catch((err) => toast(connectCard.human(err.message), 4500));
  $("profModels").onclick = () => saveModels($("profMain").value.trim(), $("profFast").value.trim());
  $("profDefaults").onclick = () => saveModels(p.default_main, p.default_fast);
  $("profStart0")?.addEventListener("click", () => newSession(p.id));
  $("mcpForm").querySelectorAll("[data-cat]").forEach((b) => b.onclick = () => openCatalog($(b.dataset.cat)));
  if (p.oauth) oauthWire(p, () => agree);
}
// Вход в OpenRouter: ссылку готовим заранее, чтобы открыть её прямо в нажатии (браузеры не любят окна после ожидания).
function oauthWire(p, getAgree) {
  const fetchLink = () => api("/api/openrouter/start", {}).then((d) => (orLink = { url: d.url, t: Date.now() }));
  const what = "key:openrouter", ask = async () => {   // согласие — галочкой в карточке (js/connectcard.js), без отдельного листа
    if (!getAgree().ok()) { toast("Поставьте галочку «Принимаю» над кнопкой", 3500); return false; }
    return (await part("connections")).agree({ what, id: p.id, title: p.title });
  };
  if (!orLink || Date.now() - orLink.t > 8 * 60000) part("connections").then((m) => m.given(what)).then((ok) => ok && fetchLink()).catch(() => {});   // без согласия ссылку не готовим
  if (p.key) api("/api/openrouter/info").then((a) => {
    const usd = (v) => v == null ? "—" : "$" + (+v).toFixed(2);
    document.getElementById("orAcct").innerHTML = `<div class="row"><span class="name" style="flex:1">${esc(a.label || "ключ " + p.key.tail)}</span>
      <span class="chip ok">${a.is_free_tier ? "бесплатный тариф" : "подключён"}</span></div>
      <p class="note" style="margin:8px 0 0">Потрачено всего ${usd(a.usage)}, за месяц ${usd(a.usage_monthly)} · ${a.limit == null ? "без лимита на ключ" : "лимит " + usd(a.limit) + ", осталось " + usd(a.limit_remaining)}</p>`;
  }).catch((e) => { document.getElementById("orAcct").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(connectCard.human(e.message))}</span></div>`; });
  $("orLogin").onclick = async () => {
    if (!(await ask())) return;
    let url = orLink && Date.now() - orLink.t < 9 * 60000 ? orLink.url : null;
    orLink = null;
    if (!url) { toast("Готовлю вход…"); try { url = (await fetchLink()).url; orLink = null; } catch (e) { return toast(e.message, 4500); } }
    openUrl(url);
    const before = p.key?.tail || "", t0 = Date.now();
    $("orWait").hidden = false;
    $("orWait").innerHTML = `<div class="result wait">${ic("wait")}<span>Жду ключ от ${esc(p.title)} — войдите и нажмите «Authorize». Проверяю каждые 3 секунды…</span></div>`;
    clearInterval(orTimer);
    orTimer = setInterval(async () => {
      if (view !== "mcpForm" || Date.now() - t0 > 10 * 60000) return clearInterval(orTimer);
      await reloadProfiles();
      const np = profileOf(p.id);
      if (np?.key && np.key.tail !== before) { clearInterval(orTimer); haptic("notificationOccurred", "success"); profileForm(np, true); }
    }, 3000);
    fetchLink().catch(() => {});                       // на случай «попробовать ещё раз»
  };
}
// Каталог моделей OpenRouter: сервер возвращает только утверждённые ID.
export function openCatalog(input) {
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.catalog");
  bg.innerHTML = `<div class="sheet picker" role="dialog"><h3>Модели OpenRouter</h3>
    <div class="search"><input id="catQ" type="search" autocapitalize="off" spellcheck="false" placeholder="поиск: DeepSeek, MiniMax, Kimi…"></div>
    <div id="catList"><div class="empty">Загружаю каталог…</div></div><button class="cancel" data-close>Отмена</button></div>`;
  document.body.append(bg);
  let all = [];
  const fmt = (m) => [m.ctx ? Math.round(m.ctx / 1000) + "K контекста" : "", m.in == null ? "" : `$${m.in} / $${m.out} за 1 млн`].filter(Boolean).join(" · ");
  const draw = () => {
    const q = bg.querySelector("#catQ").value.trim().toLowerCase();
    const hits = all.filter((m) => !q || m.id.toLowerCase().includes(q) || m.name.toLowerCase().includes(q))
      .sort((a, b) => a.name.localeCompare(b.name)).slice(0, 60);
    bg.querySelector("#catList").innerHTML = hits.length ? hits.map((m) => `<button data-id="${esc(m.id)}">${ic("chip")}<span>${esc(m.name)}
      <small><span class="mid">${esc(m.id)}</span>${fmt(m) ? " · " + esc(fmt(m)) : ""}</small></span></button>`).join("")
      : '<div class="empty">Ничего не нашлось</div>';
  };
  bg.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (e.target === bg || b?.hasAttribute("data-close")) return bg.remove();
    if (b?.dataset.id) { input.value = b.dataset.id; bg.remove(); toast("Выбрано — нажмите «Сохранить модели»", 3500); }
  });
  bg.querySelector("#catQ").addEventListener("input", draw);
  api("/api/openrouter/models").then((d) => { all = d.models; draw(); })
    .catch((e) => { bg.querySelector("#catList").innerHTML = `<div class="result bad" style="margin:0 16px">${ic("warn")}<span>${esc(e.message)}</span></div>`; });
}
