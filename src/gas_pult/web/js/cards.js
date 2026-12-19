// Карточки и строки, которые нужны редко: ошибка отправки у поля и «Чат не проснулся» (часть по требованию, #191).
// Выносим из ядра index.html: его размер ограничен (tests/test_question_buttons.py).

export function sendError(e, retry, simple) {
  const box = simple ? $("sComp") : $("composer"); if (!box) return;
  clearSendError();
  const msg = failText(e, L("send.err.net", "Не отправилось: нет связи с пультом. Текст сохранён."));
  const n = document.createElement("div"); n.className = "send-err"; n.setAttribute("role", "alert");
  n.innerHTML = `${ic("warn", "s16")}<span class="se-t"></span><button type="button" class="btn-outlined se-retry"></button>`;
  n.querySelector(".se-t").textContent = msg; n.querySelector(".se-retry").textContent = L("send.retry", "Повторить");
  n.querySelector(".se-retry").onclick = () => { clearSendError(); retry(); };
  box.before(n);
  const f = $(simple ? "sInput" : "input"); f?.addEventListener("input", clearSendError, { once: true });
}

export function wakeCard(why, id) {
  const raw = String(why || "").trim().replace(/^чат не проснулся[.:—\s-]*/i, "");
  const tech = !raw || /[\/\\]|errno|traceback|exception|exit code|код \d|\.py\b|not found|\bat \w+\(|^\W*\{/i.test(raw) || raw.length > 140;
  const human = tech ? "Не удалось запустить программу чата. Можно разбудить его снова или сменить модель." : raw.charAt(0).toUpperCase() + raw.slice(1) + (/[.!?]$/.test(raw) ? "" : ".");
  const btns = meta?.role === "viewer" ? "" : `<div class="ask-acts"><button class="btn" data-rewake="${esc(id)}">Разбудить снова</button><button class="btn ghost" data-askswitch>${esc(T("act.switch"))}</button></div>`;
  return `<div class="ask"><p class="q">${ic("warn")}<span>Чат не проснулся</span></p><p class="ask-why">${esc(human)}</p>`
    + (tech && raw ? `<details class="ask-more"><summary>Подробнее</summary><pre>${esc(raw)}</pre></details>` : "") + btns + `</div>`;
}
