// «Настройки → Тестовые профили» (lab.py, docs/OWNER-LAB.md; владелец 17.12): владелец пишет от лица разных людей — на
// своих подписках. Выключатель режима, профили, что каждому открыто, ссылки (браузер, Telegram) и аккаунты для групп.
// Только владельцу: у самого профиля — обычный чат, без пометок. Сервер: routes/lab.py; права проверяет gate.py.

const FEW = ["claude", "codex", "antigravity"];
let D = null;

async function load() { D = await api("/api/lab"); return D; }
const of = (id) => D.profiles.find((p) => p.id === id);
const opened = (p) => D.what.filter((x) => p.open.includes(x.id)).map((x) => x.title).join(", ") || "ничего не открыто";
const save = async (body, then) => { try { const r = await api("/api/lab/profile", body); D = r; then(of(r.id)); } catch (e) { toast(e.message, 5000); if (body.id && of(body.id)) then(of(body.id)); } };

export async function open() {
  try { await load(); } catch (e) { return toast(e.message, 5000); }
  main();
}

function main() {
  helpSheet("settings.lab");
  if (!D.allowed) return sheet("Тестовые профили", [{ info: true, icon: "lock", label: "Режим закрыт в настройках сервера", sub: "в config.toml: owner_lab_mode = false" }]);
  sheet("Тестовые профили", [
    { label: "Режим владельца", icon: "bolt", toggle: D.on, sub: D.on ? "включён: профили и ваши чаты — сначала на ваших подписках" : "выключен: профили могут только читать свою переписку",
      run: async () => { try { D = await api("/api/lab", { on: !D.on }); toast(D.on ? "Режим включён" : "Режим выключен — профили только читают переписку"); } catch (e) { toast(e.message, 5000); } main(); } },
    { head: D.profiles.length ? "Профили" : "Профилей пока нет" },
    ...D.profiles.map((p) => ({ label: p.name, icon: p.live ? "place" : "lock", sub: [p.role, p.live ? opened(p) : "выключен"].filter(Boolean).join(" · "), run: () => card(p) })),
    { label: "Новый профиль", icon: "plus", sub: "сотрудник, руководитель, клиент — вы пишете от его лица", run: () => form() },
  ]);
}

function card(p) {
  const names = (p.tg || []).map((x) => D.people.find((y) => y.id === x)?.name || String(x)).join(", ");
  helpSheet("settings.lab");
  sheet(p.name, [
    { label: "Ссылка для входа", icon: "qr", sub: "браузер, телефон или Telegram — чат откроется без входа в пульт", run: () => where(p) },
    ...(p.links.length ? [{ head: "Действующие ссылки" }] : []),
    ...p.links.map((x) => ({ label: `Проект «${x.project || "без названия"}»`, icon: "folder", sub: x.devices ? `устройств: ${x.devices} из ${x.max} — нажмите, чтобы отозвать` : "ещё не открыта — нажмите, чтобы отозвать",
      run: () => confirmDanger(`Отозвать ссылку профиля «${p.name}»? Устройства сразу потеряют доступ, чаты останутся.`, async () => {
        try { await api("/api/focus/revoke", { id: x.id }); toast("Ссылка отозвана"); await load(); } catch (e) { toast(e.message, 5000); } card(of(p.id)); }) })),
    { head: "Что открыто" },
    ...D.what.map((x) => ({ label: x.title, icon: FEW.includes(x.id) ? "chip" : { auto: "spark", more: "coin", groups: "chat", tools: "puzzle" }[x.id], sub: x.about, toggle: p.open.includes(x.id),
      run: () => save({ id: p.id, open: p.open.includes(x.id) ? p.open.filter((y) => y !== x.id) : [...p.open, x.id] }, card) })),
    { head: "Профиль" },
    { label: "Аккаунты Telegram", icon: "send", sub: names || "для групп: отметьте аккаунты, с которых пишете вы", run: () => accounts(p) },
    { label: "Имя и роль", icon: "edit", sub: [p.name, p.role].filter(Boolean).join(" · "), run: () => form(p) },
    { label: p.live ? "Выключить профиль" : "Включить профиль", icon: p.live ? "x" : "check", danger: p.live, sub: p.live ? "закроется сразу; чаты и ссылки останутся" : "всё, что открыто выше, снова заработает",
      run: () => save({ id: p.id, off: p.live, ...(p.live ? {} : { until: 0 }) }, card) },
  ]);
}

function form(p) {
  const bg = sSheet("settings.lab", p ? "Имя и роль" : "Новый профиль", `
    <div class="field"><label for="labName">Имя</label><input id="labName" maxlength="60" autocomplete="off" placeholder="Мария" enterkeyhint="next"></div>
    <div class="field"><label for="labRole">Роль</label><input id="labRole" maxlength="60" autocomplete="off" placeholder="руководитель отдела" enterkeyhint="go">
      <div class="hint">Имя и роль узнает помощник: он будет отвечать этому человеку, а не вам.</div></div>
    <button class="btn wide" type="button" data-go="1">${ic("check")}${p ? "Сохранить" : "Создать профиль"}</button>`, (b) => {
    if (!b.dataset.go) return;
    const name = $("labName").value.trim(), role = $("labRole").value.trim();
    if (!name) { $("labName").focus(); return toast("Дайте профилю имя", 2500); }
    busy(b, "Сохраняю…", () => save({ ...(p ? { id: p.id } : {}), name, role }, (x) => { bg.remove(); if (x) card(x); }));
  });
  $("labName").value = p?.name || ""; $("labRole").value = p?.role || "";
  $("labRole").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); bg.querySelector("[data-go]").click(); } };
  $("labName").focus();                             // сразу, без таймера: он уводил курсор из «Роли» обратно в «Имя»
}

function accounts(p) {
  const on = new Set(p.tg || []), known = D.people.map((x) => x.id);
  const bg = sSheet("settings.lab", "Аккаунты Telegram", `
    <p class="note">На вопросы с этих аккаунтов бот в группе отвечает по вашей подписке. Отмечайте только те, с которых пишете вы сами.</p>
    ${D.people.length ? `<div class="scn-opts">${D.people.map((x) => sChip(on.has(x.id), `data-acc="${x.id}"`, x.name)).join("")}</div>` : ""}
    <div class="field"><label for="labTg">${D.people.length ? "Другой аккаунт — его ID" : "ID аккаунта"}</label><input id="labTg" inputmode="numeric" autocomplete="off" placeholder="123456789"></div>
    <button class="btn wide" type="button" data-go="1">${ic("check")}Сохранить</button>`, (b) => {
    if (b.dataset.acc) {
      const id = +b.dataset.acc; on.has(id) ? on.delete(id) : on.add(id);
      b.classList.toggle("on", on.has(id)); on.has(id) ? b.setAttribute("aria-pressed", "true") : b.removeAttribute("aria-pressed"); return;
    }
    if (!b.dataset.go) return;
    const more = $("labTg").value.split(/[\s,;]+/).filter(Boolean);
    busy(b, "Сохраняю…", () => save({ id: p.id, tg: [...on, ...more] }, (x) => { bg.remove(); card(x); }));
  });
  $("labTg").value = [...on].filter((x) => !known.includes(x)).join(", "); [...on].filter((x) => !known.includes(x)).forEach((x) => on.delete(x));
}

function where(p) {
  helpSheet("settings.lab");
  sheet("Где будут чаты", [
    { label: "Свой новый проект", icon: "plus", sub: "папка, документы и память — только этого профиля", run: () => link(p, "") },
    ...(D.projects.length ? [{ head: "Или в вашем проекте — файлы общие, чаты свои" }] : []),
    ...D.projects.map((x) => ({ label: x.name, icon: "folder", run: () => link(p, x.id) })),
  ]);
}

async function link(p, proj) {
  let d; try { d = await api("/api/lab/link", { id: p.id, proj, base: location.origin }); } catch (e) { return toast(e.message, 5000); }
  copyText(d.url, "Ссылка скопирована");
  const bg = sSheet("settings.lab", `Вход: ${p.name}`, `
    <p class="note">Проект «${esc(d.name)}». Ссылка для вас: она открывает ваши подписки, другим людям её не отправляйте. Действует, пока не отзовёте, — до ${d.max} устройств. В одном браузере — один профиль за раз: для второго откройте приватное окно.</p>
    <img class="focus-qr" id="labQr" alt="QR-код ссылки"><div class="inv-url" id="labUrl"></div>
    <div class="scn-opts">${sChip(false, 'data-a="copy"', "Скопировать", ic("copy"))}${sChip(false, 'data-a="tg"', "Отправить себе в Telegram", ic("send"))}${sChip(false, 'data-a="revoke"', "Отозвать", ic("x"))}</div>`, async (b) => {
    if (b.dataset.a === "copy") return copyText(d.url, "Ссылка скопирована");
    if (b.dataset.a === "tg") return busy(b, "Отправляю…", async () => { try { await api("/api/focus/send", { url: d.url }); toast("Ссылка — в вашем чате с ботом"); } catch (e) { toast(e.message, 5000); } });
    if (b.dataset.a === "revoke") { try { await api("/api/focus/revoke", { id: d.id }); bg.remove(); toast("Ссылка отозвана"); } catch (e) { toast(e.message, 5000); } }
  }, "Готово");
  bg.querySelector("#labUrl").textContent = d.url;
  const qr = bg.querySelector("#labQr");              // QR — POST: адрес с ключом не попадает в журнал прокси
  api("/api/focus/qr", { url: d.url }).then((x) => { if (x instanceof Blob) qr.src = URL.createObjectURL(x); else qr.remove(); }).catch(() => qr.remove());
}
