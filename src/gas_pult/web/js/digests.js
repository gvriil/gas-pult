// «Черновики» во «Входящих»: что нашёл фоновый разбор (digests.py) — обещания без задачи, итоги чатов, отчёт.
// Разбор только предлагает: задача появляется, черновик закрывается — когда человек нажал. Никому ничего не уходит.

const css = document.createElement("style");
css.textContent = `
.dg-c { padding: 10px 12px; margin: 0 0 8px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-surface); overflow-wrap: anywhere; }
.dg-c > b { display: block; font-weight: 600; } .dg-c small { color: var(--text-secondary); }
.dg-c ul { margin: 6px 0 0; padding: 0 0 0 18px; } .dg-c li { margin: 0 0 6px; }
.dg-c summary { min-height: 44px; display: flex; align-items: center; color: var(--accent-primary); cursor: pointer; }
.dg-c blockquote { margin: 0 0 6px; padding: 0 0 0 10px; border-left: 3px solid var(--border-subtle); color: var(--text-secondary); }
.dg-a { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0 0; } .dg-h { margin: 14px 0 6px; font-weight: 600; }
.dg-top { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; margin: 0 0 8px; }
`;
document.head.append(css);

const tr = (ru, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : ru);
const when = (ts) => (ts ? new Date(ts * 1000).toLocaleString(tr("ru-RU", "en-GB"), { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "");
const day = (d) => String(d || "").split("-").reverse().slice(0, 2).join(".");
const LABEL = { asked: ["Просили", "Asked"], ended: ["Чем закончилось", "Outcome"], done: ["Сделано", "Done"],
  promise: ["Обещание", "Promise"], order: ["Поручение", "Assignment"], overdue: ["Просрочено", "Overdue"] };
const label = (x) => tr(...(LABEL[x] || [x, x]));

// Откуда взято: чат или файл, время или строка
const place = (r) => (r.file ? `${r.file}, ${tr("строка", "line")} ${r.line}` : r.task ? tr("список задач", "task list")
  : `${tr("чат", "chat")} ${String(r.project || "").split("-").filter(Boolean).pop() || ""}, ${when(r.ts)}`);
const source = (x) => `<li>${esc(label(x.label))}: ${esc(place(x.ref || {}))}${x.ref?.quote ? `<blockquote>${esc(x.ref.quote)}</blockquote>` : ""}</li>`;

function card(d, tasks) {
  const p = d.kind === "promise";
  const about = p ? [label(d.what), d.who, d.due && `${tr("срок", "due")} ${day(d.due)}`, !d.tasks_checked && tr("задачи не проверены", "tasks not checked")]
    : d.kind === "chat" ? [tr("Итог чата", "Chat summary"), `${tr("сообщений", "messages")}: ${d.said}`]
      : [tr("Отчёт", "Report"), !d.tasks_checked && tr("задачи не проверены", "tasks not checked")];
  const body = p ? "" : `<ul>${d.items.map((x) => `<li><small>${esc(label(x.label))}</small><br>${esc(x.text)}</li>`).join("")}</ul>${d.more ? `<small>${tr("Ещё просьб", "More requests")}: ${d.more}</small>` : ""}`;
  const main = p && tasks ? `<button type="button" class="btn cc-main sm" data-dg="task">${tr("В задачи", "To tasks")}</button>`
    : `<button type="button" class="btn cc-main sm" data-dg="accept">${ic("check")}${tr("Принять", "Accept")}</button>`;
  return `<div class="dg-c" data-id="${esc(d.id)}"><b>${esc(d.title)}</b><small>${esc(about.filter(Boolean).join(" · "))}</small>${body}
    <details><summary>${tr("Откуда это", "Source")}</summary><ul>${d.items.map(source).join("")}</ul></details>
    <div class="dg-a">${main}${p ? "" : `<button type="button" class="btn ghost sm" data-dg="copy">${tr("Скопировать", "Copy")}</button>`}<button type="button" class="btn ghost sm" data-dg="dismiss">${tr("Не нужно", "Dismiss")}</button></div></div>`;
}
const plain = (d) => [d.title, ...d.items.map((x) => `— ${label(x.label)}: ${x.text}`)].join("\n");

export function mount(box, data, { human, changed }) {
  if (!box) return;
  if (!data) { box.innerHTML = `<div class="ib-empty">${tr("Загружаю…", "Loading…")}</div>`; return; }
  const reload = async () => changed(await api("/api/digests"));
  const fail = (e) => toast(human(e.message), 5000);
  const group = (kind, title) => { const xs = data.items.filter((d) => d.kind === kind); return xs.length ? `<div class="dg-h">${title} · ${xs.length}</div>${xs.map((d) => card(d, data.tasks)).join("")}` : ""; };
  const about = tr("Лагода сама просматривает ваши новые чаты и заметки и предлагает: итог чата, обещания без задачи, отчёт за неделю. Это только черновики: никому ничего не уходит, файлы не меняются.",
    "Lagoda looks through your new chats and notes and suggests chat summaries, promises without a task and a weekly report. Drafts only: nothing is sent, files stay unchanged.");
  box.innerHTML = (data.on
    ? `<div class="dg-top"><small class="note" style="margin:0">${data.running ? tr("Разбираю…", "Working…") : data.at ? `${tr("Разобрано", "Checked")} ${when(data.at)}` : tr("Первый разбор скоро закончится", "The first pass will finish soon")}</small>
      <span><button type="button" class="btn ghost sm" data-dgrun>${tr("Разобрать сейчас", "Check now")}</button> <button type="button" class="btn ghost sm" data-dgoff>${tr("Выключить", "Turn off")}</button></span></div>`
    : `<div class="ib-empty">${about}<br><button type="button" class="btn cc-main" data-dgon style="margin-top:10px">${tr("Включить", "Turn on")}</button></div>`)
    + group("promise", tr("Обещания без задачи", "Promises without a task")) + group("chat", tr("Итоги чатов", "Chat summaries")) + group("report", tr("Отчёты", "Reports"))
    + (data.on && !data.items.length ? `<div class="ib-empty">${tr("Черновиков нет. Итог появится, когда чат затихнет на 20 минут.", "No drafts. A summary appears once a chat has been quiet for 20 minutes.")}</div>` : "")
    + (data.recent.length ? `<details class="dg-c"><summary>${tr("Рассмотренные", "Reviewed")} · ${data.recent.length}</summary>${data.recent.map((d) => `<div data-id="${esc(d.id)}" style="margin:0 0 8px">${esc(d.title)} <small>${d.state === "accepted" ? tr("принято", "accepted") : tr("не нужно", "dismissed")}</small> <button type="button" class="btn ghost sm" data-dg="restore">${tr("Вернуть", "Restore")}</button></div>`).join("")}</details>` : "");

  box.onclick = (e) => {
    const on = e.target.closest("[data-dgon]"), off = e.target.closest("[data-dgoff]"), now = e.target.closest("[data-dgrun]");
    if (on || off) return busy(on || off, "…", async () => { try { changed(await api("/api/digests/prefs", { on: !!on })); } catch (err) { fail(err); } });
    if (now) return busy(now, "…", async () => { try { await api("/api/digests/run", {}); toast(tr("Разбираю. Черновики появятся здесь", "Working. Drafts will appear here"), 3000); setTimeout(() => reload().catch(() => {}), 4000); } catch (err) { fail(err); } });
    const b = e.target.closest("[data-dg]"); if (!b) return;
    const id = b.closest("[data-id]").dataset.id, what = b.dataset.dg;
    if (what === "copy") return navigator.clipboard.writeText(plain(data.items.find((d) => d.id === id))).then(() => toast(tr("Скопировано", "Copied"), 2000)).catch(() => toast(tr("Не скопировалось", "Could not copy"), 3000));
    return busy(b, "…", async () => {
      try {
        const r = await api("/api/digests/act", { id, act: what });
        if (r.task) toast(tr("Задача создана — она в «Задачах»", "Task created — see Tasks"), 4000);
        else if (what !== "restore") toast(tr("Убрано в «Рассмотренные»", "Moved to Reviewed"), 3000);
        await reload();
      } catch (err) { fail(err); }
    });
  };
}
