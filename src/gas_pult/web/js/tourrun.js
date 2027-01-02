// Тур по экранам: запуск, шаги, предложение. Вынесено из index.html (потолок размера ядра; образец — sheets.js): в ядре — заглушки;
// данные и состояние тура (TOUR_KINDS, tourKind, tourData, saveTour) остались в ядре.
function loadDriver() {                                // driver.js 1.8.0 — только когда тур запускают
  if (window.driver?.js?.driver) return Promise.resolve(window.driver.js.driver);
  return (loadDriver.p ||= new Promise((ok, no) => {
    const css = Object.assign(document.createElement("link"), { rel: "stylesheet", href: DRIVER.css, integrity: DRIVER.cssSri, crossOrigin: "anonymous" });
    const js = Object.assign(document.createElement("script"), { src: DRIVER.js, integrity: DRIVER.jsSri, crossOrigin: "anonymous" });
    const fail = () => { clearTimeout(t); css.remove(); js.remove(); loadDriver.p = null; no(new Error("нет связи")); };
    const t = setTimeout(fail, 12000);
    js.onload = () => { clearTimeout(t); window.driver?.js?.driver ? ok(window.driver.js.driver) : fail(); };
    js.onerror = fail;
    document.head.append(css, js);
  }));
}

async function tourWait(targets, ms = 1500) {         // экран дорисовывается после перехода — ждём шаги, не дольше ms
  const t0 = Date.now();
  while (Date.now() - t0 < ms && !targets.every((t) => tourEl(t))) await new Promise((r) => setTimeout(r, 100));
}

async function tourGo(screen) {                        // перейти на экран шагов; false — экран недоступен
  if (screen === "home") { if (view !== "home" || homeView !== "sessions") goHome("sessions"); await refresh(); return true; }
  if (screen === "session") return sessions.length ? goSession("chat") : false;
  if (screen === "integrations") { if (meta?.role === "viewer") return false; if (view !== "home" || homeView !== "integrations") goHome("integrations"); return true; }
  return true;
}

function tourRun(drv, steps, label, more) {           // один экран тура; "next" — дальше, "close" — закрыли (Esc, ×)
  return new Promise((done) => {
    let how = "close";
    const d = drv({
      showProgress: true, progressText: `${label} · {{current}} из {{total}}`, nextBtnText: "Далее", prevBtnText: "Назад",
      doneBtnText: more ? "Дальше" : "Готово", popoverClass: "gp-tour", overlayColor: "#000", overlayOpacity: 0.5,
      stagePadding: 6, stageRadius: 12, smoothScroll: false, allowKeyboardControl: true,
      steps: steps.map((s) => ({ element: () => tourEl(s.target), popover: { title: esc(s.title), description: esc(s.text) } })),
      onPopoverRender: (p) => p.closeButton.setAttribute("aria-label", "Закрыть тур"),
      onDoneClick: () => { how = "next"; d.destroy(); },
      onDestroyed: () => done(how),
    });
    d.drive();
  });
}

async function startTour(kind = tourKind(), here = false) {
  try { await tourData(); } catch (e) { return toast("Тур недоступен — нет связи", 3500); }
  if (tourOn || !TOURS[kind]) return;
  const from = document.activeElement, was = { view, home: homeView, cur: current };   // где человек был — туда и вернём (T422)
  hideTourOffer();
  document.querySelectorAll(".sheet-bg").forEach((x) => x.remove()); closeMenu();
  let drv;
  try { drv = await loadDriver(); } catch (e) { return toast("Тур недоступен — нет связи", 3500); }
  const all = TOURS[kind].steps, segs = [];
  if (here) segs.push({ screen: "here", steps: all.filter((s) => tourEl(s.target)) });   // только то, что на экране сейчас
  else all.forEach((s) => (segs.at(-1)?.screen === s.screen ? segs.at(-1).steps.push(s) : segs.push({ screen: s.screen, steps: [s] })));
  const reach = (g) => g.screen !== "session" || sessions.length;
  const NAMES = { home: "Главная", session: "Сессия", integrations: "Подключения", any: "Везде", here: "Этот экран" };
  tourOn = true;
  let shown = 0, how = "close";
  try {
    for (let i = 0; i < segs.length; i++) {
      const g = segs[i];
      if (!here && !(await tourGo(g.screen))) continue;
      await tourWait(g.steps.map((s) => s.target));
      const steps = g.steps.filter((s) => tourEl(s.target));
      if (!steps.length) continue;
      shown += steps.length;
      how = await tourRun(drv, steps, NAMES[g.screen] + " · " + TOURS[kind].title, segs.slice(i + 1).some(reach));
      if (how !== "next") break;
    }
  } finally { tourOn = false; }
  if (shown) saveTour(kind, how === "next" ? "done" : "dismissed");   // «пройден» — только после шагов, а не на старте (T639)
  if (!here) {                                          // тур водит по экранам — по окончании человек остаётся там, где был
    try {
      if (was.view === "session" && was.cur && sessions.some((x) => x.id === was.cur)) { if (current !== was.cur || view !== "session") await openSession(was.cur); }
      else if (was.view === "home" && (view !== "home" || homeView !== was.home)) goHome(was.home);
    } catch (e) { /* остаёмся на экране тура */ }
  }
  if (!shown) toast("На этом экране тура нет — «Настройки» → «Пройти тур»", 3500);
  else if (how === "next") toast("Тур пройден. Повторить — «? Подсказать» или «Настройки» → «Пройти тур»", 3500);
  const seen = (e) => e?.isConnected && e.getClientRects().length > 0;
  const back = seen(from) && from !== document.body ? from : ["helpBtn", "settingsBtn", "chatMoreBtn"].map($).find(seen);   // фокус — туда,
  if (!document.querySelector(".sheet-bg")) back?.focus?.();                  // откуда начали; на телефоне «Подсказать» скрыта (T672) — «Настройки»
}

function showTourOffer() {
  if (document.getElementById("tourOffer") || document.querySelector(".sheet-bg") || (typeof DEMO !== "undefined" && DEMO && new URLSearchParams(location.search).get("tour") !== "1" && document.getElementById("demoBar") && !document.getElementById("demoBar").hidden)) return;   // не поверх полосы демо с «Смотреть, 1 мин» (T639)
  // не поверх открытого окна (T422)
  let kind = tourKind();
  const box = document.createElement("div"); box.className = "tour-offer"; box.id = "tourOffer";
  box.setAttribute("role", "region"); box.setAttribute("aria-label", "Предложение пройти тур");
  box.innerHTML = `<div class="row">${ic("spark")}<div class="ctext"><b>Пройти короткий тур?</b>
      <div class="meta">Минута — главное о панели. Повторить — ${matchMedia("(max-width: 520px)").matches ? "значок «?» или «Настройки»" : "«? Подсказать» или «Настройки»"} → «Пройти тур».</div></div>
      <button class="icon" data-tno aria-label="Не сейчас">${ic("x", "s16")}</button></div>
    <div class="seg" role="group" aria-label="Для кого тур">${[...TOUR_KINDS].sort((x, y) => (y === "business") - (x === "business")).map((k) => `<button data-tkind="${k}" class="${k === kind ? "on" : ""}" aria-pressed="${k === kind}">${k === "dev" ? "Разработчику" : "Бизнесу"}</button>`).join("")}</div>
    <div class="acts"><button class="btn quiet" style="min-height:44px" data-tno>Не сейчас</button><button class="btn" style="min-height:44px" data-tgo>Пройти</button></div>`;
  const no = () => { hideTourOffer(); saveTour(kind, "dismissed"); };
  box.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.tkind) { kind = b.dataset.tkind; box.querySelectorAll("[data-tkind]").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); }); return; }
    if (b.hasAttribute("data-tno")) return no();
    if (b.hasAttribute("data-tgo")) { store("tourKind", kind); startTour(kind); }
  });
  const onEsc = (e) => {                                // T730: Esc закрывает предложение и без фокуса на нём
    if (!box.isConnected) return document.removeEventListener("keydown", onEsc);
    if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector(".sheet-bg, .pop")) { document.removeEventListener("keydown", onEsc); no(); }
  };
  document.addEventListener("keydown", onEsc);
  notice(box);
}

Object.assign(window, { loadDriver, tourWait, tourGo, tourRun, startTour, showTourOffer });
