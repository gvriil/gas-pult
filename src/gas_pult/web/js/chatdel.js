// «Удалить» чат: понятное подтверждение перед удалением (пакет В, §6). Сам запрос — chatDelete() в ядре: после
// подтверждения она вызывается с confirmed. Что произойдёт, сказано до нажатия: корзина, срок, как вернуть; если чат
// идёт сейчас — что окно закроется. Часть, а не ядро.

export function ask(body, name, live) {
  const label = name || "чат";
  const bg = sSheet(hv("sheet.chat-delete"), `Удалить «${label}»?`, `
    <p class="note">Чат уйдёт в корзину и пропадёт из списка. Переписку можно вернуть в течение 30 дней: «⋯» → «Открыть корзину чатов» → «Вернуть».</p>
    ${live ? `<p class="note">Чат открыт в окне — окно закроется${live === "busy" ? ", идущий ответ прервётся" : ""}.</p>` : ""}
    <p class="note">Папка проекта и файлы не затрагиваются.</p>
    <button class="btn wide danger" type="button" data-cdel="1">Удалить чат</button>`, (b) => {
    if (!b.dataset.cdel) return;
    b.disabled = true; bg.remove(); chatDelete({ ...body, confirmed: true }, name);
  });
}
