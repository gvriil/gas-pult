// «Интеграции» → «Календари» (владелец): секрет вставляют в поле — сервер кладёт его в файл 0600 коннектора
// календаря и сразу проверяет (calkeys.py). Значение обратно не приходит: только «подключено» и что проверено.
// Google — «Секретный адрес в формате iCal» (только чтение). iCloud — пресет «Календарь iCloud» выше (одно место).

export async function calendarsSection() {
  let d; try { d = await api("/api/calendars/keys"); } catch (e) { return ""; }
  return `<div class="section">Календари</div><p class="note">Для утреннего брифинга и агентов. iCloud — сервис «Календарь iCloud» выше. Секрет хранится на сервере в закрытом файле и больше нигде не показывается.</p>
    <div class="tiles">${d.calendars.map((c) => `<button class="tile${c.on ? " on" : ""}" data-calkey="${esc(c.kind)}"><div class="tl-head">${mono(c.title, c.kind === "google" ? "gcal" : c.kind)}<span>${esc(c.title)}</span></div><small>${c.on ? "подключено" : "не подключено"}</small></button>`).join("")}</div>`;
}

export function calendarSheet(kind, on, done) {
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
