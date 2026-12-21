// Сообщения панели (notices.py): напоминание видно в самой панели, даже если Telegram и телефон его не донесли
// (владелец 20.12). Раз в минуту и при возврате на вкладку — непрочитанные: плашка до «Понятно» и тост. Не дошло во
// внешний канал — вторая строка и кнопка «Подключить связь» (сразу группа «Связь» в «Подключениях»).

const shown = new Set();
let timer = 0, busy = false;

// Сервер уже кладёт «Напоминание: …» в текст: заголовок плашки — «Напоминание», а текст — без повторного слова.
export const bare = (t) => String(t || "").replace(/^\s*напоминани[ея]\s*:\s*/i, "").trim();

export const lines = (x) => ({ title: "Напоминание", text: bare(x.text), warn: x.external === false
  ? "Оно не дошло в Telegram и на телефон — подключите канал связи, чтобы напоминания приходили и туда." : "" });

function card(x) {
  const v = lines(x), el = document.createElement("div"), row = document.createElement("div");
  el.className = "toast notice-remind"; el.setAttribute("role", "status"); row.className = "nr-row";
  const b = document.createElement("b"); b.textContent = v.title + ": "; el.append(b, document.createTextNode(v.text));
  if (v.warn) {
    const p = document.createElement("div"); p.className = "nr-w"; p.textContent = v.warn; el.append(p);
    const go = document.createElement("button"); go.type = "button"; go.className = "toast-undo"; go.textContent = "Подключить связь";
    go.onclick = () => { done(x, el); openLink(); };
    row.append(go);
  }
  const ok = document.createElement("button"); ok.type = "button"; ok.className = "toast-undo"; ok.textContent = "Понятно";
  ok.onclick = () => done(x, el); row.append(ok); el.append(row);
  return el;
}

// «Подключить связь»: экран «Подключения» открывается сразу на группе «Связь» (мессенджеры и почта): список рисуется
// после ответа сервера, поэтому ждём группу не дольше ~3 с и прокручиваем к ней.
export function openLink(tries = 20) {
  show("home"); setHome("integrations");                    // из чата экран сам не меняется: setHome работает только на «главной»
  const look = (n) => {
    const g = document.querySelector('.cn-cat[data-cat="link"]');
    if (g) return g.scrollIntoView({ block: "start", behavior: "smooth" });
    if (n > 0) setTimeout(() => look(n - 1), 150);
  };
  look(tries);
}

async function done(x, el) {
  el.remove();
  try { await api("/api/notices/seen", { id: x.id }); } catch (e) { /* покажется снова при следующем опросе */ }
}

export async function poll() {
  if (busy || document.hidden || (typeof meta !== "undefined" && !meta)) return;          // страница ещё не вошла (согласие, «Перед началом») — не спрашиваем: 410 погасил бы экран ссылки
  busy = true;
  try {
    const d = await api("/api/notices?unseen=1");
    for (const x of d.items || []) {
      if (shown.has(x.id)) continue;
      shown.add(x.id); notice(card(x));                       // плашка живёт до «Понятно»; тост её не стирает (toast: .notice-remind)
    }
  } catch (e) { /* старый сервер без /api/notices или нет связи — без шума */ }
  finally { busy = false; }
}

export function start() {
  if (timer) return;
  poll(); timer = setInterval(poll, 60000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
}
