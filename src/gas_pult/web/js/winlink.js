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
// Имя окна tmux. В списке панели ``name`` — название чата («named» в ядре, 19.11: у карточки не служебное имя), а имя
// окна лежит в ``wname``. Раньше ссылку искали по ``name``: она не находила ни одно окно (владелец 20.12).
const wn = (s) => s.wname || s.name;

// Точное совпадение имени (и пространства); если таких несколько — не остановленное и самое свежее впереди
export function find(list, win) {
  const { space, name } = parse(win);
  const hit = (list || []).filter((s) => wn(s) === name && (s.space || "") === space);
  return hit.find((s) => s.status !== "stopped") || hit[0] || null;
}

// Похожие: имя содержит запрос или наоборот, затем общий префикс; не больше 6, только из видимого списка
export function similar(list, win, max = 6) {
  const { space, name } = parse(win), q = norm(name);
  if (!q) return [];
  const pre = (a) => { let i = 0; while (i < a.length && i < q.length && a[i] === q[i]) i++; return i; };
  return (list || []).filter((s) => (s.space || "") === space)
    .map((s) => ({ s, k: norm(wn(s)).includes(q) || q.includes(norm(wn(s))) ? 100 : pre(norm(wn(s))) }))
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
    ...near.map((x) => ({ label: x.title || x.name, sub: wn(x), icon: "chat", run: () => openSession(x.id) })),
  ]);
}

// Упоминание окна в ответе — кнопка-чип, а не голая ссылка (владелец 20.12: «нажать на слово „окно“ и сразу в нём
// открыться, а потом вернуться»). Чипом становятся: ссылка на пульт с «?win=<имя>» и имя окна из списка панели
// (``gas-pult-chaty``, в том числе в обратных кавычках). Нажатие — ``winGo`` в ядре: открыть окно, «Назад» вернёт.
const WIN_LINK = /[?&]win=([^&#\s]+)/;
export function chips(root, list = sessions) {
  const all = new Map((list || []).filter((s) => !s.space && wn(s)).map((s) => [wn(s), s]));
  // голым словом чипом становится только «техническое» имя окна (дефис или цифра: gas-pult-chaty, shtap-2157): название
  // обычной фразой («Бот магазина») в тексте — просто слова; такое окно открывает ссылка ?win=
  const names = new Map([...all].filter(([n]) => n.length >= 5 && /^[\w.]+(?:-[\w.]+)+$|^[a-z][a-z.]*\d[\w.-]*$/i.test(n)));
  const chip = (name) => {
    const s = all.get(name), b = document.createElement("button");
    b.type = "button"; b.className = "winchip"; b.dataset.win = name;
    b.title = s ? "Открыть окно «" + (s.title || name) + "», «Назад» вернёт сюда" : "Открыть окно";
    b.textContent = s?.title && s.title !== name ? `${name} · ${s.title}`.slice(0, 48) : name;
    return b;
  };
  root.querySelectorAll("a[href]").forEach((a) => {          // ссылка вида https://…/?win=gas-pult-chaty
    const m = WIN_LINK.exec(a.getAttribute("href") || ""); if (!m) return;
    let name = ""; try { name = decodeURIComponent(m[1]); } catch (e) { return; }
    if (name && !a.closest("pre")) a.replaceWith(chip(name));
  });
  if (!names.size) return;
  const rx = new RegExp("(?<![\\p{L}\\p{N}_-])(" + [...names.keys()].sort((x, y) => y.length - x.length)
    .map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")(?![\\p{L}\\p{N}_-])", "gu");
  const skip = (n) => n.parentElement?.closest("a, button, textarea, pre:not(.winok)");
  const nodes = [], walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) if (!skip(walk.currentNode) && walk.currentNode.data.length >= 5) nodes.push(walk.currentNode);
  for (const t of nodes) {
    const text = t.data; rx.lastIndex = 0;
    if (!rx.test(text)) continue;
    rx.lastIndex = 0;
    const frag = document.createDocumentFragment(); let at = 0, m;
    while ((m = rx.exec(text))) { frag.append(text.slice(at, m.index), chip(m[1])); at = m.index + m[1].length; }
    frag.append(text.slice(at));
    const host = t.parentElement;
    if (host?.tagName === "CODE" && host.textContent.trim() === m?.[1]) host.replaceWith(frag);   // `gas-pult-chaty` — сам чип
    else t.replaceWith(frag);
  }
}
