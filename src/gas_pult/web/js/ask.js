// Окно подтверждения: одно на все «Удалить / Отозвать / Отключить / Выйти». Заменяет системное confirm() и окно Telegram.
// Первая строка текста — заголовок, остальное — пояснение (переносы сохраняются). Фокус — на «Отмена»: случайный Enter ничего не удалит.
export function open(text, go, opt = {}) {
  const [head, ...rest] = String(text).split("\n");
  const bg = document.createElement("div"); bg.className = "sheet-bg ask-bg";
  bg.innerHTML = `<div class="sheet ask hp" role="alertdialog" aria-modal="true" aria-labelledby="askT">
    <h4 id="askT"></h4><p class="ask-note" hidden></p>
    <div class="ask-btns"><button type="button" class="btn ghost" data-no></button><button type="button" class="btn" data-yes></button></div></div>`;
  bg.querySelector("#askT").textContent = head;
  const note = bg.querySelector(".ask-note"), more = rest.join("\n").trim();
  if (more) { note.textContent = more; note.hidden = false; }
  const no = bg.querySelector("[data-no]"), yes = bg.querySelector("[data-yes]");
  no.textContent = opt.no || "Отмена"; yes.textContent = opt.yes || "Подтвердить";
  // красная — только когда что-то удаляется или теряется (владелец 19.12); «Выйти», «Завершить» — обычная главная
  const bad = opt.danger ?? /удал|отзов|отключ|убра|отвяз|меняет/i.test(String(text));
  yes.classList.toggle("danger", bad);
  bg.addEventListener("click", (e) => {
    if (e.target === bg || e.target.closest("[data-no]")) return bg.remove();
    if (e.target.closest("[data-yes]")) { bg.remove(); go(); }
  });
  if (opt.alts?.length) {                                // необязательные ссылки под кнопками (например, «Перенести чаты…»)
    const alt = document.createElement("p"); alt.className = "ask-alt";
    for (const a of opt.alts) {
      const b = document.createElement("button"); b.type = "button"; b.className = "linkish"; b.textContent = a.label;
      b.onclick = () => { bg.remove(); a.run(); };
      alt.append(b);
    }
    bg.querySelector(".sheet").append(alt);
  }
  document.body.append(bg);
  no.focus();
}
