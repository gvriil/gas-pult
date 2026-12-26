// Карточка человека (владелец 26.12): что есть, что разрешено и что работает — одним экраном. Сервер — person_card.py.
// Своих настроек здесь нет: права — personSheet, пространство — мастер (spacewizard.js). Часть: part("personcard").

const LOOK = { ok: "check", off: "x", bad: "warn", unknown: "warn", login: "key" };
let bg = null, who = null, data = null;

function style() {
  if ($("pcCss")) return;
  const el = document.createElement("style"); el.id = "pcCss";
  el.textContent = `.pc-kv{display:grid;grid-template-columns:minmax(110px,40%) 1fr;gap:8px 12px;margin:0 0 6px}.pc-kv dt{color:var(--text-secondary)}.pc-kv dd{margin:0;overflow-wrap:anywhere}
  .pc-row{display:flex;gap:10px;align-items:flex-start;padding:9px 0;border-top:1px solid var(--border-subtle)}.pc-row>.i{flex:none;margin-top:2px;color:var(--text-secondary)}
  .pc-row.ok>.i{color:var(--status-success)}.pc-row.bad>.i{color:var(--status-danger)}.pc-row>div{flex:1;min-width:0}.pc-row b{display:block;font-weight:600}.pc-row small{color:var(--text-secondary);overflow-wrap:anywhere}`;
  document.head.append(el);
}

const kv = (rows) => `<dl class="pc-kv">${rows.map((r) => `<dt>${esc(r.k)}</dt><dd>${esc(r.v)}</dd>`).join("")}</dl>`;
const row = (r) => `<div class="pc-row ${r.state}">${ic(LOOK[r.state] || "warn", "s16")}<div><b>${esc(r.title)}${r.allowed ? "" : ' <span class="chip">закрыто</span>'}</b>
  <small>${esc(r.text)}${r.fix ? " · " + esc(r.fix) : ""}</small></div></div>`;
const at = (rows) => rows[0] ? new Date(rows[0].at * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) : "";

export async function open(p) {
  style(); who = p; bg?.remove();
  bg = sSheet(hv("sheet.person-card"), p.name || "ID " + p.id, `<p class="note">Проверяю…</p>`, click);
  await load();
}

async function load() {
  const el = bg.querySelector(".s-body");
  try { data = await api("/api/people/card?id=" + who.id); } catch (e) { el.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(e.message)}</span></div>`; return; }
  const d = data;
  const renew = d.access_until ? sChip(!!d.renew_days, 'data-pcrenew="1"', "Продлевать автоматически", ic("refresh")) : "";
  el.innerHTML = `${d.paused ? `<div class="result bad">${ic("warn")}<span>Пространство на паузе: войти нельзя.</span></div>` : ""}${kv(d.general)}
    ${d.note ? `<p class="note">${esc(d.note)}</p>` : ""}
    ${d.models.length ? `<p class="s-lbl">Модели и подписки</p>${d.models.map(row).join("")}<p class="s-lbl">Расход</p>${kv(d.money)}` : ""}
    ${d.tools.length ? `<p class="s-lbl">Инструменты</p>${d.tools.map(row).join("")}<p class="note">Проверено в ${esc(at(d.tools))}. Модели отдельным вопросом не проверялись: он тратит лимит.</p>` : ""}
    ${!d.space ? `<p class="note">Человек работает без отдельного пространства, на вашем сервере. Инструменты общие.</p>` : ""}
    <div class="scn-opts">${sChip(false, 'data-pcagain="1"', "Проверить ещё раз", ic("refresh"))}${sChip(false, 'data-pcrights="1"', "Права и роль", ic("key"))}
      ${d.space && !d.note ? sChip(false, 'data-pcspace="1"', "Пространство", ic("flask")) + sChip(false, 'data-pcset="1"', "Изменить настройки", ic("edit")) : ""}${renew}</div>`;
}

async function click(b) {
  const d = b.dataset;
  if (d.pcagain) return busy(b, "Проверяю…", load);
  if (d.pcrights) { bg.remove(); return part("people").then((m) => m.personSheet(who)); }
  if (d.pcspace) { bg.remove(); return part("spacewizard").then((m) => m.state(data.space)); }
  if (d.pcset) { bg.remove(); const t = data.general.find((x) => x.k === "Пространство"); return part("spacewizard").then((m) => m.applyTo(data.space, t?.v || data.space)); }
  if (d.pcrenew) return busy(b, "Сохраняю…", async () => {
    try { await api("/api/people/renew", { id: who.id, days: data.renew_days ? 0 : 30 }); toast(data.renew_days ? "Продлеваться не будет" : "Доступ будет продлеваться на 30 дней"); await load(); } catch (e) { toast(e.message, 5000); }
  });
}
