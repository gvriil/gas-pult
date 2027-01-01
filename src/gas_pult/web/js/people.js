// «Люди» (владелец и админ), карточка человека и «Команда» — вынесено из ядра index.html (лимит 770 КБ, тест
// test_ui_parts). Грузится по требованию: part("people"). Общие функции ядра (api, sheet, helpSheet, ROLE…) — глобальные.

export async function peopleSheet() {
  let d; try { d = await api("/api/people"); } catch (e) { return toast(e.message, 4000); }
  helpSheet("settings.people");
  // Список — имя, роль, когда входил (Gemini №12: «ID, страна, IP — в карточке»). Подробности — в карточке человека.
  const when = (t) => new Date(t * 1000).toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
  sheet("Команда и права", [
    ...(meta?.role === "admin" && meta?.tty ? [{ label: "Терминал отладки", icon: "term", sub: "командная строка в вашей песочнице — не на сервере владельца", run: () => part("debugterm").then((m) => m.open()) }] : []),
    { label: "Таблица людей", icon: "grid", sub: "отдельная страница /users: поиск, сортировка, ссылка на человека", run: () => part("users").then((m) => m.usersGo()) },
    ...d.people.map((p) => ({
      info: p.role === "owner",
      label: p.name || (p.username ? "@" + p.username : p.role === "owner" ? "Вы" : "Без имени"), icon: p.country?.mismatch ? "warn" : "place",
      sub: (ROLE[p.role] || p.role || "") + (p.kind === "guest" ? " · без Telegram" : "") + (p.last?.at ? " · входил " + when(p.last.at) : " · ещё не входил"),
      run: () => p.role !== "owner" && personSheet({ ...p, geoip: d.geoip, attribution: d.attribution }) })),
    ...(meta?.role === "owner" && UI?.can_team ? [{ label: "Что видят сотрудники", icon: "tasks", sub: "разделы и возможности по ролям", run: () => teamSheet() }] : []),
    { info: true, label: "Как добавить человека", icon: "plus", sub: "пусть откроет панель и нажмёт «Войти через Telegram» — бот спросит вас, кем его пустить" }]);
}
// Подробности о человеке (было в строке списка): ID, @имя, пространство, устройство, условия, страна и IP — в карточке
const personDetails = (p) => (ROLE[p.role] || p.role || "") + (p.kind === "guest" ? " · без Telegram" : "") + (p.tenant ? " · пространство " + p.tenant : "") + (p.last?.at ? " · вошёл " + new Date(p.last.at * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) + (p.last.device ? ", " + p.last.device : "") : "") + (p.username ? " · @" + p.username : "") + (p.terms && p.terms.version === meta?.terms?.version ? " · условия приняты" + (p.terms.at ? " " + new Date(p.terms.at * 1000).toLocaleDateString("ru-RU") : "") : " · условия не приняты") + countryLine(p.country, p.geoip);

// «Пользователь Linux» человека (владелец 18.12: один человек — один пользователь Linux и одно пространство): от
// кого пульт запускает его окна tmux. Владелец меняет: выбор → предпросмотр → «Сменить» → «Вернуть как было».
const linuxRow = (p, owner) => {
  const u = p.linux_user || {};
  return { ...(owner ? { run: () => linuxPick(p) } : { info: true }), icon: "term", label: "Пользователь Linux: " + (u.name || "не определён"),
    sub: (u.via === "space" ? "окна и Claude человека запускаются от него · пространство " + u.space : "как у вас: человек работает в ваших окнах") + (owner ? " · сменить" : "") };
};
const linuxWhere = (u) => (u.via === "space" ? "окна пространства " + u.space : "ваши окна");

async function linuxPick(p) {
  let d; try { d = await api("/api/people/linux?id=" + p.id); } catch (e) { return toast(e.message, 4000); }
  sheet("Пользователь Linux: " + (p.name || "ID " + p.id), [
    { info: true, icon: "lock", label: "Один человек — один пользователь Linux", sub: "его окна и Claude запускаются от выбранного пользователя, в его пространстве" },
    ...d.choices.map((c) => ({ label: c.name, icon: c.slug ? "place" : "key", on: c.name === d.current.name,
      sub: [c.title, c.people.length ? "здесь же: " + c.people.join(", ") : "", c.why].filter(Boolean).join(" · "),
      run: () => (c.name === d.current.name ? toast("Уже так") : c.why ? toast(c.why, 4000) : linuxPreview(p, c.slug)) })),
  ], "Отмена");
}

async function linuxPreview(p, slug) {
  let r; try { r = await api("/api/people/linux", { id: p.id, slug }); } catch (e) { return toast(e.message, 4000); }
  sheet((p.name || "ID " + p.id) + ": сменить пользователя Linux?", [
    { info: true, icon: "term", label: r.was.name + " → " + r.now.name, sub: "окна и Claude человека будут запускаться от " + r.now.name },
    { info: true, icon: "eye", label: "Перестанет видеть", sub: linuxWhere(r.was) + " · сессий сейчас: " + r.lose },
    { info: true, icon: "eye", label: "Увидит", sub: linuxWhere(r.now) + " · сессий сейчас: " + r.gain + (r.people.length ? " · здесь же: " + r.people.join(", ") : "") },
    { info: true, icon: "check", label: "Ничего не удаляется", sub: "окна остаются на месте, вы их видите как раньше; вернуть — в карточке, «Вернуть как было»" },
    { label: "Сменить на " + r.now.name, icon: "check", run: () => linuxApply(p, slug) },
  ], "Отмена");
}

async function linuxApply(p, slug) {
  let r; try { r = await api("/api/people/linux", { id: p.id, slug, apply: true }); } catch (e) { return toast(e.message, 4000); }
  toast("Пользователь Linux: " + r.now.name);
  const nxt = r.people?.find((x) => x.id === p.id);
  if (nxt) personSheet({ ...nxt, geoip: p.geoip, attribution: p.attribution, undo: { slug: r.was.via === "space" ? r.was.space : "", name: r.was.name } });
}

// Имя человека (владелец 18.12: «дать возможность редактировать имя пользователя»): своё поле — prompt() в Telegram на
// iPhone ненадёжен. Кого можно — проверяет сервер (/api/people/name: владелец — любого, админ — участника и
// наблюдателя); done(r) — новый список людей.
export function personRename(p, done) {
  const bg = document.createElement("div"); bg.className = "sheet-bg";
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>Имя: ${esc(p.name || p.username || "ID " + p.id)}</h3>
    <div class="field" style="margin:4px 16px 0"><input id="personName" maxlength="60" autocomplete="off" value="${esc(p.name || "")}" placeholder="Как зовут человека" aria-label="Имя человека"></div>
    <p class="note" style="margin:6px 16px 0">До 60 знаков. @имя в Telegram не меняется.</p>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="personNameOk">Сохранить</button></div></div>`;
  document.body.append(bg);
  const inp = bg.querySelector("#personName"); inp.focus(); inp.select();
  const save = async () => {
    const t = inp.value.trim().replace(/\s+/g, " ");
    if (!t) return inp.focus();
    if (t === (p.name || "")) return bg.remove();
    try { const r = await api("/api/people/name", { id: p.id, name: t }); bg.remove(); toast("Имя: " + t); done?.(r); }
    catch (e) { toast(e.message, 4000); }
  };
  bg.querySelector("#personNameOk").onclick = save;
  inp.onkeydown = (e) => { if (e.key === "Enter") save(); if (e.key === "Escape") bg.remove(); };
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) bg.remove(); });
}

// Уровень человека в пространстве (владелец 18.12): тестировщик — как было; амбассадор — ещё и меняет модель чата
export const LEVEL = { tester: "тестировщик", ambassador: "амбассадор" };
// «Поставщики» человека (владелец 18.12): что открыто в выборе модели; закрытое пульт не предложит и не запустит
export const PROV = { openrouter: "OpenRouter", claude: "Claude", gemini: "Gemini" };

export function personSheet(p) {
  const set = (role) => api("/api/people/role", { id: p.id, role }).then(() => toast("Роль: " + ROLE[role])).catch((e) => toast(e.message, 4000));
  const level = (lv) => api("/api/people/level", { id: p.id, level: lv }).then(() => toast("Уровень в пространстве: " + LEVEL[lv])).catch((e) => toast(e.message, 4000));
  const have = p.providers || Object.keys(PROV);
  const provs = (id) => {
    const on = have.includes(id), list = on ? have.filter((x) => x !== id) : [...have, id];
    api("/api/people/providers", { id: p.id, providers: list }).then((r) => {
      toast(PROV[id] + (on ? " закрыт" : " открыт"));
      const nxt = r.people?.find((x) => x.id === p.id); if (nxt) personSheet({ ...nxt, geoip: p.geoip, attribution: p.attribution });
    }).catch((e) => toast(e.message, 4000));
  };
  const until = (days) => api("/api/people/access", { id: p.id, days }).then(() => toast(days ? `Доступ продлён на ${days} дней` : "Доступ бессрочный")).catch((e) => toast(e.message, 4000));
  const owner = meta?.role === "owner";
  helpSheet("settings.person");
  if (!owner && p.role === "admin") return sheet(p.name || "ID " + p.id, [{ info: true, icon: "lock", label: "Админ", sub: "менять админа может только владелец" }]);
  const exp = p.access_until ? new Date(p.access_until * 1000).toLocaleDateString("ru-RU") : "";
  sheet(p.name || "ID " + p.id, [
    ...(owner && p.role !== "owner" ? [{ label: "Что есть и что работает", icon: "eye", sub: "доступ, модели, инструменты, устройства — с проверкой", run: () => part("personcard").then((m) => m.open(p)).catch(() => toast("Нет связи", 3000)) }] : []),
    { label: "Имя: " + (p.name || "не задано"), icon: "edit", sub: "изменить" + (p.email?.address && (owner || dev()) ? " · " + p.email.address : ""),
      run: () => personRename(p, (r) => { const nxt = r.people?.find((x) => x.id === p.id); if (nxt) personSheet({ ...nxt, geoip: p.geoip, attribution: p.attribution }); }) },
    ...(owner || dev() ? [{ info: true, icon: "place", label: "ID " + p.id, sub: personDetails(p).replace(/^[^·]*· /, "") }] : []),
    ...(owner || dev() ? [linuxRow(p, owner)] : []),
    ...(owner && p.undo ? [{ label: "Вернуть как было: " + p.undo.name, icon: "back", sub: "сменить обратно сразу", run: () => linuxApply(p, p.undo.slug) }] : []),
    ...(p.geoip && (owner || dev()) ? [{ info: true, icon: "globe", label: "Страна по IP", sub: (p.attribution || "IP Geolocation by DB-IP") + " · db-ip.com, CC BY 4.0" }] : []),
    { info: true, icon: "wait", label: exp ? (p.access_until * 1000 < Date.now() ? "Доступ закончился " : "Доступ до ") + exp : "Доступ бессрочный" },
    ...(exp ? [{ label: "Продлить на 30 дней от сегодня", icon: "plus", run: () => until(30) }, { label: "Сделать бессрочным", icon: "check", run: () => until(0) }]
      : [{ label: "Ограничить доступ: 30 дней", icon: "wait", run: () => until(30) }]),
    ...(owner && p.role === "admin" ? [{ label: "Отладчик: терминал в песочнице", icon: "term", sub: p.debug?.until * 1000 > Date.now() ? "выдан · журнал, снять" : "выдать на срок, журнал действий", run: () => part("debugterm").then((m) => m.grant(p)) }] : []),
    ...(owner ? [{
      label: "Разрешить использовать оплаченные модели",
      icon: "coin",
      on: !!p.paid_models,
      sub: p.paid_models
        ? `включено · OpenRouter / Z.ai до $${p.paid_daily_usd ?? 1}/день · личный Claude Max не передаётся`
        : "выключено · оплаченные подключения владельца недоступны",
      run: () => api("/api/people/paid-models", { id: p.id, allow: !p.paid_models }).then((r) => {
        toast(!p.paid_models ? "Оплаченные модели разрешены" : "Оплаченные модели отключены");
        const nxt = r.people.find((x) => x.id === p.id);
        if (nxt) personSheet({ ...nxt, geoip: p.geoip, attribution: p.attribution });
      }).catch((e) => toast(e.message, 4000)),
    }] : []),
    ...(p.role === "member" ? [{ label: "Что видит в пульте", icon: "tasks", sub: "разделы и возможности — экран «Команда»", run: () => teamSheet(p.id) }] : []),
    ...(p.tenant ? [{ label: "Ссылка для входа на другое устройство", icon: "phone", sub: "одноразовая, 24 часа: QR, ссылка и код", run: () => personDevice(p) }] : []),
    { label: "Участник", icon: "chat", on: p.role === "member", sub: "писать в сессии, отвечать, новые сессии — без «Выполнить» и ключей", run: () => set("member") },
    { label: "Наблюдатель", icon: "eye", on: p.role === "viewer", sub: "только смотреть", run: () => set("viewer") },
    ...(owner ? [{ info: true, icon: "chip", label: "Поставщики", sub: "что человеку открыто в выборе модели — нажмите, чтобы открыть или закрыть" },
      ...Object.entries(PROV).map(([id, title]) => ({ label: title, icon: "chip", on: have.includes(id), sub: have.includes(id) ? "открыт" : "закрыт", run: () => provs(id) }))] : []),
    ...(owner && p.tenant ? [
      { label: "Тестировщик", icon: "chat", on: (p.level || "tester") === "tester", sub: "уровень в пространстве " + p.tenant + ": чаты — с моделью, которую задали вы", run: () => level("tester") },
      { label: "Амбассадор", icon: "spark", on: p.level === "ambassador", sub: "уровень в пространстве " + p.tenant + ": ещё и меняет модель чата", run: () => level("ambassador") }] : []),
    ...(owner && p.kind !== "guest" && !p.tenant ? [{ label: "Админ", icon: "key", on: p.role === "admin", sub: "приглашает людей, меняет роли, продлевает доступ, помогает в пространствах — без ключей, денег и команд на сервере", run: () => set("admin") }] : []),
    { label: "Отключить", icon: "power", sub: "доступ прекратится сразу: вход перестанет работать на всех устройствах", run: () => confirmDanger(`Отключить ${p.name || "ID " + p.id}? Доступ к пульту прекратится сразу.`, () => api("/api/people/remove", { id: p.id }).then(() => toast("Отключён: " + (p.name || "ID " + p.id))).catch((e) => toast(e.message, 4000)), { danger: false, yes: "Отключить" }) },
  ]);
}

export async function teamSheet(uid) {
  let d; try { d = await api("/api/team"); } catch (e) { return toast(e.message, 4000); }
  const p = uid == null ? null : d.people.find((x) => x.id === uid);
  const caps = p ? (p.own_caps ?? p.ceiling) : (d.staff_caps ?? d.catalog.caps.map((c) => c.id));
  const secs = p ? (p.own_sections ?? p.sections) : d.sections;
  const name = (x) => x.name || (x.username ? "@" + x.username : "ID " + x.id);
  const save = (body) => api("/api/team", body).then(() => { toast("Сохранено"); teamSheet(uid); }).catch((e) => toast(e.message, 4000));
  const flip = (list, id) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const who = p ? { id: uid } : {};
  helpSheet("settings.team");
  sheet(p ? "Команда: " + name(p) : "Команда", [
    { info: true, icon: "lock", label: p ? (p.own_caps ? "Свои настройки — поверх общих" : "Как у всех сотрудников") : "Для всех сотрудников",
      sub: p ? "что видит этот человек; права проверяет сервер" : d.staff_caps == null ? "пока не задано — сотрудники видят всё, как раньше" : "что видят участники пульта; права проверяет сервер" },
    { head: "Разделы над чатом" },
    ...d.catalog.sections.map((x) => ({ label: x.title, on: secs.includes(x.id), run: () => save({ ...who, sections: flip(secs, x.id) }) })),
    { head: "Возможности" },
    ...d.catalog.caps.map((c) => ({ label: c.title, on: caps.includes(c.id), sub: c.ready ? (c.dev ? "инженерное" : "") : "готовится", run: () => save({ ...who, caps: flip(caps, c.id) }) })),
    ...(p ? [{ label: "Как у всех сотрудников", icon: "refresh", sub: "убрать свои настройки этого человека", run: () => save({ id: uid, reset: true }) }]
      : [{ head: "Сотрудники" }, ...d.people.map((x) => ({ label: name(x), icon: "place", sub: x.own_caps ? "свои настройки" : "как у всех", run: () => teamSheet(x.id) })),
         ...(d.people.length ? [] : [{ info: true, icon: "plus", label: "Сотрудников пока нет", sub: "участники появятся здесь — «Настройки» → «Люди»" }])]),
  ]);
}

function countryLine(c, geoip) {
  if (!c?.chosen) return " · страна не выбрана";
  const ip = !geoip ? "нет базы" : c.ip_cc || "нет данных";
  return ` · страна ${c.chosen}, номер ${c.phone ? c.phone_cc || "?" : "не подтверждён"}, IP ${ip}` + (c.mismatch ? " — признаки расходятся" : "");
}
