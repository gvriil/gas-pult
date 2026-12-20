// «Почта» (владелец 19.12: «в один-два шага»): адрес → сервис и серверы находятся сами → пароль приложения по ссылке →
// «Подключить»: приём и отправка проверяются раздельно, письмо не уходит. Карточка на js/connectcard.js.
// Сервер — mailsetup.py (/api/mailbox*, пока только владельцу). Пароль в браузер не возвращается.

const css = document.createElement("style");
css.textContent = `
.mb-box { display: flex; align-items: center; gap: 10px; padding: 10px 0; border-bottom: 1px solid var(--border-subtle); flex-wrap: wrap; }
.mb-box > .mb-who { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.mb-box small { display: block; color: var(--text-secondary); }
.mb-chk { display: flex; flex-direction: column; gap: 4px; margin: 8px 0; }
.mb-manual { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.mb-manual .field:nth-child(odd) { grid-column: 1 / -1; }
`;
document.head.append(css);

const VALID = /^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+$/;

export async function open() {
  const cc = await part("connectcard");
  let d;
  try { d = await api("/api/mailbox"); } catch (e) { return toast(cc.human(e.message), 4000); }
  const bg = sSheet(hv("int.mail"), "Почта", `<div id="mbCard"></div>`, () => {}, "Закрыть");
  const box = bg.querySelector("#mbCard");
  const res = (kind, icon, text) => `<div class="result ${kind}">${ic(icon)}<span>${text}</span></div>`;
  const fld = (id, label, type, ph, hint) => `<div class="field"><label for="${id}">${label}</label><div class="inp"><input id="${id}" type="${type}" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${ph}"></div>${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
  const line = (name, r) => r ? `<small class="chip ${r.ok ? "ok" : "bad"}">${name}: ${r.ok ? "работает" : "не работает"}</small>` : "";
  const reload = async () => { d = await api("/api/mailbox"); paint(); };
  let det = null, agree = null, timer = 0;

  const paint = () => {
    box.innerHTML = `${d.boxes.length ? `<div class="section">Подключено</div>${d.boxes.map((b) => `<div class="mb-box"><div class="mb-who"><b>${esc(b.who)}</b>
        <small>${esc(b.host || "")}</small><div class="mb-chk">${line("Получение", b.receive)}${line("Отправка", b.send)}</div></div>
        ${b.state === "connected" ? cc.status("on") : b.state === "error" ? cc.status("err") : ""}
        <button class="btn ghost sm" type="button" data-re="${esc(b.box)}">Переподключить</button>
        <button class="btn ghost sm" type="button" data-rv="${esc(b.box)}">Отозвать</button></div>`).join("")}` : ""}
      <div class="section">${d.boxes.length ? "Ещё один ящик" : "Подключить почту"}</div>
      <p class="note">Агент читает письма и готовит ответы; отправить может только после вашего «Да». Пароль приложения — не пароль от почты: его можно отозвать в любой момент.</p>
      ${fld("mbMail", "Адрес почты", "email", "name@example.com", "")}<div id="mbDet"></div>
      <div data-out></div>`;
    box.querySelector("#mbMail").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(detect, 500); });
  };

  const detect = async () => {
    const mail = $("mbMail")?.value.trim() || "";
    if (!VALID.test(mail)) { $("mbDet").innerHTML = ""; det = null; return; }
    try { det = await api("/api/mailbox/detect", { email: mail }); } catch (e) { $("mbDet").innerHTML = res("bad", "warn", esc(cc.human(e.message))); return; }
    if (det.oauth) { $("mbDet").innerHTML = res("wait", "info", `${esc(det.title || "Этот сервис")} требует вход через Microsoft — пока недоступно. ${esc(det.note || "")}`); return; }
    const how = det.manual ? ["Не нашёл сервер почты сам — впишите адреса IMAP и SMTP (их даёт ваш почтовый сервис).", "Создайте пароль приложения у сервиса и вставьте его ниже."]
      : [{ text: `${det.title || "Почта"}: создайте пароль приложения.${det.note ? " " + det.note : ""}`, ...(det.pw_url ? { link: { url: det.pw_url, label: "Открыть страницу пароля" } } : {}) },
         "Скопируйте пароль и вставьте ниже."];
    $("mbDet").innerHTML = `${cc.steps(how)}${det.manual ? `<div class="mb-manual">${fld("mbHost", "Сервер IMAP", "text", "imap.example.com", "")}${fld("mbSmtp", "Сервер SMTP", "text", "smtp.example.com", "")}${fld("mbIp", "Порт IMAP", "text", "993", "")}${fld("mbSp", "Порт SMTP", "text", "465", "")}</div>` : ""}
      ${fld("mbPw", "Пароль приложения", "password", "", "")}${cc.agreeRow("mbAgree")}
      <button class="btn cc-main" id="mbGo" type="button" disabled>${ic("check")}Подключить</button>`;
    const ready = () => $("mbPw").value.length >= 6 && (!det.manual || ($("mbHost").value.trim() && $("mbSmtp").value.trim()));
    cc.wireAgree("connector:mail", $("mbGo"), { id: "mbAgree", ready }).then((a) => { agree = a; });
    box.querySelectorAll("#mbDet input").forEach((x) => x.addEventListener("input", () => agree?.sync()));
    $("mbGo").onclick = (e) => { if (agree && !agree.ok()) return toast("Поставьте галочку «Принимаю» над кнопкой", 3500); busy(e.currentTarget, "Проверяю приём и отправку…", connect); };
  };

  const connect = async () => {
    const out = box.querySelector("[data-out]"), body = { email: $("mbMail").value.trim(), password: $("mbPw").value };
    if (det.manual) Object.assign(body, { host: $("mbHost").value.trim(), smtp_host: $("mbSmtp").value.trim(), imap_port: Number($("mbIp").value) || 993, smtp_port: Number($("mbSp").value) || 465 });
    try {
      await (await part("connections")).agree({ what: "connector:mail", title: "Почта" });
      const r = await api("/api/mailbox/connect", body);
      $("mbPw").value = "";
      const lines = `<div class="mb-chk">${line("Получение", r.receive)}${line("Отправка", r.send)}</div>`;
      const why = [r.receive, r.send].filter((x) => x && !x.ok).map((x) => esc(x.why || "")).join("<br>");
      if (r.state === "connected") { haptic("notificationOccurred", "success"); toast("Почта подключена"); return reload(); }
      out.innerHTML = res("bad", "warn", why || esc(cc.human(r.why))) + lines;
    } catch (e) { out.innerHTML = res("bad", "warn", esc(cc.human(e.message))); haptic("notificationOccurred", "error"); }
  };

  box.addEventListener("click", async (e) => {
    const re = e.target.closest("[data-re]"), rv = e.target.closest("[data-rv]");
    if (re) busy(re, "Проверяю…", async () => { try { await api("/api/mailbox/recheck", { box: re.dataset.re }); await reload(); } catch (err) { toast(cc.human(err.message), 4000); } });
    if (rv) confirmDanger("Отозвать ящик? Пароль приложения сотрётся с сервера; письма в самой почте не тронем.", async () => { await api("/api/mailbox/revoke", { box: rv.dataset.rv }); toast("Ящик отозван"); await reload(); });
  });
  paint();
}
