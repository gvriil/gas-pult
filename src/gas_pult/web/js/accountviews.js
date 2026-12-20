// Способы входа и фокус-ссылка. Вынесено из index.html (потолок размера ядра; образец — sheets.js): в ядре — заглушки.
// ---------- способы входа: Google и Яндекс ID (oidc.py) ----------
// Привязка — переходом на сайт провайдера по одноразовой ссылке (5 минут); из Telegram — во внешнем браузере.
async function oidcSheet() {
  let d; try { d = await api("/api/oidc"); } catch (e) { return toast(e.message, 4000); }
  const day = (t) => t ? new Date(t * 1000).toLocaleDateString("ru-RU") : "";
  const link = async (p) => {
    try {
      const r = await api("/api/oidc/link", { provider: p });
      if (DEMO) return toast("В демо привязка не выполняется", 4000);
      if (tg?.initData) { tg.openLink(location.origin + r.url); toast("Открыли браузер — закончите привязку там", 5000); }
      else location.href = r.url;
    } catch (e) { toast(e.message, 4000); }
  };
  const unlink = (p, x) => confirmDanger(`Отвязать ${x.title}? Войти через него больше не получится.`, () => api("/api/oidc/unlink", { provider: p }).then(() => { toast("Отвязано"); oidcSheet(); }).catch((e) => toast(e.message, 4000)));
  const rows = Object.entries(d).map(([p, x]) => !x.enabled ? { info: true, icon: "warn", label: x.title + ": не настроено на этом пульте", sub: `владелец включает вход в config.toml ([${p}]) — инструкция в docs/AUTH.md` }
    : x.linked ? { label: x.title + ": привязан", icon: "check", sub: (x.email ? x.email + " · " : "") + `с ${day(x.at)} — нажмите, чтобы отвязать`, run: () => unlink(p, x) }
    : { label: "Привязать " + x.title, icon: "ext", sub: "откроется сайт " + x.title + ": войдите в свой аккаунт — после этого им можно входить в пульт", run: () => link(p) });
  helpSheet("settings.oidc");
  sheet("Способы входа", [
    ...rows,
    { info: true, icon: "lock", label: "Только вход", sub: "пульт получает лишь адрес и номер аккаунта — без писем, файлов и диска. Совпал подтверждённый адрес с почтой в пульте — вход работает и без привязки" },
  ]);
}

async function focusLink(id, proj, mode) {           // proj — ссылка на весь проект (меню проекта); mode "demo" — демо-ссылка
  const body = { ...(proj ? { proj } : { w: id }), base: location.origin, ...(mode ? { mode } : {}) };
  let d; try { d = await api("/api/focus/new", body); } catch (e) { return toast("Не вышло: " + e.message, 5000); }
  const demo = d.mode === "demo";
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.focus");
  if (demo) bg.setAttribute("data-help", hv("sheet.focus-demo"));   // демо-ссылка — своя справка
  const till = new Date(d.exp * 1000).toLocaleString("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>${demo ? "Демо-ссылка" : "Фокус-ссылка"}${proj && !demo ? " на проект" : ""}: ${esc(proj ? projOf(proj)?.name || d.name : (s => s?.title || s?.name)(sessions.find((x) => x.id === id)) || d.name)}</h3>
    <p class="note" style="margin:0 16px">${demo ? `Для показа: открывается на нескольких устройствах (до ${d.max || 20}). Гости видят сессии ${proj ? "этого проекта" : "этой сессии"} и могут только выбирать варианты в вопросах Claude — писать, загружать файлы и менять настройки нельзя. Ссылка действует до ${esc(till)}; «Отозвать» отключает все устройства сразу.`
      : proj ? `Откройте на нужном устройстве — там будут все сессии этого проекта, новая сессия в нём и завершённые чаты; другие проекты не видны. Первое открытие привязывает устройство. Ссылка действует до ${esc(till)}.`
      : `Откройте на нужном устройстве — там будет только чат этой сессии с её настройками. Первое открытие привязывает устройство. Ссылка гаснет, когда сессию завершат, и не позже ${esc(till)}.`}</p>
    <img class="focus-qr" id="focusQr" alt="QR-код ссылки"><div class="focus-url" id="focusUrl"></div>
    <button data-fa="tg">${ic("send")}<span>Отправить себе в Telegram<small>бот пришлёт ссылку в ваш чат с ним</small></span></button>
    <button data-fa="copy">${ic("copy")}<span>Скопировать ссылку</span></button>
    ${demo ? "" : `<button data-fa="browser">${ic("monitor")}<span>Разрешить подключить свой браузер<small>пульт будет управлять Chrome/Edge на его компьютере — только в этой сессии</small></span></button>`}
    <button data-fa="revoke" class="danger">${ic("x")}<span>Отозвать эту ссылку</span></button>
    <button class="cancel" data-close>Готово</button></div>`;
  bg.querySelector("#focusUrl").textContent = d.url;
  document.body.append(bg);
  const qrImg = bg.querySelector("#focusQr");      // QR — POST: адрес с токеном не попадает в журнал прокси
  api("/api/focus/qr", { url: d.url }).then((b) => { if (b instanceof Blob) qrImg.src = URL.createObjectURL(b); else qrImg.remove(); }).catch(() => qrImg.remove());
  bg.addEventListener("click", async (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) return bg.remove();
    const b = e.target.closest("[data-fa]"); if (!b) return;
    if (b.dataset.fa === "copy") return copyText(d.url, "Ссылка скопирована");
    if (b.dataset.fa === "browser") { try { await api("/api/focus/browser", { id: d.id, on: true }); b.remove(); toast("Браузер разрешён: на фокус-странице появится «Подключить браузер»"); } catch (err) { toast(err.message, 5000); } return; }
    if (b.dataset.fa === "tg") return busy(b, "Отправляю…", async () => { try { await api("/api/focus/send", { url: d.url }); toast("Ссылка — в вашем чате с ботом"); } catch (err) { toast(err.message, 5000); } });
    if (b.dataset.fa === "revoke") { try { await api("/api/focus/revoke", { id: d.id }); bg.remove(); toast(demo ? "Демо-ссылка отозвана — все устройства отключены" : "Ссылка отозвана"); } catch (err) { toast(err.message, 5000); } }
  });
}

Object.assign(window, { oidcSheet, focusLink });
