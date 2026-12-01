// «Админ-отладчик» (владелец 01.12): терминал админа — вкладки в песочнице-пространстве, не на сервере владельца.
// open() — вкладки админа; grant(p) — выдача, снятие и журнал у владельца (карточка человека). Грузится по требованию:
// part("debugterm"). Права проверяет сервер (access.DEBUG_PATHS, H.debug_slug); здесь — только вид.
const when = (t) => new Date(t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const WHAT = { debug_on: "выдан отладчик", debug_off: "снят отладчик", shell_new: "новая вкладка", shell_end: "вкладка закрыта",
  "tty/type": "ввод", "tty/key": "клавиша", "tty/size": "размер окна" };

export async function open() {
  let d; try { d = await api("/api/debug/shells"); } catch (e) { return toast(e.message, 4500); }
  const go = (id) => ttyOpen(id);
  sheet("Терминал отладки", [
    { info: true, icon: "lock", label: "Песочница «" + d.space + "»", sub: "отдельный пользователь Linux: сервер владельца, ключи и Диск отсюда не видны. Действия пишутся в журнал." },
    ...d.tabs.map((t) => ({ label: t.name, icon: "term", sub: "открыть", run: () => go(t.id),
      hold: () => confirmDanger("Закрыть вкладку «" + t.name + "»?", () => api("/api/debug/shell/end", { id: t.id }).then(open).catch((e) => toast(e.message, 4000))) })),
    { label: "Новая вкладка", icon: "plus", sub: "обычная командная строка в песочнице",
      run: () => api("/api/debug/shell/new", {}).then((r) => go(r.id)).catch((e) => toast(e.message, 4500)) }]);
}

export async function grant(p) {
  let d; try { d = await api("/api/people/debug/log?n=40&id=" + encodeURIComponent(p.id)); } catch (e) { return toast(e.message, 4500); }
  const live = p.debug && p.debug.until * 1000 > Date.now() ? p.debug : null;
  const give = (slug) => sheet("Срок отладчика", [1, 7, 30].map((days) => ({ label: days + " " + (days === 1 ? "день" : days === 7 ? "дней" : "дней"), icon: "wait",
    sub: "терминал в песочнице «" + slug + "»; снять можно в любой момент",
    run: () => api("/api/people/debug", { id: p.id, slug, days }).then(() => { toast("Отладчик выдан"); grant({ ...p, debug: { slug, until: Date.now() / 1000 + days * 86400 } }); }).catch((e) => toast(e.message, 4500)) })));
  sheet("Отладчик: " + (p.name || "ID " + p.id), [
    { info: true, icon: live ? "check" : "lock", label: live ? "Выдан до " + when(live.until) + " · песочница «" + live.slug + "»" : "Не выдан",
      sub: "терминал и просмотр браузера — только в песочнице (отдельный пользователь Linux), не на вашем сервере" },
    ...d.spaces.map((s) => ({ label: live ? "Сменить песочницу: " + s : "Выдать: песочница «" + s + "»", icon: "term", run: () => give(s) })),
    ...(live ? [{ label: "Снять отладчик", icon: "power", danger: true, sub: "терминал закроется сразу, чаты останутся",
      run: () => api("/api/people/debug", { id: p.id, on: false }).then(() => { toast("Отладчик снят"); grant({ ...p, debug: null }); }).catch((e) => toast(e.message, 4500)) }] : []),
    { head: "Журнал действий" },
    ...(d.log.length ? d.log.map((r) => ({ info: true, icon: "file", label: (WHAT[r.what] || r.what) + (r.text ? ": " + r.text : r.key ? ": " + r.key : ""), sub: when(r.at) + (r.w ? " · " + r.w : "") }))
      : [{ info: true, icon: "file", label: "Записей пока нет" }])]);
}
