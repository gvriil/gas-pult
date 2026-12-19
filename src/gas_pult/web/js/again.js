// «Ответить ещё раз» (GAS-122 PR3c, docs/MEMORY-MATRIX.md §11): агент отвечает заново на то же сообщение. Повтор не должен
// молча повторить письмо, отправку, удаление или правку: перед отправкой смотрим, что агент сделал в последнем ходе
// (GET /api/retry/check, external.py), и если что-то было — даём выбор: «Только текстом» (жёстко: режим чата «Только текст»,
// инструментов нет — PR3d) или «Попросить не повторять» (мягко: запрет в тексте, гарантировать пульт не может). Старый ответ остаётся в ленте, новый — следом.

export const ASK = (prompt, hard = false) => "Ответь ещё раз на моё последнее сообщение" + (prompt ? ": «" + prompt + "»" : "") +
  " — заново, другими словами. " + (hard ? "Инструменты сейчас выключены (режим «Только текст»): "
    : "Действия вовне и правки (отправить, создать, удалить, изменить) НЕ повторяй: если они нужны, скажи, какие именно, " +
      "и жди моего «да». ") + "Перепиши только ответ текстом.";

export const warning = (d) => {
  const lines = [];
  if (d.external?.length) lines.push("Уже сделано вовне:", ...d.external.map((x) => "• " + x));
  if (d.files?.length) lines.push("Правки файлов:", ...d.files.map((x) => "• " + x));
  return lines.join("\n");
};

export async function again(s) {
  let d;
  try { d = await api("/api/retry/check?w=" + encodeURIComponent(s.id)); } catch (e) { return toast("Не вышло: " + e.message, 4500); }
  if (!d.supported) return toast("У этого агента «Ответить ещё раз» пока недоступно", 4500);
  const go = async () => {
    try { await api("/api/send", { w: s.id, text: ASK(d.prompt), id: Math.random().toString(16).slice(2, 14) }); toast("Прошу ответить ещё раз", 3000); await refresh(); }
    catch (e) { toast("Не вышло: " + e.message, 5000); }
  };
  if (!d.external?.length && !d.files?.length) return go();
  // Жёстко: чат перезапускается в режиме «Только текст» (инструментов нет), переписка та же; обычный режим — «⋯» → «Режим чата».
  const hard = async () => {
    try {
      const r = await api("/api/chat/mode", { w: s.id, mode: "text_only" });
      await refresh(); await openSession(r.id || s.id);
      $("input").value = ASK(d.prompt, true); grow(); await sendText();
      toast("Режим «Только текст»: вернуть обычный — «⋯» → «Режим чата»", 6000);
    } catch (e) { toast("Не вышло: " + e.message, 5000); }
  };
  sheet("Повторить ответ?", [
    { info: true, icon: "warn", label: "Агент уже делал в этом ходе", sub: warning(d).replace(/\n/g, " ") },
    { label: "Только текстом — инструментов нет", icon: "lock", run: hard,
      sub: "чат перезапустится в режиме «Только текст»: повторить действие агент не сможет; обычный режим — «⋯» → «Режим чата»" },
    { label: "Попросить не повторять действия", icon: "chat", run: go,
      sub: "агент получит запрет, но гарантировать это пульт пока не может" }], "Отмена");
}

// «Только текст» → обычный: тот же вызов, что в «⋯» → «Режим чата»; чат перезапускается с --resume, переписка та же.
export async function backToNormal(s) {
  if (!s) return;
  try {
    const r = await api("/api/chat/mode", { w: s.id, mode: "normal" });
    toast("Обычный режим вернулся — чат перезапущен, переписка та же", 3500); await refresh(); if (r.id) await openSession(r.id);
  } catch (e) { toast("Не вышло: " + e.message, 5000); }
}
