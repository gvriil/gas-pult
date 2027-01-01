// «Состояние подключений» (T072 п.8; переработано в PR 6 под единую дизайн-систему):
// логическая группировка — «Требуют внимания», «Проверены и работают», свёрнутый блок «Ожидают первого вызова»
// (облачные коннекторы claude.ai и неиспользованные серверы без шума «ещё не проверяли»), фирменные логотипы
// из logos.js и реальное действие «Переподключить» без тупиковой текстовой шторки.
const LABEL = {
  ok: "работает",
  degraded: "работает через запасной путь",
  needs_reauth: "нужен вход",
  failed: "не отвечает",
  disabled: "отключено",
};
const DOT = { ok: "s-running", degraded: "s-approval", needs_reauth: "s-approval", failed: "s-error", disabled: "s-idle" };
const ago = (t) => (t ? agoText(t) : "ожидает вызова");

const PRETTY = {
  "notion-api": "Notion (API)",
  github: "GitHub",
  "shared-browser": "Общий браузер",
  browser: "Браузер пульта",
  playwright: "Playwright",
  searxng: "Веб-поиск (SearXNG)",
  context7: "Документация (Context7)",
  github: "GitHub",
  gitlab: "GitLab",
  linear: "Linear",
  mail: "Почта",
  icloud: "Календарь iCloud",
  calendar: "Календарь",
  "google-drive": "Google Диск",
  gdrive: "Google Диск",
  "tg-owner": "Telegram (личный)",
  "describe-image": "Распознавание картинок",
};

let CH_LG = null;
const loadLogos = () => (CH_LG ? Promise.resolve(CH_LG) : part("logos").then((m) => (CH_LG = m)).catch(() => null));

function parseService(c) {
  const raw = String(c.service || "").trim();
  const isCloud = /^claude\.ai\s+/i.test(raw);
  const cleanName = isCloud ? raw.replace(/^claude\.ai\s+/i, "") : raw;
  const key = cleanName.toLowerCase();
  const title = PRETTY[key] || cleanName;
  const origin = isCloud ? "claude.ai" : c.harness === "gateway" ? "шлюз" : "";
  return { key, title, isCloud, origin };
}

function logoHtml(key, title) {
  const lg = CH_LG || (typeof LOGOS !== "undefined" ? LOGOS : null);
  const svg = lg?.byId(key) || lg?.byName(title) || lg?.byName(key) || "";
  if (svg) return `<span class="brand-ic">${svg}</span>`;
  const fb = { browser: "globe", "shared-browser": "globe", playwright: "globe", searxng: "search", context7: "book",
    mail: "mail", icloud: "cal", calendar: "cal" }[key] || "plug";
  return `<span class="brand-ic">${ic(fb)}</span>`;
}

function row(c, compact) {
  const { key, title, origin } = parseService(c);
  const left = c.refresh_expires_at ? c.refresh_expires_at * 1000 - Date.now() : null;
  const soon = left != null && left > 0 && left < 864e5
    ? " · вход истекает через " + Math.max(1, Math.round(left / 36e5)) + " ч" : "";
  const fb = c.fallback_active ? " · через " + (c.fallback || "запасной путь") : "";
  const needAct = c.status === "needs_reauth" || c.status === "failed" || c.status === "degraded";
  const stText = c.last_check
    ? `${LABEL[c.status] || c.status}${fb}${soon} · ${ago(c.last_check)}`
    : (origin === "claude.ai" ? "облачный коннектор · проверяется при вызове" : "ожидает первого вызова");
  const errLine = c.last_error && c.status !== "ok"
    ? `<div class="ch-err">${esc(c.last_error.replace(/^последние вызовы не удались:\s*/i, "").slice(0, 140))}</div>` : "";
  return `<div class="card ch-row${needAct ? " ch-attn" : ""}${compact ? " ch-compact" : ""}" data-ch="${esc(c.id)}">
    <div class="ch-main">
      ${logoHtml(key, title)}
      <div class="ctext">
        <div class="ch-title">
          <span class="name">${esc(title)}</span>
          ${origin ? `<span class="ch-src">${esc(origin)}</span>` : ""}
          <i class="sdot ${DOT[c.status] || "s-idle"}" title="${esc(LABEL[c.status] || c.status)}"></i>
        </div>
        <div class="meta">${esc(stText)}</div>
        ${errLine}
      </div>
      <div class="ch-acts">
        <button class="icon-btn ch-rf" type="button" data-ch-check="${esc(c.id)}" title="Проверить сейчас" aria-label="Проверить ${esc(title)}">${ic("refresh", "s16")}</button>
        ${needAct ? `<button class="btn sm" type="button" data-ch-re="${esc(c.id)}" data-ch-svc="${esc(key)}">Переподключить</button>` : ""}
      </div>
    </div>
  </div>`;
}

function paint(box, d) {
  const items = d.items || [];
  const attn = items.filter((c) => ["failed", "needs_reauth", "degraded"].includes(c.status));
  const verified = items.filter((c) => c.status === "ok" && c.last_check);
  const pending = items.filter((c) => !attn.includes(c) && !verified.includes(c));
  const n = attn.length;

  box.innerHTML = `<div class="ch-head">
      <div class="ch-hl">
        <div class="section" style="margin:0">Состояние подключений</div>
        <div class="chips" style="margin:6px 0 0">
          <span class="chip ${n ? "bad" : verified.length ? "ok" : ""}">${ic(n ? "warn" : verified.length ? "check" : "wait", "s16")}${n ? `Требуют внимания: ${n}` : verified.length ? "Сбоев нет" : "Ещё не проверяли — нажмите «Проверить все»"}</span>
          ${verified.length ? `<span class="chip">Проверено: ${verified.length}</span>` : ""}
        </div>
      </div>
      <button class="btn ghost sm" type="button" data-ch-all style="width:auto">${ic("refresh", "s16")}Проверить все</button>
    </div>
    ${!items.length ? '<div class="panel"><p class="note" style="margin:0">Проверка подключений ещё не запускалась — нажмите «Проверить все».</p></div>' : ""}
    ${attn.length ? `<div class="ch-group"><div class="ch-sub">Требуют внимания</div><div class="ch-grid ch-grid-1">${attn.map((c) => row(c, false)).join("")}</div></div>` : ""}
    ${verified.length ? `<div class="ch-group"><div class="ch-sub">Проверены и работают</div><div class="ch-grid">${verified.map((c) => row(c, true)).join("")}</div></div>` : ""}
    ${pending.length ? `<details class="ch-more"><summary>Ожидают первого вызова (${pending.length}) — облачные и неиспользованные</summary>
      <p class="note" style="margin:6px 0 10px">Эти подключения проверяются автоматически при первом вызове агентом или по кнопке «Проверить все».</p>
      <div class="ch-grid">${pending.map((c) => row(c, true)).join("")}</div></details>` : ""}`;
}

function openNativeReconnect(id, svc, r) {
  const k = (svc || "").toLowerCase();
  if (typeof mcpData !== "undefined" && mcpData) {
    const conn = (mcpData.connectors || []).find((c) => c.id?.toLowerCase() === k || c.title?.toLowerCase() === k);
    if (conn && typeof connectorView === "function") return connectorView(conn);
    const preset = (mcpData.presets || []).find((p) => p.id?.toLowerCase() === k || p.title?.toLowerCase() === k);
    if (preset && typeof mcpForm === "function") return mcpForm(preset);
  }
  helpSheet("home.integrations");
  sheet("Переподключить", [
    { info: true, icon: "key", label: "Что сделать", sub: r?.hint || "Откройте сервис в списке ниже и войдите заново." },
    ...(typeof setupAct === "function" && /claude/i.test(id)
      ? [{ label: "Обновить вход в Claude", icon: "refresh", run: () => setupAct("login") }] : []),
  ]);
}

export async function section(box) {
  if (!box) return;
  await loadLogos();
  const load = () => api("/api/connhealth").then((d) => { if (box.isConnected) paint(box, d); }, (e) => { if (box.isConnected) box.innerHTML = `<div class="panel"><p class="note" style="margin:0 0 8px">${esc(errText(e, "Не удалось проверить подключения"))}</p><button class="btn ghost sm" type="button" data-ch-retry style="width:auto">${ic("refresh", "s16")}Повторить</button></div>`; });
  box.onclick = (e) => {
    if (e.target.closest("[data-ch-retry]")) return load();
    const all = e.target.closest("[data-ch-all]"), one = e.target.closest("[data-ch-check]"), re = e.target.closest("[data-ch-re]");
    const run = (body, btn) => busy(btn, btn.classList.contains("icon-btn") ? "" : "Проверяю…", async () => {
      try { paint(box, await api("/api/connhealth/check", body)); } catch (err) { toast(errText(err, "Проверка не удалась"), 4500); }
    });
    if (all) return run({}, all);
    if (one) return run({ id: one.dataset.chCheck }, one);
    if (re) {
      return api("/api/connhealth/reconnect", { id: re.dataset.chRe })
        .then((r) => openNativeReconnect(re.dataset.chRe, re.dataset.chSvc, r), (err) => toast(errText(err, "Проверка не удалась"), 4500));
    }
  };
  await load();
}
