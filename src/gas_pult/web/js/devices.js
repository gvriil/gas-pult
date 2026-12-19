// «Сеансы» — активные входы человека (владелец 19.12, как в Telegram и Google): где вошёл, когда впервые и в последний раз,
// «завершить» один или все, кроме этого. Данные — GET /api/devices (свои; чужие — ?uid=, владельцу и админу): устройство
// «iPhone · Safari» из User-Agent, место — «IP скрыт» (адрес не храним), токенов нет — только хэш-идентификатор.
// Ключи входа — отдельная группа (это не сеансы): удаляются окном подтверждения через /api/passkeys/remove.

const MON = ["янв.", "февр.", "марта", "апр.", "мая", "июня", "июля", "авг.", "сент.", "окт.", "нояб.", "дек."];
const day = (t) => { if (!t) return ""; const d = new Date(t * 1000); return `${d.getDate()} ${MON[d.getMonth()]}${d.getFullYear() === new Date().getFullYear() ? "" : " " + d.getFullYear()}`; };
const hhmm = (t) => new Date(t * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
export const when = (t, now = Date.now() / 1000) => !t ? "—" : now - t < 120 ? "только что" : now - t < 86400 ? "сегодня в " + hhmm(t) : `${day(t)} в ${hhmm(t)}`;

export function rows(d, who = "") {
  const mine = !who;
  const sess = (d.sessions || []).map((s) => s.current
    ? { info: true, icon: "phone", label: `Это устройство · ${s.device}`, sub: `первый вход ${when(s.first)} · сейчас на связи · ${s.place || "IP скрыт"}` }
    : { icon: "phone", label: s.device, sub: `первый вход ${when(s.first)} · последний раз ${when(s.last)} · ${s.place || "IP скрыт"} — нажмите, чтобы завершить`,
        run: () => confirmDanger(`Завершить сеанс «${s.device}»${who ? " у " + who : ""}? Там придётся войти заново.`, () => end(s.id, who)) });
  const others = (d.sessions || []).filter((s) => !s.current).length;
  const keys = d.keys || [];
  return [
    { head: mine ? "Где вы вошли" : "Где вошёл " + who },
    ...(sess.length ? sess : [{ info: true, icon: "lock", label: "Входов из браузера нет", sub: mine ? "панель открыта из Telegram или по ссылке" : "человек сейчас не вошёл из браузера" }]),
    ...(d.apps || []).map((a) => ({ info: true, icon: "chat", label: a.name, sub: "вход подписан Telegram — завершать нечего" })),
    ...(others ? [{ sep: true }, { label: mine ? "Завершить все, кроме этого" : "Завершить все сеансы", icon: "trash", danger: true,
      run: () => confirmDanger(mine ? `Завершить ещё ${others} ${others === 1 ? "сеанс" : "сеанса(ов)"}? Здесь вы останетесь.` : `Завершить все сеансы (${others}) у ${who}?`, () => endOthers(who)) }] : []),
    ...(keys.length ? [{ sep: true }, { head: "Ключи входа" }, ...keys.map((k) => ({ icon: "key", label: k.name,
      sub: `добавлен ${day(k.created)}` + (k.last_used ? ` · вход ${day(k.last_used)}` : " · ещё не входили") + (mine ? " — нажмите, чтобы удалить" : ""),
      run: mine ? () => confirmDanger(`Удалить ключ «${k.name}»? Войти с ним больше не получится.`, () => api("/api/passkeys/remove", { id: k.id }).then(() => { toast("Ключ удалён"); open(); }).catch((e) => toast(e.message, 4000))) : undefined, info: !mine }))] : []),
  ];
}

let cur = { uid: null, name: "" };
const q = (uid) => (uid ? "?uid=" + encodeURIComponent(uid) : "");
async function end(id, who) {
  try { await api("/api/devices/end", { id, ...(cur.uid ? { uid: cur.uid } : {}) }); toast("Сеанс завершён"); } catch (e) { toast(e.message, 4000); }
  open(cur);
}
async function endOthers() {
  try { const r = await api("/api/devices/end-others", cur.uid ? { uid: cur.uid } : {}); toast(`Завершено: ${r.ended}`); } catch (e) { toast(e.message, 4000); }
  open(cur);
}

// open() — свои сеансы («Настройки → Сеансы»); open({uid, name}) — сеансы человека (владелец и админ: «Пользователи»)
export async function open(who = {}) {
  cur = { uid: who.uid || null, name: who.name || "" };
  let d; try { d = await api("/api/devices" + q(cur.uid)); } catch (e) { return toast(e.message, 4000); }
  helpSheet("settings.devices");
  sheet(cur.uid ? "Сеансы: " + (cur.name || "человек") : "Сеансы", rows(d, cur.uid ? (cur.name || "человека") : ""), "Закрыть", "devices");
}

// Устройства ссылки (на пространство, проект, чат): «Отозвать устройство» — ссылка остаётся, это устройство теряет доступ.
export function linkRows(d, name, drop) {
  const items = (d.devices || []).map((v) => ({ icon: "phone", label: v.device,
    sub: `первый раз ${when(v.first)} · последний раз ${when(v.last)} · IP скрыт — нажмите, чтобы отозвать`,
    run: () => confirmDanger(`Отозвать устройство «${v.device}»? Ссылка «${name}» останется, но с этого устройства работать перестанет.`, () => drop(v.id)) }));
  return [{ head: "Где открыта ссылка" },
    ...(items.length ? items : [{ info: true, icon: "lock", label: "Ни одного устройства", sub: "ссылку ещё не открывали или все устройства отозваны" }])];
}

export async function link(x) {
  const drop = async (dev) => {
    try { await api("/api/focus/device/drop", { id: x.id, dev }); toast("Устройство отозвано"); } catch (e) { toast(e.message, 4000); }
    link(x);
  };
  let d; try { d = await api("/api/focus/devices?id=" + encodeURIComponent(x.id)); } catch (e) { return toast(e.message, 4000); }
  sheet("Устройства: " + (x.name || "ссылка"), linkRows(d, x.name || "ссылка", drop), "Закрыть", "devices.link");
}
