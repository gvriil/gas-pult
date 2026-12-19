// Действия с сообщением чата (GAS-122 PR3a, docs/MEMORY-MATRIX.md §11): «В задачу» и «В напоминание» — владельцу, где есть
// доска задач (/api/tasks/add — только владелец). Ничего не отправляется людям; задача помнит чат и разговор, откуда она.
// Прочим ролям кнопки нет: у них свои напоминания — словами агенту пространства («Напомни завтра в десять …»).

const clean = (t) => String(t || "").replace(/[#*_`>|]/g, "").replace(/\s+/g, " ").trim();
export const titleOf = (text) => {
  const line = String(text || "").split("\n").map(clean).find(Boolean) || "";
  return line.length > 120 ? line.slice(0, 117).trimEnd() + "…" : line;
};
export const taskBody = (text, s) => ({ title: titleOf(text), text: String(text || "").trim().slice(0, 2000), next: "открыть чат и разобрать сообщение",
  chat: s?.id ? String(s.id).slice(0, 20) : "", sid: s?.sid || "", chat_title: s?.title || "", by: "owner" });

async function add(body, done) {
  try { await api("/api/tasks/add", body); toast(done, 3500); } catch (e) { toast("Не вышло: " + e.message, 5000); }
}

export const remindBody = (text, s, at, mine, tz) => ({ ...taskBody(text, s), remind_at: at, ...(tz ? { tz } : {}),
  scope: mine ? "personal" : "work", next: "напомнить" });

const pad = (n) => String(n).padStart(2, "0");
const local = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;

function remindSheet(text, s) {                                // своё поле: время и «личное»; пояс — как в настройках
  const bg = document.createElement("div"); bg.className = "sheet-bg";
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>Напомнить об этом</h3>
    <p class="note" style="margin:0 16px 6px"></p>
    <div class="field" style="margin:4px 16px 0"><input id="remAt" type="datetime-local"></div>
    <label class="note" style="display:flex;gap:8px;align-items:center;margin:8px 16px 0"><input id="remMine" type="checkbox"> личное (не в рабочей сводке)</label>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="remOk">Напомнить</button></div></div>`;
  bg.querySelector(".note").textContent = titleOf(text);
  document.body.append(bg);
  const at = bg.querySelector("#remAt"), soon = new Date(Date.now() + 3600e3); soon.setMinutes(0, 0, 0);
  at.value = local(soon); at.min = local(new Date()); setTimeout(() => at.focus(), 50);
  bg.querySelector("#remOk").onclick = async () => {
    if (!at.value) return toast("Выберите день и время");
    const tz = meta?.prefs?.tz || meta?.prefs?.tz_default || Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    bg.remove();
    await add(remindBody(text, s, at.value, bg.querySelector("#remMine").checked, tz), "Напомню " + at.value.replace("T", " в "));
  };
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) bg.remove(); });
}

export function menu(anchor, text, s) {
  if (!String(text || "").trim()) return toast("В сообщении нет текста");
  popMenu(anchor, [
    { label: "В задачу", icon: "tasks", sub: "появится в «Задачах» с этим чатом", run: () => add(taskBody(text, s), "Задача добавлена — «Задачи»") },
    { label: "В напоминание…", icon: "bell", sub: "пульт напомнит в нужное время", run: () => remindSheet(text, s) }]);
}
