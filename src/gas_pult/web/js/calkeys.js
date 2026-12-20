// «Интеграции» → «Календари» (владелец): секрет вставляют в поле — сервер кладёт его в файл 0600 коннектора
// календаря и сразу проверяет (calkeys.py). Значение обратно не приходит: только «подключено» и что проверено.
// Google — «Секретный адрес в формате iCal» (только чтение). iCloud — пресет «Календарь iCloud» выше (одно место).

export async function calendarsSection() {
  let d; try { d = await api("/api/calendars/keys"); } catch (e) { return ""; }
  return `<div class="section">Календари</div><p class="note">Для утреннего брифинга и агентов. Секрет хранится на сервере в закрытом файле и больше нигде не показывается.</p>
    <div class="tiles">${d.calendars.map((c) => `<button class="tile${c.on ? " on" : ""}" data-calkey="${esc(c.kind)}"><div class="tl-head">${mono(c.title, c.kind === "google" ? "gcal" : c.kind)}<span>${esc(c.title)}</span></div><small>${c.on ? "подключено" : "не подключено"}</small></button>`).join("")}
      <button class="tile" data-calkey="icloud"><div class="tl-head">${mono("Календарь iCloud", "icloud")}<span>Календарь iCloud</span></div><small>Apple ID и пароль приложения</small></button></div>`;
}

export function calendarSheet(kind, on, done) {
  if (kind === "icloud") return icloudSheet(done);
  const cc = part("connectcard");
  const fields = `<div class="field"><label for="ckUrl">Секретный адрес в формате iCal</label><input id="ckUrl" type="password" autocomplete="off" spellcheck="false" placeholder="https://calendar.google.com/…/basic.ics"></div>`;
  const bg = sSheet(hv("int.calendar"), "Google Календарь", `<div id="ckCard"></div>`, async (b) => {
    if (b.dataset.ckdel) {
      try { await api("/api/calendars/key/remove", { kind }); bg.remove(); toast("Календарь отключён"); done?.(); } catch (e) { toast((await cc).human(e.message), 4000); }
    }
  });
  cc.then((c) => {
    const how = [{ text: "Откройте настройки календаря в Google.", link: { url: "https://calendar.google.com/calendar/u/0/r/settings", label: "Открыть настройки Google Календаря" } },
      "Слева выберите свой календарь → «Интеграция календаря» → скопируйте «Секретный адрес в формате iCal» и вставьте сюда."];
    $("ckCard").innerHTML = `<div class="cc-st">${c.status(on ? "on" : "off")}</div>${on ? "" : c.steps(how)}${fields}${c.agreeRow("ckAgree")}
      <button class="btn cc-main" type="button" id="ckSave" disabled>${ic("check")}${on ? "Заменить и проверить" : "Подключить"}</button>
      ${on ? `<button class="btn ghost" type="button" data-ckdel="1" style="margin-top:8px">${ic("trash")}Отключить</button>` : ""}
      <div id="ckOut"></div>
      <p class="note">Только чтение: пульт видит события, но не меняет их. Данные календаря получают только модели, которые на них не учатся.</p>`;
    const btn = $("ckSave"), inp = $("ckUrl");
    let agree = null;
    c.wireAgree("calendar:" + kind, btn, { id: "ckAgree", ready: () => inp.value.trim().length > 10 }).then((a) => { agree = a; });
    inp.addEventListener("input", () => agree?.sync());
    btn.onclick = async () => {
      const out = $("ckOut");
      if (agree && !agree.ok()) return toast("Поставьте галочку «Принимаю» над кнопкой", 3500);
      btn.disabled = true; out.innerHTML = `<div class="result wait">${ic("wait")}<span>Проверяю подключение…</span></div>`;
      try {
        await (await part("connections")).agree({ what: "calendar:" + kind, title: "Google Календарь" });
        const r = await api("/api/calendars/key", { kind, url: inp.value });
        bg.querySelectorAll("input[type=password]").forEach((x) => { x.value = ""; });           // секрет не держим в странице
        out.innerHTML = `<div class="result ok">${ic("check")}<span>Подключено — ${esc(r.checked)}.</span></div>`;
        haptic("notificationOccurred", "success"); done?.();
      } catch (e) { agree?.sync(); out.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(c.human(e.message))}</span></div>`; }
    };
    setTimeout(() => inp.focus(), 60);
  });
}


// Календарь iCloud (CalDAV): Apple ID + пароль приложения Apple. «Проверить» ничего не сохраняет; «Подключить» — тот же путь
// /api/mcp/add, что и у остальных (ключ у человека, файл 0600, только чтение). Один код для владельца и участника.
export async function icloudSheet(done, opts = {}) {
  const cc = await part("connectcard");
  const sp = !!opts.space;                                  // человек пространства: свои адреса, только чтение
  let servers = typeof mcpData !== "undefined" ? mcpData?.servers || [] : [];
  if (sp) { try { servers = (await api("/api/space/mcp")).servers || []; } catch (e) { servers = []; } }
  const on = !!servers.find((x) => x.name === "icloud");
  const bg = sSheet(hv("int.calendar"), "Календарь iCloud", `<div id="icCard"></div>`, () => {}, "Закрыть");
  const box = bg.querySelector("#icCard");
  const field = (id, label, type, ph) => `<div class="field"><label for="${id}">${label}</label><div class="inp"><input id="${id}" type="${type}" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${ph}"></div></div>`;
  const how = [{ text: "На account.apple.com откройте «Вход и безопасность» → «Пароли приложений» и создайте пароль (нужна двухфакторная аутентификация).", link: { url: "https://account.apple.com", label: "Открыть account.apple.com" } },
    "Впишите ниже Apple ID и этот пароль. Обычный пароль от Apple ID не подойдёт."];
  box.innerHTML = `<div class="cc-st">${cc.status(on ? "on" : "off")}</div>
    ${on ? '<p class="note">Календарь iCloud подключён. Заменить пароль — отключите и подключите снова.</p>' : cc.steps(how) + field("icUser", "Apple ID (почта)", "email", "name@icloud.com") + field("icPw", "Пароль приложения Apple", "password", "abcd-efgh-ijkl-mnop") + `
    ${sp ? "" : '<details class="cc-adv"><summary>Дополнительно</summary><label class="cn-check"><input type="checkbox" id="icWrite"><span>Разрешить создавать события — каждое только после вашего «Да»</span></label></details>'}
    ${cc.agreeRow("icAgree")}<button class="btn ghost" id="icCheck" type="button" disabled>${ic("check")}Проверить</button>
    <button class="btn cc-main" id="icGo" type="button" disabled>Подключить</button>`}
    ${on ? `<button class="btn ghost" id="icOff" type="button">${ic("x")}Отключить</button>` : ""}<div data-out></div>
    <p class="note">${sp ? "В пространстве — только чтение." : "Читать календарь агент может сразу; новое событие — только после вашего «Да», и только если вы разрешили создание."} Данные календаря получают только модели, которые на них не учатся.</p>`;
  const out = () => box.querySelector("[data-out]");
  const res = (k, i, t) => `<div class="result ${k}">${ic(i)}<span>${t}</span></div>`;
  if (on) {
    $("icOff").onclick = () => confirmDanger("Отключить календарь iCloud? Пароль приложения сотрётся с сервера.", async () => {
      try { await api(sp ? "/api/space/mcp/remove" : "/api/mcp/remove", { name: "icloud" }); bg.remove(); toast("Календарь iCloud отключён"); done?.(); } catch (e) { toast(cc.human(e.message), 4000); }
    });
    return;
  }
  const user = () => $("icUser").value.trim(), pw = () => $("icPw").value.replace(/\s/g, "");
  const filled = () => /^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i.test(user()) && pw().replace(/-/g, "").length === 16;
  let agree = null;
  const sync = () => { $("icCheck").disabled = !filled(); agree?.sync(); };
  cc.wireAgree("mcp:icloud", $("icGo"), { id: "icAgree", ready: filled }).then((a) => { agree = a; sync(); });
  box.querySelectorAll("#icUser, #icPw").forEach((x) => x.addEventListener("input", sync));
  $("icCheck").onclick = (e) => busy(e.currentTarget, "Проверяю вход в iCloud…", async () => {
    try { const r = await api("/api/calendars/icloud/check", { user: user(), token: pw() }); out().innerHTML = res("ok", "check", "Вход работает — " + esc(r.checked) + "."); }
    catch (err) { out().innerHTML = res("bad", "warn", esc(cc.human(err.message))); }
  });
  $("icGo").onclick = (e) => { if (agree && !agree.ok()) return toast("Поставьте галочку «Принимаю» над кнопкой", 3500); busy(e.currentTarget, "Подключаю…", async () => {
    try {
      await api("/api/calendars/icloud/check", { user: user(), token: pw() });          // сначала вход; ошибка — ничего не записано
      await (await part("connections")).agree({ what: "mcp:icloud", title: "Календарь iCloud" });
      await api(sp ? "/api/space/mcp/add" : "/api/mcp/add", { preset: "icloud", name: "icloud", values: { user: user(), token: pw(), write: !sp && $("icWrite").checked ? "1" : "0" } });
      $("icPw").value = ""; bg.remove(); haptic("notificationOccurred", "success"); toast("Календарь iCloud подключён"); done?.();
    } catch (err) { out().innerHTML = res("bad", "warn", esc(cc.human(err.message))); haptic("notificationOccurred", "error"); }
  }); };
}
