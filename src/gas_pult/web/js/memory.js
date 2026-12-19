// «Что пульт помнит обо мне» (GAS-122 PR2, personal_memory.py): личные сведения человека — видно, можно исправить,
// удалить (окно подтверждения → корзина, не стирание), вернуть и выключить память. «Выключить» ничего не стирает: пульт
// перестаёт читать и записывать. Те же маршруты у владельца, участника и в пространстве.
// Агенту сведения идут при запуске чата Claude (personal_memory.flag): новые чаты — да; режимы «временный» и выше, выключенная
// память, Gemini и другие агенты — нет (так и написано в экране).

const SRC = { me: "вы написали", chat: "из чата", agent: "запомнил агент" };
const when = (t) => (t ? new Date(t * 1000).toLocaleDateString("ru-RU", { day: "numeric", month: "long" }) : "");

function field(title, text, note, ok, go) {                    // своё поле: prompt() в Telegram на iPhone ненадёжен
  const bg = document.createElement("div"); bg.className = "sheet-bg";
  bg.innerHTML = `<div class="sheet" role="dialog"><h3></h3>
    <div class="field" style="margin:4px 16px 0"><textarea id="memText" rows="3" maxlength="500" autocomplete="off"></textarea></div>
    <p class="note" style="margin:6px 16px 0"></p>
    <div class="row2"><button class="btn ghost" data-close>Отмена</button><button class="btn" id="memOk"></button></div></div>`;
  bg.querySelector("h3").textContent = title; bg.querySelector(".note").textContent = note; bg.querySelector("#memOk").textContent = ok;
  document.body.append(bg);
  const inp = bg.querySelector("#memText"); inp.value = text; setTimeout(() => inp.focus(), 50);
  const save = () => { const t = inp.value.trim().replace(/\s+/g, " "); if (!t) return; bg.remove(); go(t); };
  bg.querySelector("#memOk").onclick = save;
  inp.onkeydown = (e) => { if (e.key === "Escape") bg.remove(); else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save(); };
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) bg.remove(); });
}

const call = async (path, body) => { try { const d = await api(path, body); return d; } catch (e) { toast(e.message, 4500); return null; } };

export function rows(d, act) {
  const items = (d.items || []).map((x) => ({ icon: "pen", label: x.text, sub: [SRC[x.src] || "", when(x.at), "нажмите — исправить или удалить"].filter(Boolean).join(" · "),
    run: () => act.item(x) }));
  const trash = d.trash || [];
  return [
    { icon: d.on ? "check" : "x", label: d.on ? "Память включена" : "Память выключена",
      sub: d.on ? "нажмите, чтобы выключить: пульт перестанет читать и записывать, ничего не стирается" : "нажмите, чтобы включить: всё, что вы уже сохранили, на месте", run: act.toggle },
    { info: true, icon: "lock", label: "Кто это видит", sub: "новые чаты Claude получают эти сведения при запуске; в режимах «временный», «только проект» и «изолированный» — нет; Gemini и другие агенты их пока не получают" },
    { sep: true }, { head: "Что запомнено" },
    ...(items.length ? items : [{ info: true, icon: "chat", label: "Пока ничего", sub: d.on ? "нажмите «Запомнить» или «Запомнить это» у сообщения" : "память выключена — новое не пишется" }]),
    ...(d.on ? [{ label: "Запомнить", icon: "plus", sub: "коротко: привычка, предпочтение, факт о вас", run: act.add }] : []),
    ...(trash.length ? [{ sep: true }, { label: `Корзина: ${trash.length}`, icon: "trash", sub: "удалённое можно вернуть", run: act.trash }] : []),
  ];
}

export async function open() {
  const d = await call("/api/memory"); if (!d) return;
  const again = () => open();
  const act = {
    toggle: async () => { if (await call("/api/memory/toggle", { on: !d.on })) toast(d.on ? "Память выключена — ничего не стёрто" : "Память включена"); again(); },
    add: () => field("Запомнить", "", "До 500 знаков. Пароли и ключи не принимаются.", "Запомнить", async (text) => { if (await call("/api/memory/add", { text })) toast("Запомнено"); again(); }),
    item: (x) => sheet("Сведение", [{ info: true, icon: "chat", label: x.text },
      { label: "Исправить", icon: "pen", run: () => field("Исправить", x.text, "До 500 знаков.", "Сохранить", async (text) => { await call("/api/memory/edit", { id: x.id, text }); again(); }) },
      { label: "Удалить", icon: "trash", danger: true, sub: "уйдёт в корзину — вернуть можно", run: () => confirmDanger("Удалить из памяти?\n«" + x.text.slice(0, 120) + "»\nСведение уйдёт в корзину — вернуть можно.",
        async () => { if (await call("/api/memory/delete", { id: x.id })) toast("В корзине"); again(); }) }]),
    trash: () => sheet("Корзина памяти", [...(d.trash || []).map((x) => ({ icon: "refresh", label: x.text, sub: "нажмите, чтобы вернуть",
      run: async () => { if (await call("/api/memory/restore", { id: x.id })) toast("Возвращено"); again(); } })), { label: "Назад", icon: "chevron", run: again }]),
  };
  helpSheet("settings.memory");
  sheet("Что пульт помнит обо мне", rows(d, act), "Закрыть");
}

// «Запомнить это» у сообщения: текст — в память, одна строка подтверждения; память выключена — понятный отказ.
export async function remember(text, src = "chat") {
  const t = String(text || "").replace(/\s+/g, " ").trim().slice(0, 500);
  if (!t) return;
  if (await call("/api/memory/add", { text: t, src })) toast("Запомнено · «Настройки → Что пульт помнит обо мне»", 3500);
}
