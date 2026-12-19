// «Удалить» чат или проект в пространстве (T188): одно подтверждение (окно confirmDanger — то же, что у владельца) и
// сразу в корзину на 30 дней; ничего не стирается навсегда. Чат — только его переписка уходит в корзину чатов, проект и
// файлы остаются; проект — папка со всеми чатами и файлами в корзину проектов. Вернуть — плашкой «Отменить» сразу или
// позже в «Закрытые и корзина». Часть, а не ядро (из index.html).

const slugOf = (p) => (String(p?.id || "").startsWith("s:") ? p.id.split(":")[1] : p?.space || meta?.space_slug || "");

async function run(body, label, restore, after) {
  let d;
  // чат — единый адрес «Удалить чат» (0015: сам находит, где чат); проект пространства пока своим адресом
  const one = body.kind === "chat";
  const payload = one ? { w: body.w || "", id: body.folder ? `s:${body.space}:${body.folder}` : "", sid: body.sid || "" } : body;
  try { d = await api(one ? "/api/chat/delete" : "/api/space/trash", ssBody(body.space, payload)); }
  catch (e) { return toast(T("sd.fail", { e: e.message }), 6000); }
  await refresh(); after?.(d);
  if (!d.id) return toast(T("sd.empty", { n: label }), 3500);      // разговора ещё не было — чат просто закрыт, возвращать нечего
  undoBar(T("sd.done", { n: label, d: d.keep_days || 30 }), async () => {
    try { await api(restore.url, ssBody(body.space, { id: d.id })); await refresh(); toast(T("sd.back", { n: label }), 3500); }
    catch (e) { toast(T("sd.noback", { e: e.message }), 6000); }
  }, () => {}, 9000);
}

export function chat(s) {                                  // s — окно (сессия) пространства
  const name = s.title || s.name || "";
  confirmDanger(T("sd.chat.q", { n: name }) + "\n" + T("sd.chat.note") + (s.status === "busy" ? "\n" + T("sd.busy") : ""), () => {
    if (s.id === current && view === "session") back();
    run({ kind: "chat", w: s.id, space: s.space }, name, { url: "/api/chat/restore" });
  }, { yes: T("sd.yes"), no: T("sd.no") });
}

export function finished(p, c) {                           // завершённый чат проекта пространства
  confirmDanger(T("sd.chat.q", { n: c.title || "" }) + "\n" + T("sd.chat.note"), () => {
    const [, space, folder] = String(p.id).split(":");
    run({ kind: "chat", folder, sid: c.sid, space }, c.title || "", { url: "/api/chat/restore" }, () => { projDone = null; });
  }, { yes: T("sd.yes"), no: T("sd.no") });
}

export function project(p) {                               // p — проект пространства {id: "s:<пр-во>:<папка>", name, chats}
  const [, space, folder] = String(p.id).split(":");
  confirmDanger(T("sd.proj.q", { n: p.name || folder, c: p.chats || 0 }) + "\n" + T("sd.proj.note"), () => {
    run({ kind: "project", folder, space: slugOf(p) || space }, p.name || folder, { url: "/api/space/restore" }, () => {
      if (proj === p.id) closeProject(); projData = null;
    });
  }, { yes: T("sd.yes"), no: T("sd.no") });
}
