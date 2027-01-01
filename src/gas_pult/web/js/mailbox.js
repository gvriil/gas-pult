// «Почта» (владелец 19.12: «в один-два шага»): адрес → сервис и серверы находятся сами → пароль приложения по ссылке →
// «Подключить»: приём и отправка проверяются раздельно, письмо не уходит. Карточка на js/connectcard.js.
// Сервер — mailsetup.py (/api/mailbox*, пока только владельцу). Пароль в браузер не возвращается.

const css = document.createElement("style");
css.textContent = `
.mb-box { display: flex; align-items: center; gap: 10px; padding: 10px 0; border-bottom: 1px solid var(--border-subtle); flex-wrap: wrap; }
.mb-box > .mb-who { flex: 1 0 100%; min-width: 0; overflow-wrap: anywhere; }
.mb-box small { display: block; color: var(--text-secondary); }
.mb-chk { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }
.mb-prov { border: 0; padding: 0; margin: 12px 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; }
.mb-prov legend { font-weight: 600; margin-bottom: 8px; }
.mb-prov label { display: flex; align-items: center; gap: 10px; min-height: 44px; padding: 6px 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md, 8px); cursor: pointer; }
.mb-prov label:has(:checked) { border-color: var(--text-primary); }
.mb-prov input { width: 20px; height: 20px; flex: none; margin: 0; }
.mb-prov:has(.mb-pv) { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.mb-prov legend { grid-column: 1 / -1; }
.mb-prov .mb-pv { justify-content: flex-start; gap: 10px; margin: 0; padding: 0 10px; }
.mb-prov .mb-pv .mono { flex: none; width: 28px; max-width: 28px; height: 28px; min-width: 28px; font-size: 14px; }
.mb-back { margin: 0 0 4px; }
.mb-manual { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.mb-manual .field:nth-child(odd) { grid-column: 1 / -1; }
`;
document.head.append(css);

const tr = (ru, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : ru);   // английский режим (T445)
const VALID = /^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+$/;

export async function open(pv = "") {                  // pv — сразу к поставщику («Apple» → «Почта iCloud»)
  const [cc] = await Promise.all([part("connectcard"), ensureLogos()]);
  let d;
  try { d = await api("/api/mailbox"); } catch (e) { return toast(cc.human(e.message), 4000); }
  const bg = sSheet(hv("int.mail"), tr("Почта", "Email"), `<div id="mbCard"></div>`, () => {}, tr("Закрыть", "Close"));
  const box = bg.querySelector("#mbCard"), up = bg.querySelector(".sback"), only = (x) => { if (up) up.hidden = x; };   // «Назад» на экране одна
  const res = (kind, icon, text) => `<div class="result ${kind}">${ic(icon)}<span>${text}</span></div>`;
  const fld = (id, label, type, ph, hint, ac = "off") => `<div class="field"><label for="${id}">${label}</label><div class="inp"><input id="${id}" type="${type}" autocomplete="${ac}" autocapitalize="off" spellcheck="false" placeholder="${ph}"></div>${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
  // сервер отдаёт итог проверки по-разному: списком ящиков — true/false, сразу после проверки — {ok, why}
  const okOf = (r) => r === true || r?.ok === true;
  const line = (name, r) => r != null ? `<small class="chip ${okOf(r) ? "ok" : "bad"}">${name}: ${okOf(r) ? tr("работает", "works") : tr("не работает", "not working")}</small>` : "";
  const reload = async () => { d = await api("/api/mailbox"); paint(); };
  let det = null, detFor = "", agree = null, timer = 0, seq = 0;

  const paint = () => {
    box.innerHTML = `${d.boxes.length ? `<div class="section">${tr("Подключено", "Connected")}</div>${d.boxes.map((b) => `<div class="mb-box"><div class="mb-who"><b>${esc(b.who)}</b>
        <small>${esc(b.host || "")}</small><div class="mb-chk">${line(tr("Получение", "Receiving"), b.receive)}${line(tr("Отправка", "Sending"), b.send)}</div></div>
        ${b.state === "connected" ? cc.status("on") : b.state === "error" ? cc.status("err") : ""}
        <button class="btn ghost sm" type="button" data-re="${esc(b.box)}">${tr("Переподключить", "Reconnect")}</button>
        <button class="btn ghost sm" type="button" data-rv="${esc(b.box)}">${tr("Отозвать", "Revoke")}</button></div>`).join("")}` : ""}
      <div class="section">${d.boxes.length ? tr("Ещё один ящик", "Another mailbox") : tr("Подключить почту", "Connect email")}</div>
      <p class="note">${tr("Агент читает письма и готовит ответы; отправить может только после вашего «Да». Пароль приложения — не пароль от почты: его можно отозвать в любой момент.", "The agent reads email and drafts replies; it can send only after you press “Yes”. An app password is not your email password: you can revoke it at any time.")}</p>
      ${step1()}
      <div id="mbForm"></div><div data-out></div>`;
    det = null; detFor = ""; only(false);
  };
  // Шаг 1 — «Чья почта?»: логотипы поставщиков; шаг 2 — адрес и пароль приложения со ссылкой на нужную страницу (серверы и порты не показываем)
  const PROV = [["gmail", "Gmail", "gmail.com"], ["yandex", "Яндекс", "yandex.ru"], ["mailru", "Mail.ru", "mail.ru"], ["icloud", "iCloud", "icloud.com"],
    ["yahoo", "Yahoo", "yahoo.com"], ["outlook", "Outlook", "outlook.com"], ["custom", tr("Свой домен", "Own domain"), ""]];
  const step1 = () => `<fieldset class="mb-prov" id="mbWho"><legend>${tr("Чья почта?", "Whose email?")}</legend>${PROV.map(([id, t]) =>
    `<button type="button" class="btn ghost mb-pv" data-pv="${id}">${mono(t, id)}${esc(t)}</button>`).join("")}</fieldset>`;
  let draft = "";
  const form = (pv, direct) => {
    const own = direct && up; only(!own);                    // пришли сразу к поставщику — «Назад» ведёт в прежний лист
    const [, title, dom] = PROV.find((x) => x[0] === pv);
    box.querySelector("#mbWho").hidden = true; det = null; detFor = ""; agree = null; seq++;
    $("mbForm").innerHTML = `${own ? "" : `<button type="button" class="btn ghost mb-back" data-mbback>${ic("back", "s16")}${tr("Назад", "Back")}</button>`}
      <div class="section">${esc(title)}</div>
      ${fld("mbMail", tr("Адрес почты", "Email address"), "email", dom ? `name@${dom}` : "name@company.ru", "", "email")}
      <button class="btn cc-main" id="mbNext" type="button"${dom ? " hidden" : ""}>${tr("Далее", "Next")}</button><div id="mbDet"></div>`;
    const inp = $("mbMail"), next = $("mbNext");
    inp.value = draft;                                       // введённое не теряется при «Назад» и обратно; пароль не запоминаем
    inp.addEventListener("input", () => { draft = inp.value; clearTimeout(timer); timer = setTimeout(() => detect(false), 700); });
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); next.click(); } });
    next.onclick = () => { clearTimeout(timer); busy(next, tr("Ищу сервер почты…", "Looking for the mail server…"), () => detect(true)); };
    if (dom) detect(true, "", "x@" + dom);                   // шаги и поле пароля — сразу, с ссылкой на страницу пароля приложения
    else if (VALID.test(draft)) detect(true);
  };
  const back = () => { only(false); box.querySelector("#mbWho").hidden = false; $("mbForm").innerHTML = ""; det = null; detFor = ""; };
  const domOf = (m) => m.split("@")[1]?.toLowerCase() || "";
  const detect = async (asked, service = "", sample = "") => {
    const mail = sample || $("mbMail")?.value.trim() || "";
    if (!VALID.test(mail)) { if (asked) { $("mbDet").innerHTML = res("bad", "warn", tr("Впишите адрес целиком, например name@yandex.ru", "Enter the full address, for example name@gmail.com")); det = null; detFor = ""; } return; }
    if (det && domOf(mail) === detFor && !service) return;            // тот же сервис: поля и введённый пароль остаются
    const my = ++seq; let got;
    try { got = await api("/api/mailbox/detect", { email: mail, ...(service ? { service } : {}) }); } catch (e) { if (asked && my === seq) $("mbDet").innerHTML = res("bad", "warn", esc(cc.human(e.message))); return; }
    if (my !== seq || !$("mbDet") || (!asked && (got.service === "custom" || domOf($("mbMail").value.trim()) !== domOf(mail)))) return;
    if (sample && got.ask) return askProvider(got);
    if (got.ask) return askProvider(got);
    det = got; detFor = domOf(mail); $("mbNext").hidden = true;
    if (det.oauth) { $("mbDet").innerHTML = res("wait", "info", `${esc(det.title || tr("Этот сервис", "This service"))} ${tr("требует вход через Microsoft — пока недоступно.", "needs a Microsoft sign-in — not available yet.")} ${esc(det.note || "")}`); return; }
    const how = det.manual ? [tr("Не нашёл сервер почты сам — впишите адреса IMAP и SMTP (их даёт ваш почтовый сервис).", "Could not find the mail server — enter the IMAP and SMTP addresses (your email provider gives them)."), tr("Создайте пароль приложения у сервиса и вставьте его ниже.", "Create an app password at the provider and paste it below.")]
      : [{ text: `${det.title || tr("Почта", "Email")}: ${det.plain ? tr("нужен пароль этого ящика.", "use the password of this mailbox.") : tr("создайте пароль приложения.", "create an app password.")}${det.note ? " " + det.note : ""}`, ...(det.pw_url ? { link: { url: det.pw_url, label: tr("Открыть страницу пароля", "Open the password page") } } : {}) },
         det.plain ? tr("Впишите его ниже.", "Enter it below.") : tr("Скопируйте пароль и вставьте ниже.", "Copy the password and paste it below.")];
    $("mbDet").innerHTML = `${cc.steps(how)}${det.manual ? `<div class="mb-manual">${fld("mbHost", tr("Сервер IMAP", "IMAP server"), "text", "imap.example.com", "")}${fld("mbSmtp", tr("Сервер SMTP", "SMTP server"), "text", "smtp.example.com", "")}${fld("mbIp", "Порт IMAP", "text", "993", "")}${fld("mbSp", "Порт SMTP", "text", "465", "")}</div>` : ""}
      ${fld("mbPw", det.plain ? tr("Пароль ящика", "Mailbox password") : tr("Пароль приложения", "App password"), "password", "", "")}${cc.agreeRow("mbAgree")}
      <button class="btn cc-main" id="mbGo" type="button" disabled>${ic("check")}${tr("Подключить", "Connect")}</button>`;
    const ready = () => $("mbPw").value.length >= 6 && (!det.manual || ($("mbHost").value.trim() && $("mbSmtp").value.trim()));
    cc.wireAgree("connector:mail", $("mbGo"), { id: "mbAgree", ready }).then((a) => { agree = a; });
    box.querySelectorAll("#mbDet input").forEach((x) => x.addEventListener("input", () => agree?.sync()));
    if (asked) box.querySelector("#mbDet input:not([type=checkbox])")?.focus();
    $("mbGo").onclick = (e) => { if (agree && !agree.ok()) return toast(tr("Поставьте галочку «Принимаю» над кнопкой", "Tick “I agree” above the button"), 3500); busy(e.currentTarget, tr("Проверяю приём и отправку…", "Checking receiving and sending…"), connect); };
  };

  // Свой домен: человек отмечает поставщика (по MX домена он уже отмечен) — серверы и порты вводить не нужно
  const askProvider = (g) => {
    det = null; detFor = "";
    const opt = (id, title) => `<label><input type="radio" name="mbProv" value="${esc(id)}"${id === g.guess ? " checked" : ""}><span>${esc(title)}</span></label>`;
    $("mbNext").hidden = true;
    $("mbDet").innerHTML = `<fieldset class="mb-prov"><legend>${tr("У кого почта вашего домена?", "Who hosts your domain email?")}</legend>
      ${g.choices.map((c) => opt(c.id, c.title)).join("")}${opt("other", tr("Другой — найти или ввести серверы", "Other — find or enter servers"))}</fieldset>
      <p class="note">${g.guess ? tr("Отметили сами по настройкам домена. Не так — выберите другого.", "Marked from the domain settings. Pick another if it is wrong.") : tr("Не знаете — спросите того, кто настраивал почту.", "Not sure? Ask whoever set the email up.")}</p>
      <button class="btn cc-main" id="mbProvGo" type="button"${g.guess ? "" : " disabled"}>${tr("Продолжить", "Continue")}</button>`;
    const go = $("mbProvGo"), picked = () => box.querySelector('[name="mbProv"]:checked')?.value || "";
    box.querySelectorAll('[name="mbProv"]').forEach((x) => x.addEventListener("change", () => { go.disabled = false; }));
    go.onclick = () => busy(go, tr("Минуту…", "One moment…"), () => detect(true, picked()));
  };

  const connect = async () => {
    const out = box.querySelector("[data-out]"), body = { email: $("mbMail").value.trim(), password: $("mbPw").value, ...(det.own ? { service: det.service } : {}) };
    if (domOf(body.email) !== detFor) { await detect(true); return; }      // адрес уже от другого сервиса — сначала его поля
    if (det.manual) Object.assign(body, { host: $("mbHost").value.trim(), smtp_host: $("mbSmtp").value.trim(), imap_port: Number($("mbIp").value) || 993, smtp_port: Number($("mbSp").value) || 465 });
    try {
      await (await part("connections")).agree({ what: "connector:mail", title: "Почта" });
      const r = await api("/api/mailbox/connect", body);
      $("mbPw").value = "";
      const lines = `<div class="mb-chk">${line(tr("Получение", "Receiving"), r.receive)}${line(tr("Отправка", "Sending"), r.send)}</div>`;
      const why = [r.receive, r.send].filter((x) => x && !x.ok).map((x) => esc(x.why || "")).join("<br>");
      if (r.state === "connected") { haptic("notificationOccurred", "success"); toast(tr("Почта подключена", "Email connected")); return reload(); }
      out.innerHTML = res("bad", "warn", why || esc(cc.human(r.why))) + lines;
    } catch (e) { out.innerHTML = res("bad", "warn", esc(cc.human(e.message))); haptic("notificationOccurred", "error"); }
  };

  box.addEventListener("click", async (e) => {
    const pv = e.target.closest("[data-pv]"); if (pv) return form(pv.dataset.pv);
    if (e.target.closest("[data-mbback]")) return back();
    const re = e.target.closest("[data-re]"), rv = e.target.closest("[data-rv]");
    if (re) busy(re, tr("Проверяю…", "Checking…"), async () => { try { await api("/api/mailbox/recheck", { box: re.dataset.re }); await reload(); } catch (err) { toast(cc.human(err.message), 4000); } });
    if (rv) confirmDanger(tr("Отозвать ящик? Пароль приложения сотрётся с сервера; письма в самой почте не тронем.", "Revoke the mailbox? The app password is erased from the server; emails in the mailbox itself stay."), async () => { await api("/api/mailbox/revoke", { box: rv.dataset.rv }); toast(tr("Ящик отозван", "Mailbox revoked")); await reload(); });
  });
  paint(); if (pv) form(pv, true);
}
