// «Сохранить вход» по фокус-ссылке и вход обратно (владелец 12.12: «чтобы пользователей была возможность авторизоваться
// по емейлу или по телеграмм аккаунту»). Человек по ссылке один раз подтверждает почту (код из письма) или свой
// Telegram (бот) — и открывает тот же чат на любом устройстве без ссылки. Не вход в пульт: прав это не добавляет.
//  • save()      — шторка «Сохранить вход» (меню чата по ссылке);
//  • offer()     — строка над полем ввода, пока вход не сохранён (закрыл «×» — больше не показываем);
//  • back(el)    — «Уже сохраняли вход?» на экране «Ссылка не открылась» и на экране входа.

const HIDE = "gp.focusauth.hide";                    // id записи ссылки, для которой строку закрыли
const hidden = () => { try { return localStorage.getItem(HIDE) || ""; } catch (e) { return ""; } };
const hide = () => { try { localStorage.setItem(HIDE, meta?.focus?.id || "1"); } catch (e) { /* приватный режим */ } };

document.head.insertAdjacentHTML("beforeend", `<style>
  .fa-bar { display: flex; align-items: center; gap: 8px; margin: 0 0 8px; }
  .fa-bar .gapline { flex: 1; }
  .fa-back { margin: 0 0 14px; }
  .fa-back .btn { margin-top: 8px; }
  .fa-box { text-align: left; }
  .fa-box .btn { margin-top: 8px; text-decoration: none; }
  .fa-box > .note { margin: 8px 0 0; }
  .fa-box img { display: block; margin: 10px auto 0; width: 180px; height: 180px; background: #fff; padding: 6px; border-radius: 12px; }
  .fa-code { letter-spacing: .3em; }
  .sheet.fa-sheet .fa-box, .sheet.fa-sheet > .result { margin: 8px 16px; }
  @media (max-width: 640px) { .fa-box img { display: none; } }
</style>`);

// запрос до входа — без заголовка фокуса и без перехода на экран входа по 401 (как «Попросить доступ»)
export async function open(path, body) {
  if (DEMO) return demoApi(path, body);
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin", body: JSON.stringify(body) } : { credentials: "same-origin" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "ошибка " + r.status);
  return d;
}

// выбрали способ — кнопки спрятаны; «Другой способ входа» возвращает их (отмена Face ID, ошибка, передумали) — T344
function otherWay(root, body) {
  const all = () => root.querySelectorAll("button[data-fa]");
  const bar = document.createElement("div");
  bar.innerHTML = `<button class="btn quiet" type="button" data-fa-other style="min-height:44px">Другой способ входа</button>`;
  bar.hidden = true; body.after(bar);
  bar.querySelector("button").onclick = () => { all().forEach((x) => (x.hidden = false)); body.innerHTML = ""; bar.hidden = true; };
  return () => { all().forEach((x) => (x.hidden = true)); bar.hidden = false; };
}
const bad = (res, text) => (res.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(text)}</span></div>`);

// ---------- почта: адрес → код ----------
function emailForm(box, { start, verify, done, optional }) {
  box.innerHTML = `<div class="fa-box"><div class="field"><label for="faMail">Ваша почта</label>
    <input id="faMail" type="email" inputmode="email" autocomplete="email" maxlength="254" placeholder="name@example.com"></div>
    <button class="btn" type="button" data-fa-send>${ic("send", "s16")}Прислать код</button><div data-fa-res></div></div>`;
  const inp = box.querySelector("#faMail"), res = box.querySelector("[data-fa-res]"), send = box.querySelector("[data-fa-send]");
  inp.focus();
  send.onclick = () => busy(send, "Отправляю…", async () => {
    const email = inp.value.trim();
    if (!email) return inp.focus();
    let r; try { r = await start(email); } catch (e) { return bad(res, e.message); }
    // «Сохранить вход» — только предложение, не блокировка (владелец 21.12): адрес уже записан как «не подтверждён»,
    // работа не ждёт код; код — по желанию. «Продолжить работу» закрывает окно в любой момент.
    const noMail = !!optional && r.code_sent === false;           // письмо не ушло — поля кода и «Спам» не рисуем (T364)
    box.innerHTML = `<div class="fa-box"><p class="note">${esc(r.message || "Мы отправили код на " + email + ". Он действует 10 минут.")}</p>
      ${optional ? `<button class="btn" type="button" data-fa-skip style="min-height:44px">Продолжить работу</button>
      ${noMail ? "" : '<p class="note">Код можно ввести сейчас или позже — чат работает и без него.</p>'}` : ""}
      ${noMail ? "" : `<div class="field"><label for="faCode">Код из письма${optional ? " (по желанию)" : ""}</label>
      <input id="faCode" class="fa-code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="000000"></div>
      <p class="note">Если письмо не пришло за 2 минуты — проверьте «Спам» или войдите через Telegram или Face ID.</p>
      <button class="btn" type="button" data-fa-ok>${ic("check", "s16")}Подтвердить</button>`}<div data-fa-res></div></div>`;
    const code = box.querySelector("#faCode"), res2 = box.querySelector("[data-fa-res]"), ok = box.querySelector("[data-fa-ok]");
    if (optional) { const sk = box.querySelector("[data-fa-skip]"); sk.onclick = () => optional(r); sk.focus(); }   // фокус — на «Продолжить»
    else code.focus();
    if (!ok) return;
    // Один ввод кода — одна попытка (штаб 21.12): пока идёт проверка, кнопка не нажимается (busy), а тот же код второй раз
    // не уходит — иначе «шесть цифр» (oninput) и «Подтвердить» тратили две попытки из лимита.
    let tried = "";
    ok.onclick = () => {
      const c = code.value.trim();
      if (!c) return code.focus();
      if (c === tried) return bad(res2, "Этот код уже проверили. Введите другой или запросите новый.");
      tried = c;
      return busy(ok, "Проверяю…", async () => {
        try { done(await verify(email, c)); } catch (e) { if (e.net) tried = ""; bad(res2, e.message); }   // нет сети — не попытка
      });
    };
    code.oninput = () => { if (code.value.replace(/\D/g, "").length === 6) ok.click(); };
    code.onkeydown = (e) => { if (e.key === "Enter") ok.click(); };
  });
  inp.onkeydown = (e) => { if (e.key === "Enter") send.click(); };
}

// ---------- Telegram: кнопка на бота → «✅» в боте → страница узнаёт сама ----------
async function tgForm(box, { start, poll, done }) {
  box.innerHTML = `<div class="fa-box"><p class="note">Готовлю ссылку…</p></div>`;
  let d; try { d = await start(); } catch (e) { return bad(box, e.message); }
  box.innerHTML = `<div class="fa-box"><a class="btn" href="${esc(d.link)}" target="_blank" rel="noopener">${ic("send", "s16")}Открыть Telegram</a>
    <p class="note">В Telegram нажмите «Начать», затем кнопку с ✅. Эта страница поймёт сама.</p>
    ${d.qr ? `<img alt="QR-код: открыть бота на телефоне" src="${esc(d.qr)}">` : ""}<div data-fa-res></div></div>`;
  const res = box.querySelector("[data-fa-res]"), till = Date.now() + (d.ttl || 600) * 1000;
  const tick = async () => {
    if (!box.isConnected) return;                     // шторку закрыли
    let r; try { r = await poll(d.id); } catch (e) { r = { state: "wait" }; }
    if (r.state === "ok") return done(r);
    if (r.state === "no") return bad(res, "Вход отменён в Telegram.");
    if (r.state === "expired" || Date.now() > till) return bad(res, "Ссылка устарела — нажмите кнопку ещё раз.");
    setTimeout(tick, 2000);
  };
  setTimeout(tick, 2000);
}

// ---------- на устройстве по ссылке: сохранить вход ----------
const savedLine = (s) => [s.email && "почта " + s.email, !s.email && s.email_pending && "почта " + s.email_pending + " (не подтверждена)", s.tg && "Telegram " + s.tg, s.key].filter(Boolean).join(" · ");
const keyOk = (d) => !!d.key && passkeyOk();           // Face ID / ключ: сервер настроен и устройство умеет (не во встроенном окне Telegram)

// ---------- Face ID / ключ: ключ привязан к записи ссылки, не к аккаунту; тот же ввод — «Войти по Face ID» ----------
async function keyAdd(body, done) {
  body.innerHTML = `<div class="fa-box"><p class="note">${ic("wait", "s16")} Подтвердите на устройстве — Face ID, отпечаток или ключ.</p><div data-fa-res></div></div>`;
  try {
    const r = await api("/api/focus/auth/key", {});
    const cred = await pkCall("create", pkCreation(r.options));
    done(await api("/api/focus/auth/key/verify", { id: r.id, credential: pkJson(cred) }));
  } catch (e) { bad(body.querySelector("[data-fa-res]"), pkError(e)); }
}
async function keyBack(body, done) {
  body.innerHTML = `<div class="fa-box"><p class="note">${ic("wait", "s16")} Подтвердите на устройстве — Face ID, отпечаток или ключ.</p><div data-fa-res></div></div>`;
  try {
    const r = await open("/api/focus/back/key", {});
    const cred = await pkCall("get", pkRequest(r.options));
    done(await open("/api/focus/back/key/verify", { id: r.id, credential: pkJson(cred) }));
  } catch (e) { bad(body.querySelector("[data-fa-res]"), pkError(e)); }
}

export async function save() {
  let d; try { d = await api("/api/focus/auth"); } catch (e) { return toast(e.message, 5000); }
  if (!d.email && !d.tg && !keyOk(d)) return toast("По этой ссылке вход не сохраняется", 5000);
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.focus");
  bg.innerHTML = `<div class="sheet fa-sheet" role="dialog" aria-label="Сохранить вход"><h3>Сохранить вход</h3>
    <p class="note row-note">По желанию: сохраните Face ID, почту или Telegram — и это откроется на другом устройстве без ссылки. Работает и без этого.</p>
    ${savedLine(d.saved) ? `<div class="result ok">${ic("check")}<span>Сохранено: ${esc(savedLine(d.saved))}</span></div>` : ""}
    ${keyOk(d) && !d.saved.key ? `<button data-fa="key">${ic("lock")}<span>Face ID или ключ<small>одно касание на этом устройстве</small></span></button>` : ""}
    ${d.tg && !d.saved.tg ? `<button data-fa="tg">${ic("send")}<span>Через Telegram<small>одно нажатие в боте</small></span></button>` : ""}
    ${d.email && !d.saved.email ? `<button data-fa="email">${ic("file")}<span>По почте<small>любой ваш адрес; код — по желанию</small></span></button>` : ""}
    <div data-fa-body></div>
    <button class="cancel" data-close>Закрыть</button></div>`;
  document.body.append(bg);
  const body = bg.querySelector("[data-fa-body]"), chosen = otherWay(bg, body);
  const saved = () => { bg.remove(); $("faBar")?.remove(); toast("Вход сохранён — теперь откроется и без ссылки", 6000); };
  bg.addEventListener("click", (e) => {
    if (e.target === bg || e.target.closest("[data-close]")) return bg.remove();
    const b = e.target.closest("button[data-fa]"); if (!b) return;
    chosen();
    if (b.dataset.fa === "key") return keyAdd(body, saved);
    if (b.dataset.fa === "email") return emailForm(body, { start: (email) => api("/api/focus/auth/email", { email }),
      verify: (email, code) => api("/api/focus/auth/email/verify", { email, code }), done: saved,
      optional: () => { bg.remove(); $("faBar")?.remove(); toast("Адрес сохранён у ссылки. Подтвердить — позже: меню → «Сохранить вход»", 6000); } });
    tgForm(body, { start: () => api("/api/focus/auth/tg", {}), poll: (id) => api("/api/focus/auth/tg?id=" + encodeURIComponent(id)), done: saved });
  });
}

export async function offer() {
  if ($("faBar") || hidden() === (meta?.focus?.id || "1")) return;
  let d; try { d = await api("/api/focus/auth"); } catch (e) { return; }
  if ((!d.email && !d.tg && !keyOk(d)) || savedLine(d.saved)) return;
  const el = document.createElement("div"); el.id = "faBar"; el.className = "gapbar fa-bar";
  el.innerHTML = `<button class="gapline" type="button" data-fa-open>${ic("lock", "s16")}<span>Сохраните вход в этот чат</span>${ic("chevron", "s16")}</button>
    <button class="icon" type="button" data-fa-hide aria-label="Не показывать" title="Не показывать">${ic("x", "s16")}</button>`;
  $("dock").insertBefore(el, $("costPause"));
  el.querySelector("[data-fa-open]").onclick = save;
  el.querySelector("[data-fa-hide]").onclick = () => { hide(); el.remove(); };
}

// ---------- без ссылки: вернуться в свой чат ----------
export async function back(el) {
  if (!el || el.querySelector(".fa-back")) return;
  let d; try { d = await open("/api/focus/back"); } catch (e) { return; }
  if (!d.email && !d.tg && !keyOk(d)) return;
  const box = document.createElement("div"); box.className = "fa-back";
  box.innerHTML = `<p><b>Есть сохранённый вход? Другие способы:</b></p>
    ${keyOk(d) ? `<button class="btn" type="button" data-fa="key" style="min-height:44px">${ic("lock", "s16")}Войти по Face ID</button>` : ""}
    ${d.tg ? `<button class="btn" type="button" data-fa="tg">${ic("send", "s16")}Войти через Telegram</button>` : ""}
    ${d.email ? `<button class="btn ghost" type="button" data-fa="email">${ic("file", "s16")}Войти по почте</button>` : ""}
    <div data-fa-body></div>`;
  el.append(box);                                   // на экране «не открылась» — НИЖЕ «Попросить доступ»: это основной путь (T359)
  const body = box.querySelector("[data-fa-body]"), chosen = otherWay(box, body);
  const done = (r) => location.replace(location.pathname + (r?.mode === "space" ? "?slink" : "?focus") + (DEMO ? "&demo" : ""));
  box.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-fa]"); if (!b) return;
    chosen();
    if (b.dataset.fa === "key") return keyBack(body, done);
    if (b.dataset.fa === "email") return emailForm(body, { start: (email) => open("/api/focus/back/email", { email }),
      verify: (email, code) => open("/api/focus/back/email/verify", { email, code }), done });
    tgForm(body, { start: () => open("/api/focus/back/tg", {}), poll: (id) => open("/api/focus/back/tg?id=" + encodeURIComponent(id)), done });
  });
}
