// «Состояние подключений» (T072 п.8, 04.12; владелец: «чтобы все подключения работали корректно… если что-то отключится,
// чтобы мы не теряли соединение»): проверка работой, а не списком. Плашка «Требуют внимания: N», «Проверить все»,
// у карточки — статус, «проверено N мин назад», «работает через запасной путь», «Проверить», «Переподключить» (одна
// кнопка, сразу подсказка, куда нажать). Только владельцу. Грузится по требованию: part("connhealth").
const LABEL = { ok: "работает", degraded: "работает через запасной путь", needs_reauth: "нужен вход", failed: "не отвечает",
  disabled: "отключено" };
const DOT = { ok: "s-running", degraded: "s-approval", needs_reauth: "s-approval", failed: "s-error", disabled: "s-idle" };
const ago = (t) => (t ? agoText(t) : "ещё не проверяли");

function row(c) {
  const left = c.refresh_expires_at ? c.refresh_expires_at * 1000 - Date.now() : null;
  const soon = left != null && left > 0 && left < 864e5 ? " · вход истекает через " + Math.max(1, Math.round(left / 36e5)) + " ч" : "";
  const fb = c.fallback_active ? " · через " + (c.fallback || "запасной путь") : "";
  return `<div class="card ch-row" data-ch="${esc(c.id)}"><div class="row"><i class="sdot ${DOT[c.status] || "s-idle"}"></i>
    <div class="ctext"><div class="name">${esc(c.service)}</div>
    <div class="meta">${esc(LABEL[c.status] || c.status)}${esc(fb)}${esc(soon)} · проверено ${esc(ago(c.last_check))}</div>
    ${c.last_error && c.status !== "ok" ? `<div class="meta">${esc(c.last_error)}</div>` : ""}</div>
    <button class="btn ghost sm" data-ch-check="${esc(c.id)}">Проверить</button>
    ${c.status === "needs_reauth" || c.status === "failed" ? `<button class="btn sm" data-ch-re="${esc(c.id)}">Переподключить</button>` : ""}</div></div>`;
}

function paint(box, d) {
  const n = d.attention;
  box.innerHTML = `<div class="section">Состояние подключений</div>
    <div class="chips"><span class="chip${n ? " accent" : ""}">Требуют внимания <b>${n}</b></span>
      <button class="btn ghost sm" data-ch-all>${ic("refresh", "s16")}Проверить все</button></div>
    ${d.items.length ? d.items.map(row).join("") : '<p class="note">Проверка работой ещё не запускалась — нажмите «Проверить все».</p>'}`;
}

export async function section(box) {
  if (!box) return;
  const load = () => api("/api/connhealth").then((d) => { if (box.isConnected) paint(box, d); }, () => { box.innerHTML = ""; });
  box.onclick = (e) => {
    const all = e.target.closest("[data-ch-all]"), one = e.target.closest("[data-ch-check]"), re = e.target.closest("[data-ch-re]");
    const run = (body, btn) => busy(btn, "Проверяю…", async () => {
      try { paint(box, await api("/api/connhealth/check", body)); } catch (err) { toast(err.message, 4500); }
    });
    if (all) return run({}, all);
    if (one) return run({ id: one.dataset.chCheck }, one);
    if (re) {
      return api("/api/connhealth/reconnect", { id: re.dataset.chRe }).then((r) => sheet("Переподключить", [
        { info: true, icon: "key", label: "Один шаг", sub: r.hint }]), (err) => toast(err.message, 4500));
    }
  };
  await load();
}
