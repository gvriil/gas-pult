// Диктовка потоком не теряется (24.12): звонок, блокировка экрана и закрытая вкладка раньше стирали запись — звук лежал
// только в памяти страницы. Здесь: (1) копия записи в браузере (js/voicejob.js, «Есть нераспознанная запись» при
// следующем открытии); (2) микрофон отобрали — вернуть, когда человек снова на странице, и продолжить ту же запись;
// (3) своя блокировка сна экрана. Пока экран заблокирован, iPhone веб-странице писать не даёт — это не обойти.
const SAVE = 5000, SILENT = 2500;

export function guard(s) {
  const id = crypto.randomUUID?.() || String(Date.now()), jobs = part("voicejob");
  let saved = 0, at = Date.now(), lock = null, fixing = false, dead = false;
  const save = () => {
    if (dead || s.pcm.length === saved) return;
    saved = s.pcm.length; at = Date.now();
    const b = wavBlob(s.pcm, STT_RATE); jobs.then((m) => { if (!dead) return m.hold(id, b); }).catch(() => {});
  };
  const awake = async () => { try { if (!document.hidden && (!lock || lock.released)) lock = await navigator.wakeLock?.request("screen"); } catch (e) { /* нет Wake Lock — не беда */ } };
  // Запись идёт, а звука нет дольше 2,5 с: микрофон забрали (звонок, блокировка) — берём заново
  const revive = async () => {
    if (dead || fixing || s.ending || document.hidden || Date.now() - s.heard < SILENT) return;
    fixing = true; const gap = Date.now() - s.heard;
    try {
      s.broken = true; s.cap?.close(); micStream?.getTracks().forEach((t) => t.stop()); micStream = null;
      const st = await micGet(), cap = await pcmCapture(s.newAc(), st, s.onpcm);
      if (dead || s.ending) return cap.close();
      s.cap = cap; s.heard = Date.now();
      part("recsafe").then((m) => m.resumed(micBar, gap)).catch(() => {});
    } catch (e) { s.heard = Date.now() + 10000; toast("Микрофон не вернулся — нажмите «Стоп»: записанное не потеряется", 5000); }
    finally { fixing = false; }
  };
  const vis = () => { if (document.hidden) save(); else { awake(); revive(); } };
  // чем длиннее запись, тем реже копия: 5 минут — раз в 30 с
  const tick = setInterval(() => { revive(); if (Date.now() - at > Math.max(SAVE, s.pcm.length * 10)) save(); }, 1000);
  document.addEventListener("visibilitychange", vis); addEventListener("pagehide", save); awake();
  return { stop() {                                  // «Стоп» или отмена: дальше запись ведёт обычный путь
    if (dead) return; dead = true; clearInterval(tick);
    document.removeEventListener("visibilitychange", vis); removeEventListener("pagehide", save);
    lock?.release?.().catch(() => {}); jobs.then((m) => m.release(id)).catch(() => {});
  } };
}
