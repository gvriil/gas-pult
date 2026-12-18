// «Вход Gemini» в пространстве (шаг 2, владелец 18.12): окно `agy login --no-browser` от пользователя пространства —
// ссылка на экране, вход Google — в своём браузере, код — в поле этого окна. Вынесено из ядра (лимит index.html).
export async function open(slug) {
  try {
    const d = await api("/api/space/agy/login", { space: slug });
    await refresh(); openSession(d.id, "screen");
    toast("Откройте ссылку из окна, войдите в Google и вставьте код в поле", 9000);
  } catch (e) { toast(e.message, 5000); }
}
