// Единый вид карточки подключения (владелец 19.12: «в один-два шага, понятно, со ссылками где взять»): статус, шаги,
// ссылка на страницу поставщика, одна главная кнопка, согласие одной строкой над ней, ошибка по-человечески.
// Один код для владельца, участника и пространства: разница только в правах (что открыто человеку).

document.head.insertAdjacentHTML("beforeend", `<style>
  .cc-st { display: flex; align-items: center; gap: 8px; margin: 0 0 8px; }
  .cc-steps { margin: 8px 0 12px; padding: 0; list-style: none; counter-reset: cc; }
  .cc-steps li { counter-increment: cc; display: flex; gap: 10px; align-items: flex-start; margin: 0 0 10px; line-height: 1.4; }
  .cc-steps li::before { content: counter(cc); flex: none; width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center;
    font-size: calc(13px * var(--fz, 1)); font-weight: 600; color: var(--text-secondary); background: var(--bg-subtle); }
  .cc-steps li > div { flex: 1; min-width: 0; }
  .cc-steps .btn { margin-top: 6px; }
  .cc-agree { margin: 12px 0; }
  .cc-adv { margin: 16px 0 4px; }
  .cc-adv > summary { cursor: pointer; padding: 10px 0; color: var(--text-secondary); }
  .cc-main { margin-top: 4px; }
  .cc-phone-row { display: flex; gap: 8px; } .cc-phone-row select { flex: none; max-width: 46%; min-height: 44px; border-radius: var(--radius-sm); border: 1px solid var(--border-subtle); background: var(--bg-surface); color: var(--text-primary); padding: 0 8px; }
  .cc-phone-row .inp { flex: 1; min-width: 0; } .cc-phone .hint[role=alert] { color: var(--status-danger); }
</style>`);

// Ошибка «по-человечески»: известные причины — понятной фразой и что делать; понятный русский текст сервера — как есть;
// строка программы или код — общей фразой (подробности остаются в журнале пульта)
const KNOWN = [
  [/\b401\b|unauthori|invalid.{0,12}(api.?)?key|incorrect.{0,12}key|неверн\w* ключ|ключ не подошёл/i, "Ключ не подошёл. Проверьте, что скопировали его целиком, без пробелов и переносов."],
  [/\b402\b|insufficient|balance|payment|баланс|недостаточно средств/i, "На счёте поставщика не хватает средств. Пополните его и повторите."],
  [/\b403\b|forbidden|region|country|страна|регион/i, "Поставщик не принимает этот ключ или недоступен из вашей страны."],
  [/\b429\b|rate.?limit|too many|лимит запросов/i, "Поставщик просит подождать. Повторите через несколько минут."],
  [/timeout|timed out|connection|network|econn|enotfound|не удалось связаться|нет связи/i, "Не получилось связаться с поставщиком. Проверьте интернет и повторите."],
];
const TECH = /Traceback|Exception|Error:|errno|\bHTTP\b|https?:\/\/|\/home\/|\.py\b|\bat \w+\.\w+\(|\{["']/i;
export function human(msg) {
  const s = String(msg || "").trim();
  for (const [re, t] of KNOWN) if (re.test(s)) return t;
  if (s && /[А-Яа-яЁё]/.test(s) && !TECH.test(s)) return s;
  return "Не получилось подключить. Повторите; если опять не выходит — напишите нам через «Отзыв».";
}

const tr = (ru, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : ru);
export const status = (st) => ({
  on: `<small class="chip ok cn-st">${ic("check", "s16")}${tr("подключено", "connected")}</small>`,
  err: `<small class="chip bad cn-st">${tr("ошибка", "error")}</small>`,
  off: `<small class="chip cn-st">${tr("не подключено", "not connected")}</small>`,
}[st] || "");

// Шаги: массив строк или {text, link: {url, label}} — ссылка настоящая (<a>), открывается на странице поставщика
export function steps(list) {
  return `<ol class="cc-steps">${list.map((s) => {
    const x = typeof s === "string" ? { text: s } : s;
    return `<li><div>${esc(x.text)}${x.link ? `<br><a class="btn ghost sm" href="${esc(x.link.url)}" target="_blank" rel="noopener">${ic("ext", "s16")}${esc(x.link.label)}</a>` : ""}</div></li>`;
  }).join("")}</ol>`;
}

// Согласие — одна строка с галочкой над главной кнопкой (текст и версия — те же, что у сервера: /api/consent). Уже
// давали — строки нет, кнопка активна. ``root`` — контейнер карточки; ``ready()`` — можно ли нажимать (поля заполнены).
export const agreeRow = (id = "ccAgree") => `<label class="cn-check cc-agree" id="${id}Row" hidden><input type="checkbox" id="${id}"><span id="${id}T"></span></label>`;
export async function wireAgree(what, btn, { id = "ccAgree", ready = () => true } = {}) {
  const row = document.getElementById(id + "Row"), box = document.getElementById(id);
  const conn = await part("connections");
  let line; try { line = await conn.consentLine(); } catch (e) { return { ok: () => false }; }
  const given = line.given.includes(what);
  if (!given && row) { row.hidden = false; document.getElementById(id + "T").textContent = line.check; }
  const sync = () => { btn.disabled = !(ready() && (given || box?.checked)); };
  box?.addEventListener("change", sync); sync();
  return { sync, given, ok: () => given || !!box?.checked };
}

// ---------- номер телефона: «+» и код страны подставляются сами, маска, проверка на лету ----------
// Код страны — по региону устройства (язык и часовой пояс) или выбором из списка; ошибка — сразу под полем.
export const COUNTRIES = [["RU", "Россия", "7"], ["KZ", "Казахстан", "7"], ["BY", "Беларусь", "375"], ["UA", "Украина", "380"],
  ["UZ", "Узбекистан", "998"], ["KG", "Киргизия", "996"], ["AM", "Армения", "374"], ["AZ", "Азербайджан", "994"], ["GE", "Грузия", "995"],
  ["MD", "Молдова", "373"], ["TJ", "Таджикистан", "992"], ["TR", "Турция", "90"], ["AE", "ОАЭ", "971"], ["IL", "Израиль", "972"],
  ["DE", "Германия", "49"], ["FR", "Франция", "33"], ["ES", "Испания", "34"], ["IT", "Италия", "39"], ["GB", "Великобритания", "44"],
  ["PL", "Польша", "48"], ["NL", "Нидерланды", "31"], ["US", "США и Канада", "1"], ["BR", "Бразилия", "55"], ["IN", "Индия", "91"],
  ["CN", "Китай", "86"], ["TH", "Таиланд", "66"], ["CY", "Кипр", "357"], ["RS", "Сербия", "381"], ["ME", "Черногория", "382"]];
const TZ = { "Europe/Moscow": "RU", "Asia/Yekaterinburg": "RU", "Asia/Novosibirsk": "RU", "Asia/Vladivostok": "RU", "Europe/Kaliningrad": "RU", "Europe/Samara": "RU",
  "Asia/Almaty": "KZ", "Europe/Minsk": "BY", "Europe/Kiev": "UA", "Europe/Kyiv": "UA", "Asia/Tashkent": "UZ", "Asia/Yerevan": "AM", "Asia/Tbilisi": "GE",
  "Europe/Istanbul": "TR", "Asia/Dubai": "AE", "Europe/Berlin": "DE", "Europe/Madrid": "ES", "Europe/Paris": "FR", "Europe/London": "GB", "America/New_York": "US", "America/Sao_Paulo": "BR" };
export function deviceRegion() {
  const lang = (navigator.languages?.[0] || navigator.language || "").split("-")[1]?.toUpperCase();
  if (lang && COUNTRIES.some((c) => c[0] === lang)) return lang;
  try { const z = TZ[Intl.DateTimeFormat().resolvedOptions().timeZone]; if (z) return z; } catch (e) { /* без часового пояса */ }
  return "RU";
}
const dial = (code) => (COUNTRIES.find((c) => c[0] === code) || COUNTRIES[0])[2];
function pretty(digits, cc) {            // «+7 999 123-45-67» для +7, для остальных — группами по 3
  const rest = digits.slice(cc.length);
  if (cc === "7") return "+7" + (rest ? " " + rest.slice(0, 3) : "") + (rest.length > 3 ? " " + rest.slice(3, 6) : "") + (rest.length > 6 ? "-" + rest.slice(6, 8) : "") + (rest.length > 8 ? "-" + rest.slice(8, 10) : "") + (rest.length > 10 ? rest.slice(10) : "");
  return "+" + cc + rest.replace(/(\d{3})(?=\d)/g, "$1 ").replace(/^/, rest ? " " : "");
}
export function phoneField(id, label = "Номер телефона") {
  const reg = deviceRegion();
  return `<div class="field cc-phone"><label for="${id}">${label}</label>
    <div class="cc-phone-row"><select id="${id}Cc" aria-label="Страна">${COUNTRIES.map((c) => `<option value="${c[0]}"${c[0] === reg ? " selected" : ""}>${esc(c[1])} +${c[2]}</option>`).join("")}</select>
    <div class="inp"><input id="${id}" type="tel" inputmode="tel" autocomplete="tel" autocapitalize="off" spellcheck="false" placeholder="+${dial(reg)} …"></div></div>
    <div class="hint" id="${id}Err" role="alert" hidden></div></div>`;
}
// Подключает маску и проверку; ``get()`` — номер вида +79991234567 (пусто, пока не номер), ``valid()`` — можно отправлять.
export function wirePhone(id, onChange = () => {}) {
  const inp = document.getElementById(id), sel = document.getElementById(id + "Cc"), err = document.getElementById(id + "Err");
  let touched = false;
  const check = (d, cc) => {
    if (d.length <= cc.length) return "Введите номер";
    if (cc === "7" && d.length !== 11) return d.length < 11 ? `Не хватает цифр: нужно 10 после +7 (сейчас ${d.length - 1})` : "Лишние цифры: после +7 нужно 10";
    if (d.length < 8) return "Номер слишком короткий — вместе с кодом страны";
    if (d.length > 15) return "Номер слишком длинный — не больше 15 цифр";
    return "";
  };
  const state = () => { const d = inp.value.replace(/\D/g, ""); const cc = d.startsWith(dial(sel.value)) ? dial(sel.value) : (COUNTRIES.find((c) => d.startsWith(c[2])) || [0, 0, dial(sel.value)])[2]; return { d, cc, msg: check(d, cc) }; };
  const apply = () => {
    let d = inp.value.replace(/\D/g, "");
    const cc0 = dial(sel.value);
    if (sel.value === "RU" && d.startsWith("8")) d = "7" + d.slice(1);               // 8 999… → +7 999…
    if (d && !d.startsWith(cc0) && d.length <= 10 && !COUNTRIES.some((c) => c[2] !== cc0 && d.startsWith(c[2]) && d.length > 10)) d = cc0 + d;    // без кода — подставляем код региона
    const other = COUNTRIES.find((c) => d.startsWith(c[2]) && c[2] !== cc0 && d.length > 10);
    if (other) sel.value = other[0];
    const cc = d.startsWith(dial(sel.value)) ? dial(sel.value) : cc0;
    inp.value = d ? pretty(d.slice(0, 15), cc) : "";
    const m = state().msg;
    err.hidden = !(touched && m && d); err.textContent = m; inp.setAttribute("aria-invalid", touched && m && d ? "true" : "false");
    onChange();
  };
  inp.addEventListener("input", apply);
  inp.addEventListener("blur", () => { touched = true; apply(); });
  inp.addEventListener("focus", () => { if (!inp.value) { inp.value = "+" + dial(sel.value) + " "; } });
  sel.addEventListener("change", () => { const d = inp.value.replace(/\D/g, ""); inp.value = "+" + dial(sel.value) + " "; if (d.length > 10) inp.value = d; apply(); inp.focus(); });
  return { get: () => (state().msg ? "" : "+" + state().d), valid: () => !state().msg, clear: () => { inp.value = ""; } };
}
