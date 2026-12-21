// Действия с сообщением чата (GAS-122 PR3a/3b, docs/MEMORY-MATRIX.md §11): одна кнопка у всех, разница — куда она пишет
// (0015). Владелец: «В задачу» (/api/tasks/add) и «В напоминание» (та же доска). Человек в пространстве: «В напоминание»
// (/api/space/remind → его napomni, пояс из его настроек); доски задач у него нет — пункта «В задачу» тоже нет.
// Наблюдателю и гостю ссылки кнопки нет. Ничего не отправляется людям; задача помнит чат и разговор, откуда она.

const clean = (t) => String(t || "").replace(/[#*_`>|]/g, "").replace(/\s+/g, " ").trim();
export const titleOf = (text) => {
  const line = String(text || "").split("\n").map(clean).find(Boolean) || "";
  return line.length > 120 ? line.slice(0, 117).trimEnd() + "…" : line;
};
const tr = (ru, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : ru);
export const taskBody = (text, s) => ({ title: titleOf(text), text: String(text || "").trim().slice(0, 2000), next: "открыть чат и разобрать сообщение",
  chat: s?.id ? String(s.id).slice(0, 20) : "", sid: s?.sid || "", chat_title: s?.title || "", by: "owner" });

async function send(path, body, done) {
  try { await api(path, body); toast(done, 3500); } catch (e) { toast(tr("Не вышло: ", "Failed: ") + e.message, 5000); }
}
const add = (body, done) => send("/api/tasks/add", body, done);

export const remindBody = (text, s, at, mine, tz) => ({ ...taskBody(text, s), remind_at: at, ...(tz ? { tz } : {}),
  scope: mine ? "personal" : "work", next: "напомнить" });

export const spaceRemindBody = (text, at, mine, tz) => ({ text: titleOf(text), at: at.replace("T", " "), personal: !!mine, ...(tz ? { tz } : {}) });
export const hasBoard = () => meta?.role === "owner" && !meta?.space;     // доска задач — у владельца

const pad = (n) => String(n).padStart(2, "0");
// «ГГГГ-ММ-ДДTЧЧ:ММ» в поясе человека (prefs.tz → пояс пространства), а не телефона: иначе поле «когда» стартует с чужого часа
export function local(d, tz = (typeof effTz === "function" ? effTz() : "")) {
  if (tz) {
    try { return d.toLocaleString("sv-SE", { timeZone: tz, hour12: false }).slice(0, 16).replace(" ", "T"); } catch (e) { /* неизвестный пояс — по часам телефона */ }
  }
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
export const zoneOf = () => (typeof effTz === "function" ? effTz() : "") || Intl.DateTimeFormat().resolvedOptions().timeZone || "";

function remindSheet(text, s) {                                // своё поле: время и «личное»; пояс — как в настройках
  const bg = document.createElement("div"); bg.className = "sheet-bg";
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>${tr("Напомнить об этом", "Remind me about this")}</h3>
    <p class="note" style="margin:0 16px 6px"></p>
    <div class="field" style="margin:4px 16px 0"><input id="remAt" type="datetime-local"></div>
    <label class="note" style="display:flex;gap:8px;align-items:center;margin:8px 16px 0"><input id="remMine" type="checkbox"> ${tr("личное (не в рабочей сводке)", "personal (not in the work summary)")}</label>
    <div class="row2"><button class="btn ghost" data-close>${tr("Отмена", "Cancel")}</button><button class="btn" id="remOk">${tr("Напомнить", "Remind")}</button></div></div>`;
  bg.querySelector(".note").textContent = titleOf(text) + tr(" · пояс: ", " · time zone: ") + zoneOf().replace(/_/g, " ");
  document.body.append(bg);
  const at = bg.querySelector("#remAt"), soon = new Date(Date.now() + 3600e3); soon.setMinutes(0, 0, 0);
  at.value = local(soon); at.min = local(new Date()); setTimeout(() => at.focus(), 50);
  bg.querySelector("#remOk").onclick = async () => {
    if (!at.value) return toast(tr("Выберите день и время", "Choose a day and time"));
    const tz = zoneOf();
    bg.remove();
    const mine = bg.querySelector("#remMine").checked, done = tr("Напомню ", "I will remind you ") + at.value.replace("T", " в ");
    if (hasBoard()) await add(remindBody(text, s, at.value, mine, tz), done);
    else await send("/api/space/remind", spaceRemindBody(text, at.value, mine, tz), done);
  };
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) bg.remove(); });
}

export function menu(anchor, text, s) {
  if (!String(text || "").trim()) return toast(tr("В сообщении нет текста", "The message has no text"));
  popMenu(anchor, [
    ...(hasBoard() ? [{ label: tr("В задачу", "To a task"), icon: "tasks", sub: tr("появится в «Задачах» с этим чатом", "will appear in Tasks with this chat"), run: () => add(taskBody(text, s), tr("Задача добавлена — «Задачи»", "Task added — see Tasks")) }] : []),
    { label: tr("В напоминание…", "To a reminder…"), icon: "bell", sub: tr("пульт напомнит в нужное время", "the panel will remind you on time"), run: () => remindSheet(text, s) }]);
}

// «Ответить на это» (GAS-122 PR3e): цитата сообщения — в поле ввода, курсор под ней. Ничего не отправляется: человек
// дописывает и шлёт сам. Цитата — «> строка» (markdown, агент её понимает); длинное режем, секреты не трогаем — это
// текст самого чата. Уже набранное остаётся выше цитаты.
export const QUOTE_MAX = 600;
export const quoteOf = (text) => {
  const t = String(text || "").replace(/\r/g, "").trim();
  if (!t) return "";
  const cut = t.length > QUOTE_MAX ? t.slice(0, QUOTE_MAX).trimEnd() + "…" : t;
  return cut.split("\n").map((l) => (l.trim() ? "> " + l : ">")).join("\n");
};
export const withQuote = (current, text) => {
  const q = quoteOf(text);
  if (!q) return current;
  const head = String(current || "").replace(/\s+$/, "");
  return (head ? head + "\n\n" : "") + q + "\n\n";
};
export function reply(field, text) {
  if (!field) return;
  const v = withQuote(field.value, text);
  if (v === field.value) return toast(tr("В сообщении нет текста", "The message has no text"));
  field.value = v; if (typeof grow === "function") grow(); field.focus();
  field.setSelectionRange?.(v.length, v.length);
}

// Закрепление сообщения (GAS-122 PR3f, msgpin.py): ключ у сервера — роль, текст и минута; панель только шлёт эти три поля.
// Список «Закреплённое» — в меню чата; «Перейти» находит сообщение среди загруженных (точное совпадение, иначе тот же
// текст и роль, ближайшее по времени — время сдвигается при смене модели). Не нашли (оно выше загруженного) — показываем текст.
export const norm = (t) => String(t || "").split(/\s+/).filter(Boolean).join(" ");
export const minute = (ts) => (String(ts || "").match(/\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}/) || [""])[0].replace("T", " ");
const epoch = (ts) => { const m = minute(ts); return m ? Date.parse(m.replace(" ", "T") + ":00Z") : 0; };
export function nearest(pin, items) {
  const same = (items || []).filter((m) => m.role === pin.role && norm(m.text).slice(0, 300) === pin.text);
  const exact = same.find((m) => minute(m.ts) === pin.ts);
  if (exact || !same.length) return exact || null;
  const want = epoch(pin.ts);
  return want ? same.reduce((a, b) => (Math.abs(epoch(b.ts) - want) < Math.abs(epoch(a.ts) - want) ? b : a)) : same[0];
}
export const pinBody = (m, w) => ({ w, role: m.role, text: m.text, ts: m.ts });
export const roleName = (r) => (r === "user" ? "ваше сообщение" : "ответ агента");

export async function togglePin(m, w) {
  try {
    const d = await api("/api/chat/pin", pinBody(m, w));
    toast(d.pinned ? "Закреплено — «⋯» → «Закреплённые сообщения»" : "Откреплено", 3500);
    return d.pinned;
  } catch (e) { toast("Не вышло: " + e.message, 5000); return null; }
}

export async function pins(s, items, scroll) {
  let d;
  try { d = await api("/api/chat/pins?w=" + encodeURIComponent(s.id)); } catch (e) { return toast("Не вышло: " + e.message, 4500); }
  if (!d.pins?.length) return sheet("Закреплённые сообщения", [{ info: true, icon: "pin", label: "Пока ничего", sub: "у сообщения — кнопка «Закрепить»" }]);
  sheet("Закреплённые сообщения", [...d.pins].reverse().map((p) => ({ icon: "pin", label: p.text, sub: roleName(p.role) + (p.ts ? " · " + p.ts : ""),
    run: () => sheet("Закреплённое", [{ info: true, icon: "chat", label: p.text, sub: roleName(p.role) },
      { label: "Перейти к сообщению", icon: "chevron", run: () => { const m = nearest(p, items()); if (m) scroll(m); else toast("Сообщение выше загруженной части — прокрутите переписку вверх", 4500); } },
      { label: "Открепить", icon: "x", danger: true, run: async () => { await togglePin({ role: p.role, text: p.text, ts: p.ts }, s.id); pins(s, items, scroll); } }]) })));
}
