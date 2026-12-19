// «Ответить ещё раз» (GAS-122 PR3c, docs/MEMORY-MATRIX.md §11): агент отвечает заново на то же сообщение. Повтор не должен
// молча повторить письмо, отправку, удаление или правку: перед отправкой смотрим, что агент сделал в последнем ходе
// (GET /api/retry/check, external.py), и если что-то было — спрашиваем в окне подтверждения. Запрет повторять действия —
// в тексте поручения агенту; жёсткого запрета пульт пока дать не может — об этом сказано в окне (следующий шаг — отключить
// инструменты на один ход). Старый ответ остаётся в ленте, новый — следом.

export const ASK = (prompt) => "Ответь ещё раз на моё последнее сообщение" + (prompt ? ": «" + prompt + "»" : "") + " — заново, другими словами. " +
  "Действия вовне и правки (отправить, создать, удалить, изменить) НЕ повторяй: если они нужны, скажи, какие именно, и жди моего «да». " +
  "Перепиши только ответ текстом.";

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
  confirmDanger("Повторить только ответ?\n" + warning(d) + "\n\nАгент получит запрет повторять эти действия, но гарантировать это пульт пока не может.",
    go, { yes: "Повторить только ответ", no: "Отмена", danger: false });
}
