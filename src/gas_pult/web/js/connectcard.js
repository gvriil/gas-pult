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

export const status = (st) => ({
  on: `<small class="chip ok cn-st">${ic("check", "s16")}подключено</small>`,
  err: '<small class="chip bad cn-st">ошибка</small>',
  off: '<small class="chip cn-st">не подключено</small>',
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
