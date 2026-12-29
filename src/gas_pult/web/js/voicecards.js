// Голос: карточки («Голос» в «Подключениях», шторка по долгому нажатию у «Прослушать»). Вынесено из index.html (потолок размера
// ядра; образец — sheets.js): грузится при первом показе, в ядре остались заглушки renderVoice / openVoiceSheet и `vcards`.
// ---------- голос: карточки (экран «Голос», шторка по долгому нажатию у ответа) ----------
let vPlaying = null, vWait = null;   // что сейчас слушаем (vcards — в ядре: { cards, current, can_choose } из /api/voice/cards)
const vAudio = new Audio();                         // «Послушать» — свой плеер: озвучку ответа не трогает
function voiceGrid() {
  if (!vcards) return '<div class="empty">Загружаю голоса…</div>';
  // Голос без карточки (Piper — выбран раньше или запасной) продолжает читать: пишем об этом строкой под карточками.
  const fb = vcards.fallback ? `<div class="hint vfb">Сейчас ответы читает запасной голос сервера — ${esc(vcards.fallback)}.${vcards.can_choose && vcards.cards.some((c) => c.ok) ? " Выберите голос выше." : ""}</div>` : "";
  if (!vcards.cards.length) return fb || '<div class="empty">Голоса не установлены: gas-pult voices install irina</div>';
  return `<div class="vgrid">${vcards.cards.map((c) => {
    const on = c.ok && c.id === vcards.current, sub = (c.ok ? c.kind : c.why + (c.install ? " · нажмите — команда" : "")) + (c.demo ? " · демо" : "");
    return `<div class="vcard ${on ? "on" : ""} ${c.ok ? "" : "off"}">
      <button class="vpick" data-vpick="${esc(c.id)}" aria-pressed="${on}"><span><b>${esc(c.name)}</b><small>${esc(sub)}</small></span>${on ? ic("check") : ""}</button>
      ${c.ok ? `<button class="vplay ${vWait === c.id ? "wait" : ""}" data-vplay="${esc(c.id)}" aria-label="Послушать: ${esc(c.name)}">${ic(vPlaying === c.id && vWait !== c.id ? "pause" : "play", "s16")}</button>` : ""}
    </div>`; }).join("")}</div>${fb}`;
}
function paintVoiceGrids() { document.querySelectorAll("[data-vgrid]").forEach((el) => { el.innerHTML = voiceGrid(); }); }
function stopPreview() { vAudio.pause(); vPlaying = vWait = null; paintVoiceGrids(); }
vAudio.addEventListener("ended", stopPreview);
async function previewVoice(id) {
  if (vPlaying === id) return stopPreview();
  vAudio.pause(); if (!player().paused) player().pause();
  vPlaying = vWait = id; paintVoiceGrids();
  try {
    const blob = DEMO ? demoTone(1.5) : await api("/api/voice/preview?id=" + encodeURIComponent(id));
    if (vPlaying !== id) return;                    // пока готовили — нажали другой
    if (vAudio.src) URL.revokeObjectURL(vAudio.src);
    vAudio.src = URL.createObjectURL(blob); vWait = null; paintVoiceGrids();
    await vAudio.play();
  } catch (e) { if (vPlaying === id) stopPreview(); if (e.name !== "AbortError") toast("Послушать: " + e.message, 4500); }
}
async function voiceGridClick(e) {
  const play = e.target.closest("[data-vplay]"), pick = e.target.closest("[data-vpick]");
  if (play) return previewVoice(play.dataset.vplay);
  const c = pick && vcards?.cards.find((x) => x.id === pick.dataset.vpick); if (!c) return;
  if (!c.ok) {
    if (c.install) return copyText(c.install, "Команда скопирована — выполните её на сервере");
    const k = $("elKey");
    if (k?.isConnected && !k.closest(".sheet-bg")) { k.scrollIntoView({ block: "center", behavior: "smooth" }); return k.focus({ preventScroll: true }); }
    return toast("Нужен ключ ElevenLabs: Подключения → Голос → Ключи API", 4000);
  }
  if (!vcards.can_choose) return toast("Голос выбирает владелец пульта — здесь можно послушать", 3500);
  if (c.id === vcards.current) return c.id === "elevenlabs" ? elVoiceSheet() : undefined;
  try {
    vcards = await api("/api/voice/choose", { id: c.id }); haptic("selectionChanged"); paintVoiceGrids(); toast("Голос: " + c.name); ttsSteps = vcards.steps || [];
    if (typeof voiceRestart === "function") voiceRestart();
    if (prov && $("voiceBox")?.isConnected) renderVoice();
  } catch (err) { toast(err.message, 4500); }
}
function elVoiceSheet() {                           // голос внутри ElevenLabs — шторкой, без выпадающего списка
  if (!prov?.el_voices?.length) return;
  helpSheet("sheet.el-voice");
  sheet("Голос ElevenLabs", prov.el_voices.map((v) => ({ label: v.name, icon: "vol", on: v.id === prov.el_voice, run: async () => {
    try { await api("/api/providers", { el_voice: v.id }); prov.el_voice = v.id; vcards = await api("/api/voice/cards"); paintVoiceGrids(); toast("Голос: " + v.name); if (typeof voiceRestart === "function") voiceRestart(); }
    catch (err) { toast(err.message, 4500); } } })));
}
async function openVoiceSheet() {                   // долгое нажатие на «Прослушать»: те же карточки шторкой
  const bg = document.createElement("div"); bg.className = "sheet-bg"; bg.dataset.help = hv("sheet.voice");
  bg.innerHTML = `<div class="sheet" role="dialog"><h3>${esc(LT("v.title", "Голос озвучки"))}</h3><div data-vgrid>${voiceGrid()}</div><p class="note vnote"></p><button class="cancel" data-close>${esc(LT("mic.close", "Закрыть"))}</button></div>`;
  const close = () => { bg.remove(); if (vPlaying) stopPreview(); };
  bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest("[data-close]")) return close(); voiceGridClick(e); });
  bg.addEventListener("contextmenu", (e) => e.preventDefault());
  document.body.append(bg);
  try { vcards = await api("/api/voice/cards"); paintVoiceGrids(); }
  catch (err) { bg.querySelector("[data-vgrid]").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(err.message)}</span></div>`; return; }
  bg.querySelector(".vnote").textContent = vcards.can_choose ? "Нажмите на голос — он сразу станет голосом озвучки; круглая кнопка справа — послушать." : "Голос выбирает владелец пульта — здесь можно послушать.";
}
function renderVoice() {
  const el = prov.keys.elevenlabs, seg = (name, val, opts) => `<div class="seg" data-prov="${name}">${opts.map(([v, label]) =>
    `<button data-val="${v}" class="${val === v ? "on" : ""}" ${v === "elevenlabs" && !el ? "disabled" : ""}>${esc(label)}</button>`).join("")}</div>`;
  $("voiceBox").innerHTML = `
    <div class="section">Голос</div>
    <div class="panel">
      <div class="field"><label>Озвучка ответов</label>
        <div data-vgrid>${voiceGrid()}</div>
        ${vcards?.current === "elevenlabs" && prov.el_voices.length > 1 ? `<button class="btn ghost" id="elOther">${ic("vol", "s16")}Другой голос ElevenLabs</button>` : ""}
        <div class="hint">Нажмите на голос — он сразу станет голосом озвучки; круглая кнопка справа — послушать. На сервере — бесплатно и приватно. ElevenLabs — живее, платно; текст ответа уходит в ElevenLabs.${vcards?.cards.some((c) => c.demo) ? " «Демо» — голоса с некоммерческой лицензией, только для показа." : ""} Быстрый путь — долгое нажатие на «Прослушать» у ответа.</div></div>
      <div class="field" style="margin:0"><label>Распознавание голосовых</label>${seg("stt", prov.stt, [["local", "На сервере · whisper"], ["elevenlabs", "ElevenLabs Scribe"]])}
        <div class="hint">ElevenLabs точнее на терминах и именах; запись голоса уходит в ElevenLabs.</div></div>
    </div>
    <div class="section">Ключи API</div>
    <div class="panel">
      <div class="row"><span class="name" style="flex:1">ElevenLabs</span><span class="chip ${el ? "ok" : ""}">${el ? "ключ " + esc(el.tail) : "нет ключа"}</span></div>
      <div class="field" style="margin:12px 0 0"><label for="elKey">${el ? "Заменить ключ" : "Ключ API"}</label>
        <div class="inp"><input id="elKey" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="sk_…">
        <button class="icon" type="button" data-eye="elKey" aria-label="Показать">${ic("eye")}</button></div>
        <div class="hint">elevenlabs.io → профиль → API Keys → Create. Ключ хранится только на сервере (права 600) и сюда больше не возвращается — сохраните копию в менеджере паролей.</div></div>
      <button class="btn" id="elSave">Сохранить и проверить</button>
      ${el ? '<button class="btn danger" id="elDel">Удалить ключ</button>' : ""}
      <div id="elResult"></div>
    </div>`;
}
$("integrationsView").addEventListener("click", async (e) => {
  if (e.target.closest("[data-vgrid]")) return voiceGridClick(e);
  if (e.target.closest("#elOther")) return elVoiceSheet();
  const segBtn = e.target.closest("[data-prov] button");
  if (segBtn && !segBtn.disabled) {
    try { await api("/api/providers", { [segBtn.parentElement.dataset.prov]: segBtn.dataset.val }); prov = await api("/api/providers"); renderVoice(); toast("Сохранено"); }
    catch (err) { toast(err.message, 4500); }
  }
  const eye = e.target.closest("[data-eye]"); if (eye) { const i = $(eye.dataset.eye); i.type = i.type === "password" ? "text" : "password"; }
  if (e.target.id === "elSave" && !(await consentOk({ what: "key:elevenlabs", title: "ElevenLabs", about: "озвучивать ответы вашим ключом ElevenLabs: текст ответов уходит в ElevenLabs", kind: "ключ API" }))) return;
  if (e.target.id === "elSave") busy(e.target, "Проверяю ключ…", async () => {
    try { const d = await api("/api/keys", { provider: "elevenlabs", key: $("elKey").value });
          [prov, vcards] = await Promise.all([api("/api/providers"), api("/api/voice/cards")]); renderVoice();
          $("elResult").innerHTML = `<div class="result ok">${ic("check")}<span>Ключ работает, голосов в аккаунте: ${d.voices.length}. Нажмите карточку ElevenLabs выше.</span></div>`; haptic("notificationOccurred", "success"); }
    catch (err) { $("elResult").innerHTML = `<div class="result bad">${ic("warn")}<span>${esc(err.message)}</span></div>`; haptic("notificationOccurred", "error"); }
  });
  if (e.target.id === "elDel") confirmDanger("Удалить ключ ElevenLabs?", async () => { await api("/api/keys/remove", { provider: "elevenlabs" }); [prov, vcards] = await Promise.all([api("/api/providers"), api("/api/voice/cards")]); renderVoice(); toast("Ключ удалён, голос — снова на сервере"); });
});

Object.assign(window, { renderVoice, openVoiceSheet });
