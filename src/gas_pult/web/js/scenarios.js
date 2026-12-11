// «Примерочная» («Примерить на себя»): понял → примерил → подключил (scenarios.py, docs/SCENARIOS.md).
// Вынесено из ядра index.html в часть по требованию (#191, Лагода v2 PR 1).
let scnData = null;
let scn = null;
let bound = false;

const H = () => window._scnHost;
const scnWord = (n) => (n === 1 ? "модуль" : n < 5 ? "модуля" : "модулей");

export async function scnLoad() {
  if (!scnData) scnData = await H().api("/api/scenarios");
  return scnData;
}

export function getData() {
  return scnData;
}

function bindEvents() {
  if (bound) return;
  bound = true;
  const h = H();
  h.$("mcpForm").addEventListener("click", (e) => {
    const c = e.target.closest("[data-scn]");
    if (c) return scenariosView(c.dataset.scn, h.getFormBack());
    const i = e.target.closest("[data-scn-ind]");
    if (i) {
      const r = scnData?.scenarios.find((x) => x.industries.includes(i.dataset.scnInd));
      return r && scnOpen(r, 0, h.modulesView);
    }
    const a = e.target.closest("[data-scn-entry]");
    if (a) return scenariosView(null, h.modulesView);
    if (!scn) return;
    const g = e.target.closest("[data-scn-go]");
    if (g) {
      scn.step = Math.max(0, Math.min(scn.r.timeline_steps.length + 1, +g.dataset.scnGo));
      return scnRender();
    }
    const o = e.target.closest("[data-scn-opt]");
    if (o) {
      scn.picked[scn.step] = +o.dataset.scnOpt;
      h.haptic("selectionChanged");
      h.toast(scn.r.timeline_steps[scn.step - 1].decisions[+o.dataset.scnOpt].outcome_toast, 5000);
      return scnRender();
    }
    if (e.target.closest("[data-scn-connect]")) {
      scn.connect = true;
      scnRender();
      return h.$("mcpForm").querySelector("[data-scn-mod]")?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
    if (e.target.closest("[data-scn-all]")) return scenariosView(null, scn.list);
    const m = e.target.closest("[data-scn-mod]");
    if (m) return scnModule(m.dataset.scnMod);
  });

  h.$("mcpForm").addEventListener("input", (e) => {
    const x = e.target.closest("[data-scn-in], [data-scn-range]");
    if (!x || !scn) return;
    const id = x.dataset.scnIn || x.dataset.scnRange;
    const d = scn.r.calculator.inputs.find((y) => y.id === id);
    const v = Number(String(x.value).replace(",", "."));
    const ok = x.value.trim() !== "" && Number.isFinite(v) && v >= d.min && v <= d.max;
    const box = x.closest(".scn-field");
    if (x.dataset.scnRange) box.querySelector("[data-scn-in]").value = x.value;
    else if (ok) box.querySelector("[data-scn-range]").value = x.value;
    box.querySelector("[data-scn-in]").classList.toggle("bad", !ok);
    box.querySelector(".hint").textContent = ok
      ? d.about
      : `Число от ${String(d.min).replace(".", ",")} до ${String(d.max).replace(".", ",")} — считаю по ближайшей границе.`;
    scn.vals[d.id] = x.value;
    scnGain();
  });
}

export async function scenariosView(roleId, from) {
  bindEvents();
  const h = H();
  const back = from || h.goSessions;
  h.show("mcpForm");
  h.setFormState(back, h.hv("scenarios"), "");
  h.$("title").textContent = "Примерить на себя";
  h.setSub("<span>день с агентом в вашей роли — пример</span>");
  h.$("mcpForm").innerHTML = '<div class="empty">Загружаю роли…</div>';
  try {
    await scnLoad();
  } catch (e) {
    h.$("mcpForm").innerHTML = `<div class="result bad">${h.ic("warn")}<span>${h.esc(e.message)}</span></div>`;
    return;
  }
  const r = roleId && scnData.scenarios.find((x) => x.id === roleId);
  if (r) return scnOpen(r, 0, () => scenariosView(null, back), back);
  const groups = [...new Set(scnData.scenarios.map((x) => x.industries[0]))];
  const meta = h.getMeta();
  h.$("mcpForm").innerHTML = `<div class="mods">
    <p class="note">Выберите роль — покажем день с агентом: сообщения со временем и кнопки-решения, как в модулях, а в конце — калькулятор пользы с допущениями, которые можно поправить. Всё — выдуманный пример, ничего не отправляется.</p>
    ${groups.map((g) => `<div class="section">${h.esc(g)}</div>` + scnData.scenarios.filter((x) => x.industries[0] === g).map((x) =>
      `<button class="card" data-scn="${h.esc(x.id)}"><div class="row"><span class="mono">${h.ic("eye")}</span><div class="ctext"><div class="name">${h.esc(x.title)}</div>
        <div class="meta">${h.esc(x.short)}</div><span class="chip">${h.ic("puzzle", "s16")}${x.modules.length} ${scnWord(x.modules.length)}</span></div>${h.ic("chevron")}</div></button>`).join("")).join("")}
    <p class="note">Другие отрасли каталога появятся здесь следующим шагом.</p>
    ${scnData.errors?.length && meta?.role === "owner" ? `<div class="result bad">${h.ic("warn")}<span>Не загружены: ${h.esc(scnData.errors.join("; "))}</span></div>` : ""}</div>`;
}

export function scnOpen(r, step, back, list) {
  bindEvents();
  scn = { r, step, picked: {}, vals: {}, back, list: list || back, connect: false };
  H().setFormBack(back);
  scnRender();
}

function scnRender() {
  const h = H();
  const { r, step } = scn;
  const steps = r.timeline_steps;
  const n = steps.length;
  const last = n + 1;
  h.show("mcpForm");
  h.setFormState(scn.back, h.hv("scenarios"));
  h.$("title").textContent = r.title;
  h.setSub(`<span>${step === 0 ? "кто вы" : step <= n ? `шаг ${step} из ${n}` : "ваша польза"}</span>`);
  const bar = `<div class="scn-steps">${Array.from({ length: last + 1 }, (_, i) => `<i class="${i <= step ? "on" : ""}"></i>`).join("")}</div>`;
  const nav = (prev, next, nextLabel = "Дальше") =>
    `<div class="scn-nav">${prev ? `<button class="btn ghost" data-scn-go="${step - 1}">${h.ic("back")}Назад</button>` : ""}${next ? `<button class="btn" data-scn-go="${step + 1}">${h.esc(nextLabel)}${h.ic("chevron")}</button>` : ""}</div>`;
  let body = "";
  if (step === 0) {
    body = `<div class="hero"><span class="mono">${h.ic("eye")}</span><h2 class="serif">${h.esc(r.title)}</h2><p>${h.esc(r.short)}</p></div>
      <div class="panel"><div class="section" style="margin-top:0">Кто вы и что болит</div><p style="margin:0">${h.esc(r.who)}</p></div>
      <div class="section">Модули</div><div class="panel"><div class="conn">${r.modules.map((m) => `<span class="chip accent">${h.ic("puzzle", "s16")}${h.esc(m.title)}</span>`).join("")}</div>
        <p class="note" style="margin:8px 0 0">Дальше — день с агентом: ${n} шагов. Нажимайте кнопки — покажем, что произошло бы. Имена, адреса и цифры — пример.</p></div>
      ${nav(false, true, "Начать день")}`;
  } else if (step <= n) {
    const st = steps[step - 1];
    const j = scn.picked[step];
    const d = j == null ? null : st.decisions[j];
    body = `<div class="panel">
      <div class="scn-when"><span class="t">${h.esc(st.at)}</span>${st.day ? `<span class="chip">${h.esc(st.day)}</span>` : ""}${st.module_title ? `<span class="chip accent">${h.ic("puzzle", "s16")}${h.esc(st.module_title)}</span>` : ""}<span class="chip s-approval">пример</span></div>
      <div class="scn-msg">${h.esc(st.text)}</div>
      ${st.decisions.length ? `<div class="scn-opts">${st.decisions.map((x, i) => `<button class="scn-opt ${i === j ? "on" : ""}" data-scn-opt="${i}">${h.esc(x.label)}</button>`).join("")}</div>` : ""}
      ${d ? `<div class="scn-res">${h.ic("chevron")}<span><b>Что произошло бы:</b> ${h.esc(d.outcome_toast)} <span class="chip s-approval">ничего не выполнено</span></span></div>` : ""}</div>
      ${nav(true, true, step === n ? "Итог: ваша польза" : "Дальше")}`;
  } else {
    const can = h.getMeta()?.role !== "viewer";
    const c = r.calculator;
    const field = (x) => {
      const v = scn.vals[x.id] ?? x.default;
      const id = h.esc(x.id);
      return `<div class="field scn-field"><label for="scnR_${id}">${h.esc(x.title)}</label>
      <div class="scn-slide"><input id="scnR_${id}" data-scn-range="${id}" type="range" min="${x.min}" max="${x.max}" step="${x.step}" value="${h.esc(v)}" aria-describedby="scnH_${id}">
        <input data-scn-in="${id}" type="number" inputmode="decimal" min="${x.min}" max="${x.max}" step="${x.step}" value="${h.esc(v)}" aria-label="${h.esc(x.title)}"><span class="u">${h.esc(x.unit)}</span></div>
      <div class="hint" id="scnH_${id}">${h.esc(x.about)}</div></div>`;
    };
    body = `<div class="section" style="margin-top:0">Без агента</div><div class="panel"><p style="margin:0">${h.esc(r.without)}</p></div>
      <div class="section">Ваша польза — оценка</div><div class="panel">
        <div class="scn-gain" id="scnGain"></div>
        <p class="note" style="margin:10px 0 0">${h.esc(c.assumptions_disclaimer)}</p>
        <div class="section" style="margin:12px 0 6px">Ваши цифры</div><div class="scn-in">${c.inputs.filter((x) => !x.assumption).map(field).join("")}</div>
        <div class="section" style="margin:4px 0 6px">Допущения — поправьте</div><div class="scn-in">${c.inputs.filter((x) => x.assumption).map(field).join("")}</div></div>
      <div class="section">Что нужно от вас</div><div class="panel"><ul class="scn-list">${r.needs.map((x) => `<li>${h.esc(x)}</li>`).join("")}</ul></div>
      <div class="section">Первый шаг</div><div class="panel"><p style="margin:0">${h.esc(r.first_step)}</p></div>
      ${can ? (scn.connect ? `<div class="section">Подключить</div><div class="panel"><p class="note" style="margin:0 0 8px">Пространство создаётся из одного модуля — начните с первого, остальные добавите так же. Данные клиента (выгрузки, доступы) — после создания, по списку выше.</p>
        ${r.modules.map((m) => `<div class="mrow">${h.ic("puzzle")}<div class="ctext"><b>${h.esc(m.title)}</b><button class="btn ghost sm" data-scn-mod="${h.esc(m.id)}">${h.ic("plus")}Создать пространство</button></div></div>`).join("")}</div>`
        : `<button class="btn" data-scn-connect>${h.ic("check")}Подключить</button>`)
        : '<p class="viewonly">У вас доступ только на просмотр — подключить может владелец пульта или участник.</p>'}
      ${nav(true, false)}<div class="scn-nav"><button class="btn quiet" data-scn-all>Другие роли</button></div>`;
  }
  h.$("mcpForm").innerHTML = `<div class="mod">${bar}${body}</div>`;
  if (step > n) scnGain();
}

function scnGain() {
  const h = H();
  const res = h.benefitCalc(scn.r, scn.vals);
  const byId = Object.fromEntries(scn.r.calculator.inputs.map((x) => [x.id, x]));
  const fmtv = (v) => String(v).replace(".", ",");
  h.$("scnGain").innerHTML = res.lines.map((x, i) => {
    const f = scn.r.calculator.formulas[i];
    const used = f.of.filter((k) => byId[k].assumption).map((k) => `${byId[k].title.toLowerCase()} — ${fmtv(res.inputs[k])} ${byId[k].unit}`);
    return `<div class="scn-line"><div>${h.esc(x.title)}${x.caption ? ` <span class="chip s-approval">${h.esc(x.caption)}</span>` : ""}</div><div class="v">${h.esc(x.text)}</div>
      ${used.length ? `<small>Допущение: ${h.esc(used.join("; "))}</small>` : ""}<small>${h.esc(x.about)}</small></div>`;
  }).join("");
}

async function scnModule(id) {
  const h = H();
  const r = scn;
  const back = () => { scn = r; scnRender(); };
  try {
    if (!h.getModData()) h.setModData(await h.api("/api/modules"));
  } catch (e) {
    return h.toast("Не загрузил модули: " + e.message, 4000);
  }
  const m = h.getModData().modules.find((x) => x.id === id);
  if (!m) {
    return h.toast(
      h.isDemo() ? "Демо: в панели здесь откроется экран модуля — имя папки и «Создать»" : "Этого модуля нет в каталоге — обновите список модулей",
      4000,
    );
  }
  h.moduleView(m);
  h.setFormBack(back);
}
