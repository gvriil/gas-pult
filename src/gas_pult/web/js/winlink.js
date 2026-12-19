// Ссылка на окно по имени: «/?win=gas-pult-354» (владелец 19.12: «давай ссылку, чтобы мы сразу переходили в это окно»).
// Имя окна tmux не меняется при перезапуске tmux (в отличие от @184). Окно пространства — «t:<слаг>:<имя>».
// Права те же, что у «?session=»: ищем только среди сессий, которые сервер отдал этому человеку (/api/sessions), —
// чужое окно и его имя до страницы не доходят; не нашли — «Окно не найдено» и похожие из ЭТОГО же списка.

// win → {space, name}: «t:slug:name» — окно пространства; иначе — обычное окно
export function parse(win) {
  const m = /^t:([^:]+):(.+)$/.exec(String(win || "").trim());
  return m ? { space: m[1], name: m[2] } : { space: "", name: String(win || "").trim() };
}

const norm = (x) => String(x || "").toLowerCase();

// Точное совпадение имени (и пространства); если таких несколько — не остановленное и самое свежее впереди
export function find(list, win) {
  const { space, name } = parse(win);
  const hit = (list || []).filter((s) => s.name === name && (s.space || "") === space);
  return hit.find((s) => s.status !== "stopped") || hit[0] || null;
}

// Похожие: имя содержит запрос или наоборот, затем общий префикс; не больше 6, только из видимого списка
export function similar(list, win, max = 6) {
  const { space, name } = parse(win), q = norm(name);
  if (!q) return [];
  const pre = (a) => { let i = 0; while (i < a.length && i < q.length && a[i] === q[i]) i++; return i; };
  return (list || []).filter((s) => (s.space || "") === space)
    .map((s) => ({ s, k: norm(s.name).includes(q) || q.includes(norm(s.name)) ? 100 : pre(norm(s.name)) }))
    .filter((x) => x.k >= 3).sort((a, b) => b.k - a.k).slice(0, max).map((x) => x.s);
}

export async function open(win) {
  await refresh();
  const s = find(sessions, win);
  if (s) return openSession(s.id);
  const near = similar(sessions, win);
  helpSheet("sheet.session");
  sheet("Окно не найдено", [
    { info: true, icon: "warn", label: "«" + parse(win).name + "»", sub: near.length ? "Возможно, вы искали:" : "Такого окна нет среди ваших чатов." },
    ...near.map((x) => ({ label: x.title || x.name, sub: x.name, icon: "chat", run: () => openSession(x.id) })),
  ]);
}
