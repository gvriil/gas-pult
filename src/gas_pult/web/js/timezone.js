// «Часовой пояс» (владелец 19.12: «выбор часового пояса — как пользователь захочет, не привязано к региону»): у каждого
// человека свой, один код для владельца, участника и пространства. Подсказка — пояс браузера с кнопкой «Поставить»;
// поиск — по городу и стране (русские и латинские названия). Выбор хранится у человека (/api/prefs {tz}) и важнее страны
// пространства; его же использует «Напомни …» (napomni) пространства и время в чатах.

// Страны и города для поиска: [название по-русски, латиницей, пояса…]. Остальные пояса — по их коду (Europe/Paris).
const PLACES = [
  ["Россия", "Russia", "Europe/Kaliningrad", "Europe/Moscow", "Europe/Samara", "Asia/Yekaterinburg", "Asia/Omsk",
    "Asia/Novosibirsk", "Asia/Krasnoyarsk", "Asia/Irkutsk", "Asia/Yakutsk", "Asia/Vladivostok", "Asia/Magadan", "Asia/Kamchatka"],
  ["Москва Санкт-Петербург", "Moscow Saint Petersburg", "Europe/Moscow"], ["Екатеринбург", "Yekaterinburg", "Asia/Yekaterinburg"],
  ["Новосибирск", "Novosibirsk", "Asia/Novosibirsk"], ["Владивосток", "Vladivostok", "Asia/Vladivostok"],
  ["Калининград", "Kaliningrad", "Europe/Kaliningrad"], ["Самара", "Samara", "Europe/Samara"],
  ["ОАЭ Дубай Эмираты", "UAE Dubai Emirates", "Asia/Dubai"], ["Нидерланды Амстердам", "Netherlands Amsterdam", "Europe/Amsterdam"],
  ["Германия Берлин", "Germany Berlin", "Europe/Berlin"], ["Испания Мадрид", "Spain Madrid", "Europe/Madrid"],
  ["Великобритания Англия Лондон", "United Kingdom England London", "Europe/London"],
  ["США Нью-Йорк", "USA New York", "America/New_York"], ["США Чикаго", "USA Chicago", "America/Chicago"],
  ["США Денвер", "USA Denver", "America/Denver"], ["США Лос-Анджелес", "USA Los Angeles", "America/Los_Angeles"],
  ["Канада Торонто", "Canada Toronto", "America/Toronto"], ["Канада Ванкувер", "Canada Vancouver", "America/Vancouver"],
  ["Франция Париж", "France Paris", "Europe/Paris"], ["Италия Рим", "Italy Rome", "Europe/Rome"],
  ["Турция Стамбул", "Turkey Istanbul", "Europe/Istanbul"], ["Украина Киев", "Ukraine Kyiv Kiev", "Europe/Kyiv"],
  ["Беларусь Минск", "Belarus Minsk", "Europe/Minsk"], ["Казахстан Алматы Астана", "Kazakhstan Almaty Astana", "Asia/Almaty"],
  ["Узбекистан Ташкент", "Uzbekistan Tashkent", "Asia/Tashkent"], ["Грузия Тбилиси", "Georgia Tbilisi", "Asia/Tbilisi"],
  ["Армения Ереван", "Armenia Yerevan", "Asia/Yerevan"], ["Азербайджан Баку", "Azerbaijan Baku", "Asia/Baku"],
  ["Израиль Тель-Авив Иерусалим", "Israel Tel Aviv Jerusalem", "Asia/Jerusalem"], ["Таиланд Бангкок", "Thailand Bangkok", "Asia/Bangkok"],
  ["Китай Шанхай Пекин", "China Shanghai Beijing", "Asia/Shanghai"], ["Япония Токио", "Japan Tokyo", "Asia/Tokyo"],
  ["Индия Дели", "India Delhi", "Asia/Kolkata"], ["Сингапур", "Singapore", "Asia/Singapore"],
  ["Австралия Сидней", "Australia Sydney", "Australia/Sydney"], ["Бразилия Сан-Паулу", "Brazil Sao Paulo", "America/Sao_Paulo"],
  ["Мексика", "Mexico", "America/Mexico_City"], ["Египет Каир", "Egypt Cairo", "Africa/Cairo"],
  ["Польша Варшава", "Poland Warsaw", "Europe/Warsaw"], ["Чехия Прага", "Czech Prague", "Europe/Prague"],
  ["Португалия Лиссабон", "Portugal Lisbon", "Europe/Lisbon"], ["Греция Афины", "Greece Athens", "Europe/Athens"],
  ["Кипр Никосия", "Cyprus Nicosia", "Asia/Nicosia"], ["Сербия Белград", "Serbia Belgrade", "Europe/Belgrade"],
];

export const browserZone = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { return ""; } };
const allZones = () => { try { return Intl.supportedValuesOf("timeZone"); } catch (e) { return []; } };
const norm = (s) => String(s || "").toLowerCase().replace(/ё/g, "е").replace(/[_/]/g, " ");

export function nowIn(zone) {                        // «сейчас там 14:05» — чтобы человек видел, тот ли пояс
  try { return new Date().toLocaleTimeString("ru-RU", { timeZone: zone, hour: "2-digit", minute: "2-digit" }); } catch (e) { return ""; }
}
export function search(q) {                          // пояса по городу или стране; пусто — популярные
  const s = norm(q).trim();
  const known = [...new Set(PLACES.flatMap((p) => p.slice(2)))];
  if (!s) return known.slice(0, 12);
  const hit = new Set();
  for (const p of PLACES) if (norm(p[0] + " " + p[1]).includes(s)) p.slice(2).forEach((z) => hit.add(z));
  for (const z of allZones()) if (norm(z).includes(s)) hit.add(z);
  return [...hit].slice(0, 30);
}
const label = (z) => `${z.replace(/_/g, " ")} · сейчас ${nowIn(z)}`;

export function current() {                          // выбранный человеком → по стране пространства → пояс браузера
  const p = meta?.prefs || {};
  return { zone: p.tz || p.tz_default || browserZone(), own: !!p.tz };
}

async function save(zone) {
  const r = await api("/api/prefs", { tz: zone });
  meta.prefs = { ...(meta.prefs || {}), ...r };
  if (!zone) delete meta.prefs.tz;
  return r;
}

export function open() {
  document.querySelector(".tz-bg")?.remove();
  const bg = document.createElement("div"); bg.className = "sheet-bg tz-bg";
  const cur = current(), br = browserZone();
  bg.innerHTML = `<div class="sheet" role="dialog" aria-label="Часовой пояс"><h3>Часовой пояс</h3>
    <p class="hint">Сейчас: <b data-tzcur>${esc(cur.zone ? label(cur.zone) : "не выбран")}</b>${cur.own ? "" : " (по умолчанию)"}. По нему приходят напоминания и показывается время.</p>
    ${br && br !== cur.zone ? `<button class="btn quiet sm" data-tzset="${esc(br)}">${ic("globe", "s16")}Поставить из браузера: ${esc(label(br))}</button>` : ""}
    <input class="inp" type="search" data-tzq placeholder="Город или страна: Дубай, Берлин, Канада…" autocomplete="off" aria-label="Поиск часового пояса">
    <div data-tzlist></div>
    ${cur.own ? `<button class="btn ghost sm" data-tzset="">Вернуть по умолчанию</button>` : ""}
    <button class="btn ghost" data-tzclose>Закрыть</button></div>`;
  document.body.append(bg);
  const list = bg.querySelector("[data-tzlist]"), q = bg.querySelector("[data-tzq]");
  const draw = () => {
    const z = search(q.value);
    list.innerHTML = z.length ? z.map((x) => `<button class="btn quiet sm" data-tzset="${esc(x)}">${esc(label(x))}</button>`).join("") : '<p class="hint">Ничего не нашлось</p>';
  };
  draw(); q.addEventListener("input", draw);
  bg.addEventListener("click", async (e) => {
    if (e.target === bg || e.target.closest("[data-tzclose]")) return bg.remove();
    const b = e.target.closest("[data-tzset]"); if (!b) return;
    b.disabled = true;
    try { await save(b.dataset.tzset); toast(b.dataset.tzset ? "Часовой пояс: " + b.dataset.tzset.replace(/_/g, " ") : "Пояс — по умолчанию"); bg.remove(); }
    catch (err) { b.disabled = false; toast("Не вышло: " + err.message, 4500); }
  });
  q.focus();
}
