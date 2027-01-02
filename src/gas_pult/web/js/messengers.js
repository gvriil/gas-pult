// «Подключения» → «Мессенджеры» (владелец 22.11, вариант А: «человек решает сам»). Часть по требованию (#191).
// Telegram — свой аккаунт (вход по номеру и коду) после экрана согласия по п. 1.5 условий Telegram API. Уже подключён
// для агентов (card.shared, 01.01) — второй вход не нужен: одна кнопка «Показывать в пульте».
// Signal — связанное устройство по QR после экрана «Неофициальный способ… Решаете вы». Личный WhatsApp
// и личный MAX — так же, по QR; MAX может сам отозвать вход — тогда «Войти заново». VK (сообщество) и MAX (бот) —
// токен из кабинета. Секреты в браузер не возвращаются: после ввода поля очищаются, QR приходит картинкой.
// Сервер — messengers/panel.py.

let D = null, BOX = null;
const css = document.createElement("style");
css.textContent = `
.msg-risk { border-left: 3px solid var(--status-danger); }
.msg-qr { display: block; width: min(260px, 100%); aspect-ratio: 1; margin: 10px auto; border-radius: 12px; background: #fff; padding: 6px; image-rendering: pixelated; }
.msg-cmd { white-space: pre-wrap; word-break: break-all; font-size: 13px; background: var(--bg-subtle); border-radius: 10px; padding: 10px 12px; margin: 8px 0; }
.msg-qr.big { width: min(320px, 100%); }
.msg-pair { font: 600 28px/1.2 var(--font-mono, monospace); letter-spacing: .12em; text-align: center; padding: 14px; margin: 8px 0; background: var(--bg-subtle); border-radius: 12px; user-select: all; }
.msg-chats label { display: flex; align-items: center; gap: 10px; min-height: 44px; border-bottom: 1px solid var(--border-subtle); }
.msg-chats label small { color: var(--text-muted); margin-left: auto; }
.s-body .msg-acts { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
.tile small.chip.msg-un { align-self: flex-start; }
.tile[aria-disabled] { cursor: default; box-shadow: none; background: var(--bg-subtle); }
`;
document.head.append(css);

const st = (id) => D.services.find((s) => s.id === id) || {};
// Каналы пространства общие для его людей и помощника (space_channels.py) — говорим до подключения
const spaceNote = () => meta?.space ? '<p class="note">Канал подключается к вашему пространству: его видят помощник и люди этого пространства.</p>' : "";
const res = (kind, icon, text) => `<div class="result ${kind}">${ic(icon)}<span>${text}</span></div>`;

export async function section(box) {
  BOX = box;
  try { D = await api("/api/messengers"); } catch (e) {                           // T380: не пропадаем молча — причина и «Повторить»
    box.innerHTML = `<div class="result bad">${ic("warn")}<span>Мессенджеры не загрузились: нет связи с пультом. <button type="button" class="btn quiet" data-retry>Повторить</button></span></div>`;
    box.onclick = (ev) => { if (ev.target.closest("[data-retry]")) section(box); };
    return;
  }
  box.innerHTML = `<p class="note">Ваш аккаунт. Модель читает чаты; отправить может только черновиком — после вашего «Да». Новые сообщения — во «Входящих».</p>
    <div class="tiles">${D.catalog.map((c) => {
      if ((c.kind === "off" || card(c.id).state === "unavailable") && !st(c.id).connected) return `<div class="tile" aria-disabled="true"><div class="tl-head">${mono(c.title, c.id)}<span>${esc(c.title)}</span></div><small>${esc(c.about)}</small></div>`;
      const s = st(c.id);
      return `<button class="tile${s.connected ? " on" : ""}" data-msg="${esc(c.id)}"><div class="tl-head">${mono(c.title, c.id)}<span>${esc(c.title)}</span></div>
        <small>${s.connected ? lampHtml(s) + " · " + esc(s.who) : s.shared ? "Уже подключён для ваших агентов — осталось показать в пульте" : esc(c.about)}</small>${c.kind === "risk" ? '<small class="chip bad msg-un">неофициально</small>' : ""}</button>`;
    }).join("")}</div>`;
  restartBar(box);
  box.onclick = (e) => {
    const r = e.target.closest("[data-rs], [data-rs-all]");
    if (r) return restartWins(r);
    const t = e.target.closest("[data-msg]"); if (t) open(t.dataset.msg);
  };
  const want = DEMO && params.get("msg");             // демо: ?view=integrations&msg=signal|signal-qr|telegram|telegram-code|telegram-chats|telegram-shared|maxweb|maxweb-login
  if (want && !section.once) { section.once = 1; open(want.split("-")[0], want.split("-")[1]); }
}
const refresh = () => BOX && section(BOX);

// ---------- «Перезапустите чаты»: окна, запущенные раньше, чем канал стал инструментом (T376) ----------
// Сервер отдаёт у подключённого канала mcp_at (когда зарегистрирован MCP) и mcp_harness (в каких агентах). Открытое окно,
// которое агент запустил раньше, инструментов канала не видит, пока не перезапустится; разговор при этом сохраняется
// (/api/restart keep). Сами окна не перезапускаем — только по нажатию (решение штаба: «да» владельца на авто нет).
const stale = () => {
  const at = Math.max(0, ...(D?.services || []).filter((x) => x.connected && x.mcp_at).map((x) => x.mcp_at));
  if (!at) return [];
  const regd = new Set(["claude", ...Object.entries(D.services.find((x) => x.mcp_harness)?.mcp_harness || {}).filter(([, v]) => v).map(([k]) => k)]);
  return (typeof sessions !== "undefined" ? sessions : []).filter((x) => x.born && x.born < at && !x.space && x.status !== "stopped" && regd.has(x.harness || "claude"));
};
function restartBar(box) {
  const old = stale(); if (!old.length) return;
  const idle = old.filter((x) => x.status === "idle");
  const row = (x) => `<div class="row" style="align-items:center;gap:8px;margin:6px 0"><span class="name" style="flex:1;min-width:0">${esc(dn(x))}</span><small class="chip">${esc(x.status === "idle" ? "свободен" : x.status === "sleep" ? "спит" : "занят")}</small>
    <button class="btn quiet" type="button" data-rs="${esc(x.id)}" style="min-height:44px">Перезапустить</button></div>`;
  box.insertAdjacentHTML("afterbegin", `<div class="result wait" id="rsBar" role="status">${ic("info")}<span><b>Перезапустите чаты, чтобы появились инструменты</b><br>
    Эти окна запущены до подключения канала и его не видят. Разговор сохранится.</span></div>
    <div id="rsList">${old.map(row).join("")}${idle.length > 1 ? `<button class="btn" type="button" data-rs-all="1" style="min-height:44px">Перезапустить все простаивающие (${idle.length})</button>` : ""}</div>`);
}
async function restartWins(b) {
  const ids = b.dataset.rsAll ? stale().filter((x) => x.status === "idle").map((x) => x.id) : [b.dataset.rs];
  await busy(b, "Перезапускаю…", async () => {
    let bad = 0;
    for (const w of ids) { try { await api("/api/restart", { w, keep: true }); } catch (e) { bad++; toast("Не перезапустилось: " + e.message, 5000); } }
    if (!bad) toast(ids.length > 1 ? `Перезапущено: ${ids.length}` : "Перезапущено — разговор сохранён", 3500);
    if (typeof refresh === "function" && typeof sessions !== "undefined") await window.refresh?.();
  });
  document.getElementById("rsBar")?.remove(); document.getElementById("rsList")?.remove();
  if (BOX) restartBar(BOX);
}

const card = (id) => (D.cards || []).find((c) => c.id === id) || {};
const load = async () => { D = await api("/api/messengers"); return D; };

function open(svc, step) {
  const c = card(svc), s = st(svc);
  if (step === "chats" || s.connected || c.state === "connected") return manageSheet(svc);
  return cardSheet(svc, step);
}

// «Войти заново» из «Входящих»: сразу карточка с кодом, человек остаётся там же
export async function relogin(svc) { await load(); return cardSheet(svc); }

// ---------- одна карточка вместо цепочки листов: статус, 1–2 шага, согласие строкой, одна главная кнопка ----------
// Состояния и адреса отдаёт сервер (messengers.card): needs_server_keys · install · consent · ready · connected · unavailable.
async function cardSheet(svc, start) {
  const cc = await part("connectcard");
  const c = card(svc), mark = (x) => `<div class="cc-st">${cc.status("off")}</div><p class="note">${esc(x)}</p>`;
  const again = c.state === "connected" && !c.shared;      // вход слетел: аккаунт есть, связи нет
  const bg = sSheet(hv("int.messengers"), c.shared ? c.title + " в пульте" : (again ? "Войти заново: " + c.title.replace(/ \(.*\)$/, "") : "Подключить " + c.title), `<div id="mcCard"></div>`, () => {}, "Закрыть");
  const box = bg.querySelector("#mcCard");
  const fld = (id, label, type, ph, hint) => `<div class="field"><label for="${id}">${label}</label><div class="inp"><input id="${id}" type="${type}" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${ph}"></div>${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
  const out = () => box.querySelector("[data-out]");
  const fail = (e) => { out().innerHTML = res("bad", "warn", esc(cc.human(e.message))); haptic("notificationOccurred", "error"); };
  const done = async () => { alive = false; bg.remove(); haptic("notificationOccurred", "success"); toast(c.title + (c.shared ? " теперь виден в пульте" : " подключён")); await load(); refresh(); if (svc === "telegram" && !st(svc).shared) manageSheet(svc, true); };
  let alive = true, agree = null;
  const watch = (every, tick) => { const loop = async () => { if (!alive || !bg.isConnected) return; try { if (await tick()) return; } catch (e) { /* ждём следующего раза */ } if (!DEMO) setTimeout(loop, every); }; setTimeout(loop, every); };
  const gone = async () => { await load(); return card(svc).state === "connected" && (await done(), true); };
  const consent = async () => {                           // общее согласие (consents.py) + выбор человека по каналу
    await (await part("connections")).agree({ what: "messenger:" + svc, title: c.title });
    if (card(svc).state === "consent") { await api("/api/messengers/consent", { svc, accepted: true }); await load(); }
  };
  const main = (id, icon, label) => `<button class="btn cc-main" id="${id}" type="button" disabled>${ic(icon)}${label}</button>`;
  const lead = () => `<div class="cc-st">${again ? '<small class="chip bad cn-st">нужен вход</small>' : cc.status("off")}</div><p class="note">${esc(c.about || "")}</p>${c.consent?.text ? `<p class="note">${esc(c.consent.text)}</p>` : ""}${spaceNote()}${cc.steps(c.steps || [])}`;
  const gate = (btn, ready) => cc.wireAgree("messenger:" + svc, btn, { id: "mcAgree", ready }).then((a) => { agree = a; return a; });
  const guard = () => agree && !agree.ok() ? (toast("Поставьте галочку «Принимаю» над кнопкой", 3500), false) : true;

  if (c.state === "unavailable") { box.innerHTML = mark(c.about); return; }
  if (c.state === "needs_server_keys") { box.innerHTML = mark("Сервер ещё не готов к Telegram: владелец пульта не добавил ключи приложения Telegram. Напишите ему — вам вводить ничего не нужно."); return; }
  if (c.state === "install") {
    const i = c.install || {};
    box.innerHTML = `${mark("Для " + c.title + " на сервере нужен компонент «" + (i.what || "") + "». Установить его может администратор.")}
      <details class="xp-cli"><summary>Команда установки (для администратора)</summary><div class="msg-cmd">${esc(i.cmd || "")}</div></details>
      <button class="btn ghost" type="button" data-copy>${ic("copy")}Скопировать команду</button>
      <button class="btn cc-main" type="button" data-again>${ic("refresh")}Проверить снова</button><div data-out></div>`;
    box.querySelector("[data-copy]").onclick = () => copyText(i.cmd || "");
    box.querySelector("[data-again]").onclick = async () => { await load(); if (card(svc).state === "install") return toast("Пока не вижу программу на сервере", 3500); bg.remove(); cardSheet(svc); };
    return;
  }

  if (c.shared) {                                            // вход уже есть у агентов: номер и код не нужны
    box.innerHTML = `<div class="cc-st"><small class="chip ok cn-st">${ic("check", "s16")}вход уже есть</small></div><p class="note">${esc(c.consent?.text || "")}</p>${cc.agreeRow("mcAgree")}${main("mcShow", "check", "Показывать в пульте")}<div data-out></div>`;
    gate($("mcShow"), () => true);
    $("mcShow").onclick = (e) => { if (!guard()) return; busy(e.currentTarget, "Подключаю…", async () => {
      try { await consent(); await done(); } catch (err) { fail(err); }
    }); };
    return;
  }

  if (svc === "telegram") {
    box.innerHTML = `${lead()}<div data-st="phone"${start === "code" ? " hidden" : ""}>${cc.phoneField("tgPhone")}<p class="note">Не сохраняется: на сервере — только последние 4 цифры.</p>
        ${cc.agreeRow("mcAgree")}${main("tgSend", "send", "Получить код")}</div>
      <div data-st="code"${start === "code" ? "" : " hidden"}>${fld("tgCode", "Код из Telegram", "text", "12345", "Код придёт в приложение Telegram (чат «Telegram») или по SMS. Никому его не пересылайте.")}
        <button class="btn cc-main" id="tgEnter" type="button">${ic("check")}Войти</button></div>
      <div data-st="pw" hidden>${fld("tgPw", "Облачный пароль Telegram", "password", "", "Включена двухэтапная проверка — нужен её пароль.")}
        <button class="btn cc-main" id="tgPass" type="button">${ic("check")}Войти</button></div><div data-out></div>`;
    const step = (x) => box.querySelectorAll("[data-st]").forEach((d) => { d.hidden = d.dataset.st !== x; });
    const val = (id) => box.querySelector("#" + id)?.value || "";
    const run = (btn, label, path, body, ok, before) => busy(btn, label, async () => {
      out().innerHTML = res("wait", "wait", "Связываюсь с Telegram…");
      try { if (before) await before(); const r = await api(path, body); box.querySelectorAll("input").forEach((x) => { x.value = ""; }); out().innerHTML = ""; await ok(r); } catch (e) { fail(e); }
    });
    const onLogin = (r) => { if (r.need === "password") { step("pw"); return box.querySelector("#tgPw")?.focus(); } return done(); };
    const tel = cc.wirePhone("tgPhone", () => agree?.sync());
    gate($("tgSend"), () => tel.valid());
    $("tgSend").onclick = (e) => {
      if (!guard()) return;
      run(e.currentTarget, "Отправляю…", "/api/messengers/tg/login", { svc, phone: tel.get() }, async (r) => { step("code"); out().innerHTML = res("ok", "check", r.sent === "sms" ? "Код отправлен по SMS." : "Код отправлен в приложение Telegram."); box.querySelector("#tgCode")?.focus(); }, consent);
    };
    $("tgEnter").onclick = (e) => run(e.currentTarget, "Проверяю…", "/api/messengers/tg/code", { svc, code: val("tgCode") }, onLogin);
    $("tgPass").onclick = (e) => run(e.currentTarget, "Проверяю…", "/api/messengers/tg/password", { svc, password: val("tgPw") }, onLogin);
    setTimeout(() => box.querySelector("input:not([hidden])")?.focus(), 60);
    return;
  }

  if (svc === "whatsapp" || svc === "maxweb") {
    const wa = svc === "whatsapp", name = wa ? "WhatsApp" : "MAX";
    const hint = wa ? "WhatsApp → Связанные устройства → Привязка устройства" : "MAX → Устройства → Привязать устройство";
    const touch = matchMedia("(pointer: coarse)").matches, here = !wa && touch && innerWidth < 700;   // код на экране того же телефона не отсканировать
    // QR — главный путь (владелец 20.12): крупный код, таймер, «отсканировано → подключено»; код с номером — запасной, ниже
    box.innerHTML = `${lead()}${here ? res("wait", "info", "Код нужно показать на другом экране. Откройте Лагоду на компьютере: «Подключения» → MAX → «Показать QR-код» — и наведите на него этот телефон.") : ""}${cc.agreeRow("mcAgree")}${main("waQr", "plus", "Показать QR-код")}
      <div data-st="qr" hidden><div id="waQrImg"></div><p class="note" id="waQrNote"></p></div><div data-out></div>
      ${wa ? `<details class="cc-adv" id="waAlt"><summary>Не получается отсканировать? Войти по коду</summary>
        <div data-st="phone">${cc.phoneField("waPhone")}<p class="note">Номер этого WhatsApp. Не сохраняется. Подходит, когда WhatsApp открыт на этом же телефоне.</p>
          <button class="btn ghost" id="waSend" type="button" disabled>${ic("send")}Получить код</button></div>
        <div data-st="pair" hidden><p class="note">Введите этот код в WhatsApp (Связанные устройства → Привязать по номеру телефона):</p><div class="msg-pair" id="waCode"></div>
          <button class="btn ghost" type="button" id="waCopy">${ic("copy")}Скопировать код</button></div></details>` : ""}`;
    const tel = wa ? cc.wirePhone("waPhone", () => sync()) : null;
    const sync = () => { $("waSend").disabled = !(tel.valid() && (!agree || agree.ok())); };
    gate($("waQr"), () => true).then(() => { if (wa) box.querySelector("#mcAgree")?.addEventListener("change", sync); });
    $("waQr").onclick = (e) => { if (!guard()) return; busy(e.currentTarget, "Готовлю код…", async () => {
      try {
        await consent();
        out().innerHTML = res("wait", "wait", "Готовлю QR-код — до 20 секунд…");
        let last = "", at = 0, seen = false;
        const tick = async () => {
          const r = await api("/api/messengers/link", { svc });
          if (r.linked) { await done(); return true; }
          if (r.scanned) { out().innerHTML = res("ok", "check", `Отсканировано — связываю с ${name}…`); $("waQrNote").textContent = ""; seen = true; return false; }
          if (r.qr && r.qr !== last) { last = r.qr; at = Date.now(); $("waQrImg").innerHTML = `<img class="msg-qr big" alt="QR-код для привязки ${name}" src="${esc(r.qr)}">${r.open && touch ? `<a class="btn ghost" href="${esc(r.open)}" target="_blank" rel="noopener">${ic("ext")}Открыть в ${name} на этом телефоне</a>` : ""}`; }
          box.querySelector("[data-st=qr]").hidden = false; $("waQr").hidden = true; box.querySelector("#mcAgreeRow").hidden = true;
          out().innerHTML = res("wait", "wait", `Жду, пока вы отсканируете код. На телефоне: ${hint}.`);
          return false;
        };
        const left = () => { const n = Math.max(0, (c.qr_ttl || 20) - Math.floor((Date.now() - at) / 1000)); const t = $("waQrNote"); if (t && last && !seen) t.textContent = n ? `Код обновится через ${n} с${wa ? " — отсканировать можно любой" : ""}` : "Обновляю код…"; };
        if (await tick()) return;
        watch((c.poll || 5) * 1000, tick);
        if (!DEMO) { const t = setInterval(() => { if (!alive || !bg.isConnected) return clearInterval(t); left(); }, 1000); } else left();
      } catch (err) { fail(err); }
    }); };
    if (wa) $("waSend").onclick = (e) => { if (!guard()) return; busy(e.currentTarget, "Готовлю код…", async () => {
      try {
        await consent();
        const r = await api("/api/messengers/pair", { svc, phone: tel.get() });
        tel.clear(); box.querySelectorAll("#waAlt [data-st]").forEach((d) => { d.hidden = d.dataset.st !== "pair"; });
        $("waCode").textContent = r.code; $("waCopy").onclick = () => copyText(r.code);
        out().innerHTML = res("wait", "wait", "Жду, пока вы введёте код в WhatsApp…"); watch(4000, gone);
      } catch (err) { fail(err); }
    }); };
    return;
  }

  if ((c.inputs || []).join() === "token") {                  // VK (сообщество), MAX (бот): токен из кабинета сервиса
    const how = (c.steps || []).map((t, i) => (i === 0 && c.url ? { text: t, link: { url: c.url, label: "Открыть инструкцию" } } : t));
    box.innerHTML = `<div class="cc-st">${cc.status("off")}</div><p class="note">${esc(c.about || "")}</p>${c.consent?.text ? `<p class="note">${esc(c.consent.text)}</p>` : ""}${cc.steps(how)}
      ${fld("msgToken", "Токен", "password", "вставьте токен", "Хранится на сервере в закрытом файле и больше нигде не показывается.")}
      ${cc.agreeRow("mcAgree")}${main("msgTokGo", "check", "Подключить")}<div data-out></div>`;
    const tok = () => box.querySelector("#msgToken").value.trim();
    gate($("msgTokGo"), () => tok().length >= 10).then(() => box.querySelector("#msgToken").addEventListener("input", () => agree.sync()));
    $("msgTokGo").onclick = (e) => { if (!guard()) return; busy(e.currentTarget, "Проверяю токен…", async () => {
      try {
        await consent();
        await api("/api/messengers/token", { svc, token: tok() });
        box.querySelector("#msgToken").value = "";
        await done();
      } catch (err) { fail(err); }
    }); };
    setTimeout(() => box.querySelector("#msgToken")?.focus(), 60);
    return;
  }

  // Signal: на этом телефоне — «Открыть в Signal»; с другого устройства — код на экране
  box.innerHTML = `${lead()}${cc.agreeRow("mcAgree")}${main("sgGo", "plus", "Привязать")}<div data-st="qr" hidden></div><div data-out></div>`;
  gate($("sgGo"), () => true);
  $("sgGo").onclick = (e) => { if (!guard()) return; busy(e.currentTarget, "Готовлю…", async () => {
    try {
      await consent();
      const tick = async () => {
        const r = await api("/api/messengers/link", { svc });
        if (r.linked) { await done(); return true; }
        const q = box.querySelector("[data-st=qr]"); q.hidden = false;
        q.innerHTML = `${r.open ? `<a class="btn cc-main" href="${esc(r.open)}">${ic("ext")}Открыть в Signal</a><p class="note">Или отсканируйте код другим устройством:</p>` : ""}<img class="msg-qr" alt="QR-код для привязки ${esc(c.title)}" src="${esc(r.qr || "")}">`;
        return false;
      };
      out().innerHTML = res("wait", "wait", "Готовлю код — до 20 секунд…");
      if (await tick()) return;
      $("sgGo").hidden = true; $("mcAgreeRow").hidden = true;     // дальше главная — «Открыть в Signal»
      out().innerHTML = res("wait", "wait", "Жду подтверждения в Signal. Код обновляется сам.");
      watch(5000, tick);
    } catch (err) { fail(err); }
  }); };
}

// «Огонёк» канала (messengers.lamp, T591 шаг 5): на связи · переподключается · нужен вход · нужно внимание — честно, по
// мосту, а не «подключено» по файлу; рядом — время последнего сообщения. Цвет — не единственный признак: слово обязательно.
const LAMP_ICON = { online: "check", reconnecting: "refresh", login: "key", attention: "warn", off: "x" };
export const ago = (t, now = Date.now() / 1000) => {
  if (!t) return "";
  const d = Math.max(0, now - t);
  return d < 90 ? "только что" : d < 3600 ? Math.round(d / 60) + " мин назад" : d < 86400 ? Math.round(d / 3600) + " ч назад"
    : new Date(t * 1000).toLocaleDateString("ru-RU", { day: "numeric", month: "long" });
};
export const lampHtml = (s) => {
  const l = s.lamp || { state: "online", label: "подключено" }, last = ago(l.last_message);
  return `<span class="lamp ${esc(l.state)}" title="${esc(l.why || "")}">${ic(LAMP_ICON[l.state] || "check", "s16")}${esc(l.label)}</span>`
    + (last ? ` · последнее: ${esc(last)}` : "");
};

// ---------- подключено: чаты для модели (Telegram) и «Отключить» ----------
async function manageSheet(svc, fresh) {
  try { await load(); } catch (e) { /* покажем то, что было */ }
  const s = st(svc), sh = !!s.shared, tg = svc === "telegram" && !sh, n = Number(s.messages || 0);
  const lp = s.lamp || {}, bad = lp.state === "attention" || lp.state === "login";
  const bg = sSheet(hv("int.messengers"), s.title, `${res(bad ? "bad" : "ok", LAMP_ICON[lp.state] || "check", lampHtml(s) + (s.who ? " · " + esc(s.who) : ""))}
    ${lp.why ? `<p class="note">${esc(lp.why)}</p>` : ""}
    ${lp.state === "attention" && svc === "whatsapp" ? `<button class="btn wide" type="button" data-reconnect>${ic("refresh")}Переподключить</button>` : ""}
    ${lp.state === "login" && svc === "maxweb" ? `<button class="btn wide" type="button" data-relogin>${ic("key")}Войти заново</button>` : ""}
    ${tg ? `<div class="section">Чаты для модели</div><p class="note">По условиям Telegram модель может читать чат, только если собеседники согласны. Отметьте такие чаты — остальные модель не увидит.</p><div class="msg-chats" data-chats>${res("wait", "wait", "Загружаю чаты…")}</div>
      <button class="btn wide" type="button" data-allow>${ic("check")}Сохранить</button>` : ""}
    <button class="btn ghost wide" type="button" data-off style="margin-top:8px">${ic("x")}Отключить</button>
    <p class="note">${sh ? "«Отключить» — пульт перестанет показывать Telegram. Вход агентов останется." : `«Отключить» стирает только вход. Накопленная переписка остаётся${n ? ` (сообщений: ${n})` : ""} — её можно стереть отдельно.`}</p>
    ${n ? `<button class="btn danger wide" type="button" data-erase style="margin-top:4px">${ic("trash")}Стереть переписку</button>` : ""}`,
    async (b) => {
      if (b.hasAttribute("data-allow")) {
        const chats = [...bg.querySelectorAll("[data-chat]:checked")].map((x) => x.dataset.chat);
        try { await api("/api/messengers/allow", { svc, chats }); toast(chats.length ? `Модели открыто чатов: ${chats.length}` : "Модели не открыт ни один чат"); bg.remove(); refresh(); }
        catch (e) { toast(e.message, 4500); }
      }
      if (b.hasAttribute("data-relogin")) { bg.remove(); return cardSheet(svc); }
      if (b.hasAttribute("data-reconnect")) {
        try { toast("Подключаюсь…", 2500); const r = await api("/api/messengers/reconnect", { svc }); bg.remove(); toast(r.open ? "WhatsApp на связи" : "Пока не вышло — вход всё ещё занят", 4500); await load(); refresh(); }
        catch (e) { toast(e.message, 5000); }
      }
      if (b.hasAttribute("data-off")) confirmDanger(sh ? `Не показывать ${s.title} в пульте? Вход агентов останется.` : `Отключить ${s.title}? Вход сотрётся, переписка останется.`, async () => {
        await api("/api/messengers/off", { svc }); bg.remove(); toast(s.title + (sh ? " больше не показывается в пульте" : " отключён, переписка осталась")); refresh();
      });
      if (b.hasAttribute("data-erase")) confirmDanger(`Стереть переписку ${s.title}? Пропадёт сообщений: ${n}, и имена чатов. Подключение останется. Вернуть нельзя.`, async () => {
        try { const r = await api("/api/messengers/history-erase", { svc, confirm: true }); bg.remove(); toast(`Стёрто сообщений: ${r.erased ?? n}`); await load(); refresh(); }
        catch (e) { toast((await part("connectcard")).human(e.message), 4500); }
      });
    });
  if (!tg) return;
  try {
    const r = await api("/api/messengers/chats", { svc }), on = new Set(r.allowed);
    bg.querySelector("[data-chats]").innerHTML = r.chats.map((c) => `<label><input type="checkbox" data-chat="${esc(c.id)}"${on.has(c.id) ? " checked" : ""}><span>${esc(c.name || c.id)}</span><small>${c.kind === "user" ? "личный" : c.kind === "group" ? "группа" : "канал"}</small></label>`).join("") || '<p class="note">Чатов нет.</p>';
  } catch (e) { bg.querySelector("[data-chats]").innerHTML = res("bad", "warn", esc(e.message)); }
  if (fresh) bg.querySelector("[data-chats]")?.scrollIntoView({ block: "nearest" });
}
