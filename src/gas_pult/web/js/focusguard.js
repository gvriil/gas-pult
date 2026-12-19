// Защищённая фокус-ссылка (GAS-90): открывается только получателю. Три шага на экране «Эта ссылка — для вас»:
// почта → код из письма → ключ входа (passkey/Face ID) того же человека. Сервер сам строит доказательство из
// проверенных кода и ключа (POST /api/focus/open с email, code, pk); сюда ничего «уже проверенного» не приходит.
// Глобальные помощники index.html: pkCall, pkRequest, pkJson, pkError, busy, FOCUS_TOKEN, ic, esc.

const bad = (el, text) => (el.innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(text)}</span></div>`);

export async function form(box) {
  const { open } = await part("focusauth");
  const post = (path, body) => open(path, { token: FOCUS_TOKEN, ...body });
  const el = document.createElement("div"); el.className = "fa-box"; box.insertBefore(el, box.querySelector("[data-fd-ask]"));
  el.innerHTML = `<div class="field"><label for="fgMail">Ваша почта</label>
    <input id="fgMail" type="email" inputmode="email" autocomplete="email" maxlength="254" placeholder="name@example.com"></div>
    <button class="btn" type="button" data-fg-send>${ic("send", "s16")}Прислать код</button><div data-fg-res></div>`;
  const send = el.querySelector("[data-fg-send]"), inp = el.querySelector("#fgMail");
  send.onclick = () => busy(send, "Отправляю…", async () => {
    const email = inp.value.trim(), res = el.querySelector("[data-fg-res]");
    if (!email) return inp.focus();
    let r; try { r = await post("/api/focus/guard/email", { email }); } catch (e) { return bad(res, e.message); }
    const opts = DEMO ? Promise.resolve({ options: {} }) : open("/api/focus/guard/options", {}).catch((e) => ({ error: e.message }));   // ключ — заранее: нажатие остаётся «живым»
    el.innerHTML = `<p class="note">${esc(r.message || "Мы отправили код на " + email + ".")}</p>
      <div class="field"><label for="fgCode">Код из письма</label>
      <input id="fgCode" class="fa-code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="000000"></div>
      <button class="btn" type="button" data-fg-ok>${ic("key", "s16")}Подтвердить ключом входа</button><div data-fg-res></div>`;
    const ok = el.querySelector("[data-fg-ok]"), code = el.querySelector("#fgCode"), res2 = el.querySelector("[data-fg-res]");
    code.focus();
    ok.onclick = () => busy(ok, "Жду ключ…", async () => {
      try {
        const o = await opts; if (o.error) throw new Error(o.error);
        const cred = await pkCall("get", pkRequest(o.options));
        await post("/api/focus/open", { privacy: true, email, code: code.value.trim(), pk: { id: o.id, credential: pkJson(cred) } });
        location.replace(location.pathname + "?focus" + (DEMO ? "&demo" : ""));
      } catch (e) { bad(res2, pkError(e)); }
    });
    code.onkeydown = (e) => { if (e.key === "Enter") ok.click(); };
  });
  inp.onkeydown = (e) => { if (e.key === "Enter") send.click(); };
}
