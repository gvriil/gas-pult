// «Подписки и лимиты» (GAS-78, GET /api/subscriptions): красная точка у «Расход» в меню и в свёрнутой панели, если есть
// срочное — подписка Claude не оплачена, срок сегодня-завтра или просрочен. Часть грузится из spendLabel() ядра у
// владельца; спрашиваем раз в 5 минут, не на каждом опросе чатов. Метка — атрибут data-subs у <html>: он переживает
// перерисовку меню; сам экран — в «Расход» (js/spend.js), он тоже обновляет метку при открытии.

const CSS = `html[data-subs="bad"] #navSpend::after { content: ""; content: "" / "Срочное: подписки и лимиты"; flex: none; width: 8px; height: 8px; margin-left: auto; border-radius: 50%; background: var(--status-danger); }
html[data-subs="bad"] .rail #railSpend::after { content: ""; content: "" / "Срочное: подписки и лимиты"; position: absolute; right: 6px; top: 6px; width: 8px; height: 8px; border-radius: 50%; background: var(--status-danger); border: 2px solid var(--bg-subtle); }`;
let at = 0;

export function set(worst) {
  if (!document.getElementById("subsCss")) document.head.insertAdjacentHTML("beforeend", `<style id="subsCss">${CSS}</style>`);
  document.documentElement.dataset.subs = worst || "";
  const tip = " · Красная точка: подписка Claude не оплачена или срок вышел — откройте «Расход» → «Подписки и лимиты»";   // что сделать (обзор 19.12, E)
  for (const id of ["navSpend", "railSpend"]) { const el = document.getElementById(id); if (el) el.title = el.title.replace(tip, "") + (worst === "bad" ? tip : ""); }
  at = Date.now();
}

export function poll() {
  if (Date.now() - at < 300000) return;
  at = Date.now();                                       // при сбое — следующая попытка через 5 минут
  api("/api/subscriptions").then((r) => set(r.worst)).catch(() => {});
}
