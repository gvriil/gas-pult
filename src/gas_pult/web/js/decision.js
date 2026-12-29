// Карточка решения (решение владельца 0012, п. 5.2) и словарь терминов (п. 5.3). Задача «Решение» (kind=decision):
// заголовок — результатом; зачем; что будет при «Да», «Нет», «Позже»; срок и цена ожидания; рекомендация агента; риск и
// можно ли отменить; доказательства — раскрываются. Кнопки: Да / Нет / Позже с датой / Доработать. Ответ пишется в задачу
// (answer, answer_at) и, если у задачи есть чат, уходит туда дословно — молчание и срок согласием не считаются.
// Термины (PR, ревью, CI…) в тексте карточки нажимаются: что это и что нужно от владельца. Часть по требованию (#191).

const tr = (ru, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : ru);   // английский режим (T517)
export const GLOSS = {
  "PR": ["предложение изменить программу (pull request)", "решить: включить после проверок или подождать"],
  "ревью": ["проверка изменения человеком перед включением", "посмотреть итог или поручить проверку штабу"],
  "CI": ["автоматические проверки при каждом изменении (тесты, оформление)", "ничего, если зелёные; красные — изменение не включаем"],
  "ветка": ["отдельная копия программы, где делают изменение, не трогая рабочую", "ничего"],
  "слить": ["включить изменение в рабочую программу", "дать «да», если от вас требуется решение"],
  "деплой": ["выкладка: изменение начинает работать у людей", "ничего; при сбое — откат одной командой"],
  "выкладка": ["изменение начинает работать у людей", "ничего; при сбое — откат одной командой"],
  "каркас": ["заготовка подключения: код есть, на настоящем сервисе не проверен (нет ключа)", "дать ключ доступа или решить «позже»"],
  "блокер": ["то, без чего работа стоит", "снять его — обычно это ваше решение или доступ"],
  "backlog": ["резерв задач на потом (в Linear)", "ничего сейчас; раз в неделю — выбрать главное"],
};
const KEYS = Object.keys(GLOSS).sort((a, b) => b.length - a.length);
const RX = new RegExp(`(^|[^\\p{L}\\d])(${KEYS.map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})(?=$|[^\\p{L}\\d])`, "giu");

export function gloss(text) {                        // экранированный текст, термины — нажимаемые
  return esc(String(text || "")).replace(RX, (m, pre, term) => {
    const key = KEYS.find((k) => k.toLowerCase() === term.toLowerCase()) || term;
    return `${pre}<button type="button" class="gl" data-gl="${esc(key)}">${term}</button>`;
  });
}

const CSS = `.dc { padding: 8px 16px 8px; } .dc .dt { margin: 0 0 10px; font-size: calc(18px * var(--fz, 1)); font-weight: 600; line-height: 1.3; color: var(--text-primary); }
.dc .dp { margin: 0 0 8px; font-size: calc(14px * var(--fz, 1)); line-height: 1.45; } .dc .dp b { color: var(--text-primary); }
.dc .ifs { display: grid; grid-template-columns: auto 1fr; gap: 6px 10px; margin: 4px 0 10px; font-size: calc(14px * var(--fz, 1)); }
.dc .ifs dt { color: var(--text-secondary); font-weight: 600; white-space: nowrap; } .dc .ifs dd { margin: 0; }
.dc .rec { margin: 8px 0 10px; padding: 10px 12px; border-radius: 12px; background: var(--bg-subtle); font-size: calc(14px * var(--fz, 1)); }
.dc details { margin: 0 0 10px; } .dc summary { cursor: pointer; font-weight: 600; min-height: 32px; }
.dc details li { margin: 4px 0; overflow-wrap: anywhere; font-size: calc(13px * var(--fz, 1)); }
.dc .ans { margin: 0 0 10px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.dc .acts { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 6px 0 8px; }
.dc .acts button { min-height: 44px; }
.dc .dt { padding-right: 124px; }                      /* T456: пилюля «Подсказать» справа не наезжает на заголовок */
.dc .acts.main { grid-template-columns: 1fr; }                        /* варианты ответа — по одному в строку, всегда на виду выше подробностей */
.dc .acts.main:has(> :nth-child(2):last-child) { grid-template-columns: 1fr 1fr; }   /* «Да / Нет» — рядом */
.dc .dc-back { display: block; min-height: 44px; margin: 0 0 4px -8px; padding: 0 8px; border: 0; background: none; color: var(--accent-primary); font: inherit; font-weight: 600; cursor: pointer; }   /* T549/T533: возврат виден сверху — внизу кнопку может обрезать */
.dc .dm { margin: 0 0 8px; font-size: calc(13px * var(--fz, 1)); color: var(--text-secondary); }
.dc .dmore { margin: 8px 0 10px; } .dc .dmore summary { min-height: 44px; display: flex; align-items: center; }
.dc .evid { margin: 0 0 8px; padding-left: 18px; }
.dc .later { display: none; gap: 8px; align-items: center; margin: 0 0 8px; } .dc .later.on { display: flex; }
.dc .later input { flex: 1; min-height: 44px; }
.gl { display: inline; padding: 0; border: 0; background: none; font: inherit; color: inherit; cursor: help;
  text-decoration: underline dotted; text-underline-offset: 3px; }`;

function css() {
  if (!document.getElementById("decCardCss")) document.head.insertAdjacentHTML("beforeend", `<style id="decCardCss">${CSS}</style>`);
}

export function glossSheet(key) {
  const g = GLOSS[key]; if (!g) return;
  sheet(key, [{ info: true, icon: "help", label: tr("Что это: ", "What it is: ") + g[0] }, { info: true, icon: "check", label: tr("Что нужно от вас: ", "What we need from you: ") + g[1] }]);
}

const ev = (s) => String(s || "").split("\n").map((x) => x.trim()).filter(Boolean).map((x) => {
  const m = x.match(/(https?:\/\/\S+)/); const label = m ? x.replace(m[1], "").replace(/[\s—–-]+$/, "").trim() || m[1] : x;
  return m ? `<li><a href="${esc(m[1])}" target="_blank" rel="noopener">${gloss(label)}</a></li>` : `<li>${gloss(x)}</li>`;
});

// T673 (UX-обзор 1.88.5): главная кнопка — только вариант, с которого НАЧИНАЕТСЯ рекомендация агента (после «рекомендую»,
// «лучше», «берите», кавычек); «Не берите 50 тысяч», «Возврат безопасен», «позже, пока нет клиента» — акцента нет: ошибочный
// акцент хуже, чем никакого. Нет однозначного варианта — все равноправны (раньше акцент всегда стоял на первом).
export function recIndex(options, rec) {
  const norm = (x) => String(x || "").toLowerCase().replace(/ё/g, "е").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  let r = norm(rec);
  for (let k = 0; k < 4; k++) r = r.replace(/^(рекомендую|рекомендация|рекомендуем|советую|предлагаю|лучше|берите|выбирайте|выберите|выбор|ответ|вариант)( |$)/, "");
  r = " " + r.trim() + " ";
  const hit = options.map((o, i) => [norm(o), i]).filter(([n]) => n && r.startsWith(" " + n + " "));
  if (!hit.length) return -1;
  const top = Math.max(...hit.map(([n]) => n.length));
  const best = hit.filter(([n]) => n.length === top);
  return best.length === 1 ? best[0][1] : -1;
}

// ctx: { set(t, upd, okText), back(), chatName(t), openChat(t), ask(title, hint, save) } — из js/tasks.js
export function open(t, ctx) {
  const dd = (v) => (ctx.day ? ctx.day(v) : v);   // T676: срок — «30 дек.», не 2026-12-30
  css();
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.tasks");
  const ifs = [[tr("Да", "Yes"), t.if_yes], [tr("Нет", "No"), t.if_no], [tr("Позже", "Later"), t.if_later]].filter(([, v]) => v);
  const evid = ev(t.evidence);
  const extra = t.clarify ? [] : (t.options || []).filter((o) => !/^(да|нет)$/i.test(String(o).trim()));   // прежние варианты
  // «нужно уточнение» — без вариантов: пояснение — «Доработать…» (уходит в задачу и в её чат), закрыть нельзя случайно
  const answered = t.answer ? `<p class="ans">${tr("Ваш ответ", "Your answer")}: «${esc(t.answer)}»${t.answer_at ? " · " + esc(dd(String(t.answer_at).slice(0, 10)) + String(t.answer_at).slice(10, 16).replace(" ", ", ")) : ""}</p>` : "";
  const ST = { todo: tr("новая", "new"), doing: tr("в работе", "in progress"), waiting: tr("ждёт вас", "waiting for you"), done: tr("готово", "done") };
  const mline = [ST[t.status] || t.status, t.due && tr("до ", "by ") + esc(dd(t.due)), t.chat_now && tr("из чата «", "from chat “") + esc(ctx.chatName(t)) + tr("»", "”")].filter(Boolean);
  const more = [t.why && `<p class="dp"><b>${tr("Зачем", "Why")}:</b> ${gloss(t.why)}</p>`,
    ifs.length && `<dl class="ifs">${ifs.map(([k, v]) => `<dt>${tr("Если", "If")} «${k}»</dt><dd>${gloss(v)}</dd>`).join("")}</dl>`,
    (t.wait || t.due) && `<p class="dp"><b>${tr("Срок и цена ожидания", "Deadline and cost of waiting")}:</b> ${[t.due && tr("до ", "by ") + esc(dd(t.due)), t.wait && gloss(t.wait)].filter(Boolean).join(" · ")}</p>`,
    t.risk && `<p class="dp"><b>${tr("Риск", "Risk")}:</b> ${gloss(t.risk)}</p>`, t.undo && `<p class="dp"><b>${tr("Можно ли отменить", "Can it be undone")}:</b> ${gloss(t.undo)}</p>`,
    evid.length && `<ul class="evid">${evid.join("")}</ul>`].filter(Boolean);
  const pick = recIndex(extra, t.recommend);
  const yn = (i => i < 0 ? -1 : i % 2)(recIndex(["Да", "Нет", "Yes", "No"], t.recommend));   // Да/Нет: акцент — по рекомендации (T673)
  // T476 (UX-обзор 1.35.0): наверху — название, статус, вопрос, рекомендация и сами кнопки ответа; подробности — под раскрывашкой.
  // Есть свои варианты ответа — «Да / Нет» не показываем (они конфликтовали с вариантами цены); липкой панели нет.
  const answers = t.clarify ? "" : extra.length ? extra.map((o, i) => `<button class="btn${i === pick ? "" : " ghost"}" data-o="${i}">${esc(o)}</button>`).join("")   // T673: акцент — только у рекомендованного
    : `<button class="btn${yn === 0 ? "" : " ghost"}" data-a="yes">${tr("Да", "Yes")}</button><button class="btn${yn === 1 ? "" : " ghost"}" data-a="no">${tr("Нет", "No")}</button>`;
  bg.innerHTML = `<div class="sheet" role="dialog" aria-label="${tr("Решение", "Decision")}"><div class="dc">
    <button type="button" class="dc-back" data-a="back">← ${tr("К списку задач", "Back to tasks")}</button>
    <div class="dt" role="heading" aria-level="2">${gloss(t.title)}</div>
    <p class="dm">${mline.join(" · ")}</p>
    ${t.question && t.question !== t.title ? `<p class="dp">${gloss(t.question)}</p>` : ""}
    ${t.recommend ? `<div class="rec"><b>${tr("Рекомендация агента", "Agent recommendation")}:</b> ${gloss(t.recommend)}</div>` : ""}
    ${answered}
    ${t.clarify ? `<div class="rec"><b>${tr("Нужно уточнение", "Clarification needed")}:</b> ${gloss(t.clarify)}</div>` : ""}
    <div class="acts main">${answers}</div>
    <div class="acts"><button class="btn ghost" data-a="later">${tr("Позже…", "Later…")}</button><button class="btn ghost" data-a="rework">${tr("Доработать…", "Rework…")}</button></div>
    <div class="later"><input type="date" aria-label="${tr("Вернуться к решению", "Return to the decision")}"><button class="btn" data-a="later-ok">${tr("Отложить", "Postpone")}</button></div>
    ${more.length ? `<details class="dmore"><summary>${tr("Подробности", "Details")}${evid.length ? ` · ${tr("Доказательства", "Evidence")} (${evid.length})` : ""}</summary>${more.join("")}</details>` : ""}
    <p class="note">${t.chat_now ? tr("Ответ уйдёт в чат «", "The answer goes to chat “") + esc(ctx.chatName(t)) + tr("» дословно.", "” verbatim.") : tr("Чата у решения нет — ответ запишется в задачу.", "This decision has no chat — the answer is saved in the task.")}</p>
  </div>
  ${t.chat_now ? `<button class="cancel" data-a="chat">${tr("Открыть чат", "Open chat")} «${esc(ctx.chatName(t))}»</button>` : ""}
</div>`;
  document.body.append(bg);
  const now = () => new Date().toISOString().slice(0, 16).replace("T", " ");
  const say = async (text, upd, ok) => {
    try {
      if (t.chat_now) await api("/api/send", { w: t.chat_now, text });
      bg.remove(); await ctx.set(t, { answer: text, answer_at: now(), ...upd }, ok);
    } catch (e) { toast(tr("Не отправлено: ", "Not sent: ") + e.message, 5000); }
  };
  bg.addEventListener("click", (e) => {
    if (e.target === bg) return bg.remove();
    const gl = e.target.closest(".gl"); if (gl) return glossSheet(gl.dataset.gl);
    const o = e.target.closest("[data-o]"); if (o) return say(extra[+o.dataset.o], { status: "done" }, tr("Ответ записан", "Answer saved"));
    const b = e.target.closest("[data-a]"); if (!b) return;
    const a = b.dataset.a;
    if (a === "back") { bg.remove(); return ctx.back(); }
    if (a === "chat") { bg.remove(); return ctx.openChat(t); }
    if (a === "yes") return say("Да", { status: "done" }, tr("Ответ «Да» записан", "Answer “Yes” saved"));
    if (a === "no") return say("Нет", { status: "done" }, tr("Ответ «Нет» записан", "Answer “No” saved"));
    if (a === "later") { const l = bg.querySelector(".later"); l.classList.add("on"); l.querySelector("input").focus(); return; }
    if (a === "later-ok") {
      const d = bg.querySelector(".later input").value;
      if (!d) return toast(tr("Выберите дату — «позже» без даты не записываем", "Pick a date — “later” needs a date"), 3500);
      return say("Позже, вернуться " + d, { due: d, status: "todo" }, tr("Отложено до ", "Postponed until ") + d);
    }
    if (a === "rework") {                              // своё поле: prompt() в Telegram на iPhone ненадёжен
      bg.remove();
      return ctx.ask(tr("Что доработать?", "What to rework?"), tr("Ответ уйдёт агенту дословно", "Sent to the agent verbatim"), (txt) => say("Доработать: " + txt, { status: "doing" }, tr("Отправлено на доработку", "Sent for rework")));
    }
  });
}
