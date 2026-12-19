// «Пульт обновляется…» (штаб 19.12, автовыкладка): пока служба перезапускается, прокси отвечает 502/503/504, а запрос,
// попавший на старый процесс с новой страницей, — 404 «нет такого метода». Ни тот, ни другой ответ не выполнял действие,
// поэтому клиент повторяет тот же запрос сам: до 4 раз через 2,5–4,5 с (≈14 с; подъём панели при выкладке — 11–13 с), пока человек видит строку, а не ошибку.
// Часть по требованию: грузится только когда пришёл такой ответ (index.html, api()).

export const WAITS = [2500, 3000, 4000, 4500];

async function retryable(r) {
  if ([502, 503, 504].includes(r.status)) return true;
  if (r.status !== 404) return false;
  const e = await r.clone().json().catch(() => ({}));
  return e.error === "нет такого метода";         // не «нет такого чата»: тот — настоящая ошибка
}

function bar(on) {
  let b = document.getElementById("updBar");
  if (!on) return b?.remove();
  if (b) return;
  b = document.createElement("div");
  b.id = "updBar"; b.setAttribute("role", "status"); b.textContent = "Пульт обновляется…";
  b.style.cssText = "position:fixed;left:50%;top:calc(8px + env(safe-area-inset-top,0px));transform:translateX(-50%);z-index:99999;"
    + "padding:8px 16px;border-radius:8px;background:var(--bg-surface,#fff);color:var(--text-primary,#111);"
    + "border:1px solid var(--border-subtle,#ccc);box-shadow:0 2px 10px rgba(0,0,0,.18);font:600 14px system-ui,sans-serif";
  document.body.append(b);
}

// first — ответ, который просит повтора; doFetch — тот же запрос заново. Вернёт последний ответ (годный или нет).
export async function again(doFetch, first, sleep = (ms) => new Promise((ok) => setTimeout(ok, ms))) {
  let r = first;
  try {
    for (const ms of WAITS) {
      if (!(await retryable(r))) break;
      bar(true);
      await sleep(ms);
      try { r = await doFetch(); } catch { /* сервер ещё не поднялся — следующая попытка */ }
    }
  } finally { bar(false); }
  return r;
}
