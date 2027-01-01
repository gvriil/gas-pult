// «Подключить почту или мессенджер» в простом режиме (отчёт «два нажатия» 25.11; штаб — вариант А). Настройки →
// этот пункт: у владельца пульта — сразу мессенджеры (их форма — js/messengers.js), почта — в полных «Подключениях».
// У человека пространства подключения ставит администратор пространства: кнопка «Попросить администратора» — задача
// ему (отзыв, feedback.py). Чужие пароли не храним; ресурсы владельца человеку не называем. Часть по требованию (#191).
export async function open() {
  const owner = CHAN();            // свои каналы — у владельца, участника и админа (T397)
  if (owner) {
    const bg = sSheet("simple.settings", T("s.conn.title"), `<p class="s-lbl">${esc(T("s.conn.msg"))}</p><div id="sConnMsg"></div>
      <p class="s-lbl">${esc(T("s.conn.mail"))}</p><p class="note" id="sConnMailOn" hidden></p><div class="scn-opts"><button class="btn ghost" type="button" data-mail="1">${ic("mail")}<span>${esc(T("s.conn.mail.btn"))}</span></button></div>`);
    // почта — тут же, без перехода в полный режим (T426); шторка закрывается, чтобы не было двух окон друг на друге (T445)
    bg.querySelector("[data-mail]").onclick = () => { bg.remove(); part("mailbox").then((m) => m.open()); };
    api("/api/mailbox").then((d) => {                   // уже подключённый ящик виден сразу (T445)
      const who = (d.boxes || []).map((b) => b.who).filter(Boolean); if (!who.length) return;
      const n = bg.querySelector("#sConnMailOn"); n.hidden = false; n.textContent = T("s.conn.mail.on", { n: who.join(", ") });
      bg.querySelector("[data-mail] span").textContent = T("s.conn.mail.more");
    }).catch(() => { /* список — не главное: кнопка остаётся */ });
    try { (await part("messengers")).section(bg.querySelector("#sConnMsg")); } catch (e) { const m = bg.querySelector("#sConnMsg"); if (m) m.innerHTML = `<p class="note">Мессенджеры не загрузились. ${esc(errText(e, "Сбой"))}</p>`; }
    return;
  }
  sSheet("simple.settings", T("s.conn.title"), `<p class="note">${esc(T("s.conn.admin"))}</p>
    ${FOCUS ? "" : `<p class="s-lbl">${esc(LT("s.conn.pick", "Что подключить?"))}</p><div class="scn-opts" role="group">${[["Почта", "mail"], ["Telegram", ""], ["WhatsApp", ""], ["Другое", "other"]].map(([x, k]) => `<button class="scn-opt" type="button" data-svc="${x}" aria-pressed="false">${k ? esc(LL("s.svc." + k, x)) : x}</button>`).join("")}</div>
    <div class="scn-opts"><button class="btn ghost" type="button" data-ask="1">${ic("mail")}<span>${esc(T("s.conn.ask"))}</span></button></div>`}`,
  async (b, bg) => {
    const sv = b.closest("[data-svc]");                // T708: сначала выбрать, что подключить, — заявка сразу понятна
    if (sv) { const on = sv.getAttribute("aria-pressed") !== "true"; sv.setAttribute("aria-pressed", String(on)); sv.classList.toggle("on", on); return; }
    if (!b.dataset.ask) return;
    const picked = [...bg.querySelectorAll("[data-svc].on")].map((x) => x.dataset.svc);
    b.disabled = true;
    try {
      await api("/api/feedback", { text: T("s.conn.ask.text") + (picked.length ? " Нужно подключить: " + picked.join(", ") + "." : ""), screen: "простой режим · подключения" });
      bg.remove(); toast(T("s.conn.asked"), 3500);
    } catch (e) { b.disabled = false; toast(errText(e, "Не получилось"), 4000); }
  });
}
