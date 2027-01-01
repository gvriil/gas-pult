// «Сообщения» (T620): чаты, почта и агенты, пошаговый «Назад», вложения в ленте и скрепка,
// группы и каналы только для чтения, понятный статус каналов с кнопкой входа.

const CSS_TEXT = `
body:has(.hub-bg) .notices > :has([data-tgo]) { display: none; }   /* «Пройти тур?» не закрывает чаты; вернётся, когда «Сообщения» закроют */
.hub-bg { position: fixed; inset: 0; z-index: 28; background: var(--bg-canvas); display: flex; flex-direction: column; color: var(--text-primary); }
.hub-top { flex: none; display: flex; align-items: center; gap: 8px; min-height: 52px; padding: 6px 12px; border-bottom: 1px solid var(--border-subtle); background: var(--bg-surface); }
.hub-top h2 { margin: 0; font-size: 18px; font-weight: 600; flex: none; }
.hub-lights-wrap { flex: 1; min-width: 0; display: flex; align-items: center; gap: 6px; }
.hub-lights { display: flex; gap: 10px; overflow-x: auto; flex: 1; min-width: 0; scrollbar-width: none; font-size: calc(12px * var(--fz, 1)); color: var(--text-secondary); }
.hub-lights::-webkit-scrollbar { display: none; }
.hub-lights span { flex: none; display: inline-flex; align-items: center; gap: 5px; }
.hub-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; flex: none; background: var(--text-muted); }
.hub-dot.ok { background: var(--status-success); }
.hub-dot.wait { background: var(--status-approval); }
.hub-dot.login { background: var(--status-danger); }
.hub-dot.busy { background: var(--status-running); }
.hub-dot.dialog { background: var(--status-approval); }
.hub-dot.idle, .hub-dot.stopped, .hub-dot.sleep { background: var(--status-idle); }
.hub-light-btn { display: none; align-items: center; justify-content: center; gap: 6px; min-width: 44px; min-height: 44px; padding: 0 8px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-secondary); cursor: pointer; font: inherit; font-size: calc(12px * var(--fz, 1)); }
.hub-light-btn:hover { background: var(--bg-subtle); }
.hub-top-acts { display: flex; align-items: center; gap: 2px; flex: none; margin-left: auto; }
.hub-status-bar { flex: none; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; padding: 6px 12px; border-bottom: 1px solid var(--border-subtle); background: var(--bg-subtle); font-size: calc(12.5px * var(--fz, 1)); color: var(--text-primary); }
.hub-status-bar[hidden] { display: none; }
.hub-st-item { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.hub-st-item.login { color: var(--status-danger); }
.hub-st-item.wait { color: var(--status-approval); }
.hub-st-act { min-height: 32px; padding: 0 10px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface); color: var(--accent-primary); font: inherit; font-size: calc(12.5px * var(--fz, 1)); font-weight: 600; cursor: pointer; }
.hub-st-act:hover { background: var(--accent-soft); }
.hub-main { flex: 1; min-height: 0; display: grid; grid-template-columns: 340px 1fr; }
.hub-side { display: flex; flex-direction: column; min-width: 0; min-height: 0; border-right: 1px solid var(--border-subtle); background: var(--bg-canvas); }
.hub-tabs { flex: none; padding: 8px 10px 6px; }
.hub-tabs .sseg { display: grid; grid-template-columns: repeat(3, 1fr); width: 100%; background: var(--bg-subtle); padding: 3px; border-radius: var(--radius-sm); gap: 3px; }
.hub-tabs .sseg button { min-height: 36px; border: 0; border-radius: 6px; background: transparent; color: var(--text-secondary); font-weight: 500; display: inline-flex; align-items: center; justify-content: center; gap: 5px; padding: 0 6px; min-width: 0; }
.hub-tabs .sseg button.on { background: var(--bg-surface); color: var(--text-primary); box-shadow: var(--shadow-sm); }
.hub-tab-cnt { font-size: calc(12px * var(--fz, 1)); font-variant-numeric: tabular-nums; padding: 0 6px; border-radius: 10px; background: var(--accent-primary); color: var(--on-accent); line-height: 18px; }
.hub-search { flex: none; position: relative; padding: 0 10px 8px; display: flex; align-items: center; }
.hub-search .hub-sico { position: absolute; left: 20px; color: var(--text-muted); pointer-events: none; display: grid; place-items: center; }
.hub-search input { width: 100%; min-height: 40px; box-sizing: border-box; padding: 8px 36px 8px 36px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface); color: var(--text-primary); font: inherit; font-size: calc(14px * var(--fz, 1)); }
.hub-search input:focus { outline: none; border-color: var(--border-focus); }
.hub-search input::-webkit-search-cancel-button { -webkit-appearance: none; }
.hub-qclear { position: absolute; right: 12px; width: 32px; height: 32px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-muted); display: grid; place-items: center; cursor: pointer; }
.hub-qclear[hidden] { display: none; }
.hub-list { flex: 1; min-height: 0; overflow-y: auto; padding: 2px 6px 20px; }
.hub-row { display: flex; width: 100%; gap: 10px; align-items: center; min-height: 64px; padding: 8px 10px; border: 0; border-radius: var(--radius-sm); background: transparent; text-align: left; color: inherit; cursor: pointer; font: inherit; }
.hub-row:hover { background: var(--bg-subtle); }
.hub-row.on { background: var(--accent-soft); }
.hub-av-wrap { position: relative; flex: none; width: 44px; height: 44px; }
.hub-av { width: 44px; height: 44px; border-radius: 50%; display: grid; place-items: center; background: var(--accent-soft); color: var(--accent-primary); font-weight: 600; font-size: 16px; }
.hub-row.on .hub-av { background: var(--bg-surface); }
.hub-row.free .hub-av { background: var(--bg-subtle); color: var(--text-secondary); }
.hub-row.agent .hub-av { border-radius: var(--radius-sm); background: var(--bg-subtle); color: var(--text-secondary); }
.hub-av.sm { width: 36px; height: 36px; font-size: 14px; }
.hub-svc-ico { position: absolute; right: -2px; bottom: -2px; width: 18px; height: 18px; border-radius: 50%; background: var(--bg-surface); border: 2px solid var(--bg-canvas); display: grid; place-items: center; color: var(--text-secondary); }
.hub-row.on .hub-svc-ico { border-color: var(--accent-soft); }
.hub-svc-ico svg { width: 12px; height: 12px; display: block; }
.hub-meta { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.hub-r1, .hub-r2 { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
.hub-r1 b { flex: 1; min-width: 0; font-weight: 600; font-size: calc(14.5px * var(--fz, 1)); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-primary); }
.hub-time { flex: none; font-size: calc(12px * var(--fz, 1)); color: var(--text-muted); font-variant-numeric: tabular-nums; }
.hub-prev { flex: 1; min-width: 0; font-size: calc(13px * var(--fz, 1)); color: var(--text-secondary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hub-prev-ag { display: flex; align-items: center; gap: 6px; }
.hub-prev-ag span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.hub-prev.muted { color: var(--text-muted); }
.hub-draft-tag { color: var(--accent-primary); font-weight: 500; flex: none; }
.hub-unread { flex: none; min-width: 20px; height: 20px; padding: 0 6px; border-radius: 10px; background: var(--accent-primary); color: var(--on-accent); font-size: 12px; font-weight: 600; line-height: 20px; text-align: center; font-variant-numeric: tabular-nums; }
.hub-view { display: flex; flex-direction: column; min-width: 0; min-height: 0; background: var(--bg-canvas); }
.hub-head { flex: none; min-height: 54px; padding: 6px 8px; border-bottom: 1px solid var(--border-subtle); background: var(--bg-surface); display: flex; align-items: center; gap: 6px; }
.hub-who { flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px; min-height: 44px; padding: 2px 6px; border: 0; border-radius: var(--radius-sm); background: transparent; text-align: left; color: inherit; cursor: pointer; font: inherit; }
.hub-who:hover { background: var(--bg-subtle); }
.hub-who:disabled { opacity: 1; cursor: default; }
.hub-who:disabled:hover { background: transparent; }
.hub-who-t { flex: 1; min-width: 0; }
.hub-who-t b { display: block; font-size: 16px; font-weight: 600; line-height: 1.25; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-primary); }
.hub-who-t small { display: flex; align-items: center; gap: 5px; font-size: calc(12px * var(--fz, 1)); color: var(--text-secondary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hub-who-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--accent-primary); flex: none; }
.hub-feed { flex: 1; min-height: 0; overflow-y: auto; padding: 12px 12px 14px; display: flex; flex-direction: column; gap: 8px; text-align: left; }
.hub-msg { max-width: 86%; padding: 8px 12px; border-radius: 14px 14px 14px 4px; background: var(--bg-surface); border: 1px solid var(--border-subtle); overflow-wrap: anywhere; align-self: flex-start; }
.hub-msg.me { align-self: flex-end; border-radius: 14px 14px 4px 14px; background: var(--accent-soft); border-color: transparent; }
.hub-msg-top { display: flex; align-items: center; gap: 6px; margin-bottom: 3px; font-size: calc(12px * var(--fz, 1)); color: var(--text-muted); }
.hub-msg-svc { display: inline-flex; align-items: center; gap: 4px; color: var(--text-secondary); font-weight: 500; }
.hub-msg-svc svg { width: 13px; height: 13px; display: block; }
.hub-msg-t { font-variant-numeric: tabular-nums; margin-left: auto; flex: none; }
.hub-mbtn { flex: none; width: 28px; height: 28px; margin: -4px -6px -4px 2px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-muted); display: grid; place-items: center; cursor: pointer; }
.hub-mbtn:hover { background: var(--bg-subtle); color: var(--text-primary); }
.hub-msg-body { font-size: calc(14.5px * var(--fz, 1)); line-height: 1.48; white-space: pre-wrap; color: var(--text-primary); }
.hub-msg-author { font-weight: 600; color: var(--accent-primary); font-size: calc(12.5px * var(--fz, 1)); margin-bottom: 2px; }
.hub-msg.me .hub-msg-author { color: var(--text-secondary); }
.hub-media { margin-bottom: 4px; }
.hub-thumb-btn { display: block; padding: 0; border: 0; border-radius: var(--radius-sm); background: transparent; cursor: pointer; overflow: hidden; max-width: 260px; }
.hub-thumb-btn.sticker { max-width: 160px; }
.hub-thumb { display: block; max-width: 100%; max-height: 220px; border-radius: var(--radius-sm); object-fit: cover; background: var(--bg-subtle); }
.hub-vid-wrap { max-width: 280px; border-radius: var(--radius-sm); overflow: hidden; background: var(--bg-terminal); }
.hub-vid-wrap.note { max-width: 200px; border-radius: 50%; aspect-ratio: 1; }
.hub-vid { display: block; width: 100%; max-height: 240px; }
.hub-aud-wrap { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.hub-aud { max-width: 260px; height: 36px; }
.hub-aud-dur { font-size: calc(12px * var(--fz, 1)); color: var(--text-muted); font-variant-numeric: tabular-nums; }
.hub-file { display: flex; align-items: center; gap: 8px; padding: 8px 10px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-canvas); max-width: 300px; }
.hub-file .i { flex: none; color: var(--accent-primary); }
.hub-file-meta { flex: 1; min-width: 0; }
.hub-file-meta b { display: block; font-size: calc(13px * var(--fz, 1)); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-primary); }
.hub-file-meta small { display: block; font-size: calc(11.5px * var(--fz, 1)); color: var(--text-muted); font-variant-numeric: tabular-nums; }
.hub-file-open { flex: none; width: auto; min-height: 36px; padding: 0 10px; border-radius: var(--radius-sm); }
.hub-filebar { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-subtle); font-size: calc(12.5px * var(--fz, 1)); }
.hub-filebar[hidden] { display: none; }
.hub-filebar > span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hub-filebar .x { flex: none; width: 32px; height: 32px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-muted); cursor: pointer; display: grid; place-items: center; }
.hub-filebar .x:hover { background: var(--bg-surface); color: var(--text-primary); }
.hub-attbtn { flex: none; width: 44px; height: 44px; min-height: 44px; margin: 0; }
.hub-bar.hub-ro { justify-content: flex-start; gap: 8px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.hub-bar.hub-ro .i { flex: none; color: var(--text-muted); }
.hub-back-card { flex: none; width: 44px; height: 44px; min-width: 44px; min-height: 44px; margin-left: -8px; }
.hub-merge-top { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
.hub-viewer-bg { z-index: 36; align-items: stretch; justify-content: center; }
.hub-viewer { width: 100%; max-width: 720px; max-height: 92vh; margin: auto; display: flex; flex-direction: column; border-radius: var(--radius-lg); background: var(--bg-surface); border: 1px solid var(--border-subtle); overflow: hidden; }
.hub-viewer-head { flex: none; display: flex; align-items: center; gap: 8px; min-height: 54px; padding: 6px 10px; border-bottom: 1px solid var(--border-subtle); }
.hub-viewer-head b { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: calc(14.5px * var(--fz, 1)); }
.hub-viewer-body { flex: 1; min-height: 0; overflow: auto; display: grid; place-items: center; padding: 14px; background: var(--bg-canvas); }
.hub-viewer-body img { max-width: 100%; max-height: 70vh; border-radius: var(--radius-sm); }
.hub-viewer-body video { max-width: 100%; max-height: 70vh; border-radius: var(--radius-sm); }
.hub-viewer-body audio { width: 100%; max-width: 420px; }
.hub-viewer-foot { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 14px; border-top: 1px solid var(--border-subtle); font-size: calc(12.5px * var(--fz, 1)); color: var(--text-secondary); }
.hub-viewer-foot .btn { width: auto; flex: none; }
.hub-note { padding: 16px 14px; color: var(--text-secondary); font-size: calc(13px * var(--fz, 1)); }
.hub-empty-view { margin: auto; text-align: center; color: var(--text-muted); padding: 24px; max-width: 320px; }
.hub-empty-view .i { width: 36px; height: 36px; margin-bottom: 8px; opacity: .6; }
.hub-send { flex: none; border-top: 1px solid var(--border-subtle); padding: 6px 10px calc(8px + env(safe-area-inset-bottom, 0px)); background: var(--bg-surface); display: flex; flex-direction: column; gap: 6px; }
.hub-viarow { display: flex; align-items: center; gap: 6px; min-height: 32px; }
.hub-viarow label { font-size: calc(12px * var(--fz, 1)); color: var(--text-muted); flex: none; }
.hub-viarow select { width: auto; min-height: 32px; height: 32px; max-width: 52%; padding: 2px 24px 2px 8px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-subtle); color: var(--text-primary); font: inherit; font-size: calc(12px * var(--fz, 1)); font-weight: 500; }
.hub-sendnote { flex: 1; min-width: 0; font-size: calc(12px * var(--fz, 1)); color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: right; }
.hub-inprow { display: flex; align-items: flex-end; gap: 6px; }
.hub-inprow textarea { flex: 1; min-width: 0; min-height: 44px; height: 44px; max-height: 120px; box-sizing: border-box; padding: 10px 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-canvas); color: var(--text-primary); font: inherit; font-size: calc(14.5px * var(--fz, 1)); line-height: 1.38; resize: none; margin: 0; }
.hub-inprow textarea:focus { outline: none; border-color: var(--border-focus); }
.hub-micbtn { flex: none; width: 44px; height: 44px; min-height: 44px; margin: 0; }
.hub-sendbtn { flex: none; width: 44px; height: 44px; min-width: 44px; min-height: 44px; padding: 0; margin: 0; display: grid; place-items: center; border-radius: var(--radius-sm); }
.hub-sendbtn.hub-force { width: auto; padding: 0 12px; font-size: calc(13px * var(--fz, 1)); }
.hub-chwarn { display: flex; align-items: center; gap: 6px; padding: 5px 8px; border-radius: var(--radius-sm); font-size: calc(12px * var(--fz, 1)); line-height: 1.3; background: var(--status-approval-bg); color: var(--status-approval); }
.hub-chwarn.login { background: var(--accent-soft); color: var(--status-danger); }
.hub-chwarn[hidden] { display: none; }
.hub-chwarn .i { flex: none; width: 15px; height: 15px; }
.hub-send .recbar .ok { display: none; }
.hub-bar { flex: none; display: flex; gap: 8px; align-items: center; justify-content: space-between; padding: 8px 12px calc(8px + env(safe-area-inset-bottom, 0px)); background: var(--bg-surface); border-top: 1px solid var(--border-subtle); }
.hub-bar.hub-ro { justify-content: flex-start; }
.hub-bar .btn { width: auto; flex: none; }
.hub-card { padding: 16px 16px calc(18px + env(safe-area-inset-bottom, 0px)); max-height: 85vh; overflow-y: auto; background: var(--bg-surface); }
.hub-card-top { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; padding-right: 116px; }
.sheet.hub-card .hub-card-top h3 { margin: 0; padding: 0; font-size: 18px; font-weight: 600; text-transform: none; letter-spacing: normal; flex: 1; min-width: 0; overflow-wrap: anywhere; color: var(--text-primary); }
.hub-sec { margin: 14px 0 6px; font-size: calc(12px * var(--fz, 1)); font-weight: 600; color: var(--text-muted); }
.hub-chs { display: flex; flex-direction: column; gap: 6px; }
.hub-chrow { display: flex; align-items: center; gap: 8px; padding: 8px 10px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-canvas); }
.hub-chrow .hub-chico { flex: none; display: grid; place-items: center; width: 20px; height: 20px; color: var(--text-secondary); }
.hub-chrow .hub-chico svg { width: 16px; height: 16px; }
.hub-chrow .hub-chtxt { flex: 1; min-width: 0; font-size: calc(14px * var(--fz, 1)); overflow-wrap: anywhere; }
.hub-chrow .hub-chtxt small { display: block; color: var(--text-muted); font-size: calc(12px * var(--fz, 1)); }
.hub-chrow button.x { flex: none; width: 36px; height: 36px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-muted); cursor: pointer; display: grid; place-items: center; }
.hub-chrow button.x:hover { background: var(--bg-subtle); color: var(--status-danger); }
@media all {          /* зона нажатия не меньше 44 px на любом экране (T629, T643) */
  .hub-mbtn { width: 44px; height: 44px; margin: -8px -10px -8px 0; }
  .hub-qclear { width: 44px; height: 44px; right: 6px; }
  .hub-tabs .sseg button { min-height: 44px; }
  .hub-chrow button.x { width: 44px; height: 44px; margin: -6px -8px -6px 0; }
  .hub-viarow { min-height: 44px; } .hub-viarow select { min-height: 44px; height: 44px; }
}
.hub-add { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; align-items: center; }
.hub-add select, .hub-add input { min-height: 44px; flex: 1 1 130px; min-width: 0; box-sizing: border-box; padding: 8px 10px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-canvas); color: var(--text-primary); font: inherit; }
.hub-add .btn { width: auto; flex: none; }
.hub-merge { margin: 10px 0; padding: 10px 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md); background: var(--bg-canvas); font-size: calc(13px * var(--fz, 1)); }
.hub-merge ul { margin: 6px 0; padding-left: 18px; }
.hub-merge .acts { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
.hub-card-foot { margin-top: 16px; padding-top: 12px; border-top: 1px solid var(--border-subtle); display: flex; gap: 8px; justify-content: space-between; align-items: center; flex-wrap: wrap; }
.hub-imp { padding: 4px 12px 16px; }
.hub-imp label { display: flex; gap: 10px; align-items: center; min-height: 48px; border-bottom: 1px solid var(--border-subtle); cursor: pointer; }
.hub-imp label.off { color: var(--text-muted); cursor: default; }
.hub-imp input[type=checkbox] { width: 22px; height: 22px; flex: none; border-radius: var(--radius-sm); }
.hub-imp .t { flex: 1; min-width: 0; overflow-wrap: anywhere; font-size: calc(14px * var(--fz, 1)); }
.hub-imp small { display: block; color: var(--text-muted); font-size: calc(12px * var(--fz, 1)); }
.hub-chip { display: inline-block; padding: 1px 6px; border-radius: var(--radius-sm); font-size: calc(12px * var(--fz, 1)); background: var(--bg-subtle); color: var(--text-secondary); }
.hub-filters { flex: none; display: flex; flex-direction: column; gap: 6px; padding: 0 0 8px; }
.hub-chips { display: flex; gap: 6px; overflow-x: auto; padding: 0 10px; scrollbar-width: none; }
.hub-chips::-webkit-scrollbar { display: none; }
.hub-chips[hidden], .hub-shown[hidden] { display: none; }
.hub-fchip { flex: none; display: inline-flex; align-items: center; gap: 6px; min-height: 36px; max-width: 190px; padding: 0 11px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface); color: var(--text-secondary); font: inherit; font-size: calc(13px * var(--fz, 1)); cursor: pointer; white-space: nowrap; }
.hub-fchip:hover { background: var(--bg-subtle); }
.hub-fchip.on { background: var(--accent-soft); border-color: var(--accent-primary); color: var(--text-primary); font-weight: 500; }
.hub-fchip > span { overflow: hidden; text-overflow: ellipsis; }
.hub-fchip svg { flex: none; width: 16px; height: 16px; display: block; }
.hub-fchip b { font-weight: 600; font-variant-numeric: tabular-nums; color: var(--accent-primary); }
.hub-shown { display: flex; align-items: center; gap: 4px; padding: 0 10px 0 14px; font-size: calc(12px * var(--fz, 1)); color: var(--text-secondary); }
.hub-shown > span { flex: 1; min-width: 0; }
.hub-shown button { min-height: 36px; padding: 0 8px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--accent-primary); font: inherit; cursor: pointer; }
.hub-shown button:hover { background: var(--bg-subtle); }
.hub-star { flex: none; color: var(--status-approval); display: inline-grid; align-self: center; }
.hub-star svg { width: 13px; height: 13px; display: block; }
.nav-new.hub-nav { font-weight: 600; background: var(--accent-soft); }
.nav-new.hub-nav .i { color: var(--accent-primary); }
.hub-nav b { margin-left: auto; min-width: 20px; padding: 0 6px; border-radius: 10px; background: var(--accent-primary); color: var(--on-accent); font-size: 12px; line-height: 20px; text-align: center; }
.hub-nav b[hidden] { display: none; }
.hub-back { display: none; min-width: 44px; min-height: 44px; }
.hub-back.always { display: inline-grid; }
@media (max-width: 700px) {
  .hub-lights { display: none; }
  .hub-light-btn { display: inline-flex; }
  .hub-main { grid-template-columns: 1fr; }
  .hub-side { border-right: 0; }
  .hub-bg.hub-pick .hub-top, .hub-bg.hub-pick .hub-status-bar { display: none; }
  .hub-bg.hub-pick .hub-side, .hub-bg:not(.hub-pick) .hub-view { display: none; }
  .hub-bg.hub-pick .hub-back { display: inline-grid; }
}
`;

if (typeof document !== "undefined") {
  const css = document.createElement("style");
  css.textContent = CSS_TEXT;
  document.head.append(css);
}

const langNow = () => (typeof LANG !== "undefined" && LANG === "en" ? "en" : "ru");
function tr(k, ru, vars) {
  let s = (typeof DICT !== "undefined" && DICT && DICT[k]) ? DICT[k] : ru;
  if (vars) for (const [a, b] of Object.entries(vars)) s = s.split("{" + a + "}").join(String(b));
  return s;
}

const normSvc = (svc) => (svc === "maxweb" ? "max" : String(svc || ""));
const kinds = () => [
  ["whatsapp", "WhatsApp"],
  ["telegram", "Telegram"],
  ["max", "MAX"],
  ["mail", tr("hub.ch.mail", "Почта")],
  ["sms", "SMS"],
  ["phone", tr("hub.ch.phone", "Телефон")],
];
const svcTitle = (svc) => {
  const s = normSvc(svc);
  const hit = kinds().find(([k]) => k === s);
  if (hit) return hit[1];
  return { signal: "Signal", vk: "VK" }[s] || s;
};
const lightLabel = (state, fallback) => ({
  ok: tr("hub.lights.ok", "на связи"),
  wait: tr("hub.lights.wait", "переподключается"),
  login: tr("hub.lights.login", "нужен вход"),
}[state] || fallback || state);

const AGENT_STATUS_RU = { busy: "работает", dialog: "ждёт ответа", idle: "свободен", stopped: "спит", sleep: "спит" };
const AGENT_STATUS_EN = { busy: "working", dialog: "waiting for reply", idle: "ready", stopped: "asleep", sleep: "asleep" };

export function agentStatusLabel(status, lang = langNow()) {
  const k = String(status || "").toLowerCase();
  if (!k) return "";
  if (typeof DICT !== "undefined" && DICT && DICT["hub.st." + k] && lang === langNow()) return DICT["hub.st." + k];
  return (lang === "en" ? AGENT_STATUS_EN[k] : AGENT_STATUS_RU[k]) || k;
}

// Откуда пришло: мессенджер — его канал, письмо — конкретный ящик («mail:ящик»), чтобы разделять по получателю.
export const srcOf = (svc, chat) => (svc === "mail" ? "mail:" + String(chat || "").split(":")[0] : String(svc || ""));

// Разметка строк для фильтров: вид (люди, группы, каналы, почта), источники, «Избранное» и папки. Ключи строки —
// человек, объединённые с ним и их чаты: отметка, поставленная до привязки чата, не теряется.
export function annotate(rows, state) {
  const favs = new Set(state?.favs || []), folders = (state?.folders || []).map((f) => [f.id, new Set(f.keys)]);
  for (const r of rows) {
    const chans = (r.entity?.channels || []).filter((c) => c.chat);
    const keys = r.free ? [r.id] : [r.id, ...(r.entity?.merged || []).map((m) => m.id), ...chans.map((c) => `u:${c.svc}:${c.chat}`)];
    r.srcs = r.free ? [srcOf(r.free.svc, r.free.chat)] : [...new Set(chans.map((c) => srcOf(c.svc, c.chat)))];
    r.cls = !r.free ? "people" : r.free.svc === "mail" ? "mail" : { group: "groups", channel: "channels" }[r.free.kind] || "people";
    r.fav = keys.some((k) => favs.has(k));
    r.folders = folders.filter(([, set]) => keys.some((k) => set.has(k))).map(([id]) => id);
  }
  return rows;
}

// Разделение на главные вкладки «Чаты» (люди, группы, каналы) и «Почта» (письма и люди с почтовым каналом).
// Объединение обеих вкладок покрывает 100 % строк — ни один чат и ни одно письмо не пропадает.
export function inTab(r, tabName = "chats") {
  const hasMail = r.cls === "mail" || (r.srcs || []).some((s) => s.startsWith("mail:"));
  if (tabName === "mail") return hasMail;
  return r.cls !== "mail";
}

// Какой слой закрывать на шаг назад (Escape, стрелка «Назад», системная кнопка телефона).
export function stepBackAction(st = {}) {
  if (st.ask) return "ignore";
  if (st.pop) return "pop";
  if (st.viewer) return "viewer";
  if (st.hubmatch) return "hubmatch";
  if (st.mergePreview) return "merge-preview";
  if (st.card) return "card";
  if (st.subview) return "list";
  return "close";
}

// Скрепка отправки файла показывается только если сервер объявил готовность (/api/hub/send-file).
export const canSendFile = (state) => Boolean(state?.send_file || state?.capabilities?.send_file);

// Адрес вложения по контракту с мостами (/api/hub/media?svc=&chat=&id=) или прямой URL (в демо).
export function mediaUrl(m) {
  if (!m) return "";
  if (m.media_url) return String(m.media_url);
  if (m.has_media && m.id && m.svc && m.chat) {
    return `/api/hub/media?svc=${encodeURIComponent(m.svc)}&chat=${encodeURIComponent(m.chat)}&id=${encodeURIComponent(m.id)}`;
  }
  return "";
}

export function fmtSize(bytes, lang = langNow()) {
  const b = Number(bytes || 0);
  if (!b || b < 0) return "";
  if (b < 1024) return lang === "en" ? `${b} B` : `${b} Б`;
  if (b < 1024 * 1024) return lang === "en" ? `${Math.round(b / 1024)} KB` : `${Math.round(b / 1024)} КБ`;
  const mb = (b / (1024 * 1024)).toFixed(1).replace(/\.0$/, "");
  return lang === "en" ? `${mb} MB` : `${mb} МБ`;
}

export function fmtDur(sec) {
  const s = Math.max(0, Math.round(Number(sec || 0)));
  if (!s) return "";
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// Подходит ли строка: раздел seg и источник src сужают вместе. Открытый чат (keep) не исчезает из-под руки.
export function passes(r, seg = "all", src = "", keep = "") {
  if (keep && r.id === keep) return true;
  if (src && !r.srcs.includes(src)) return false;
  if (seg === "all") return true;
  if (seg === "unread") return r.unread > 0;
  if (seg === "fav") return r.fav;
  if (seg === "mail") return r.cls === "mail" || r.srcs.some((s) => s.startsWith("mail:"));
  if (seg.startsWith("f-")) return r.folders.includes(seg);
  return r.cls === seg;
}

// Какие строки «Входящих» человек действительно увидел: тот же чат и время внутри загруженного куска. Канал, что не
// ответил, и сообщения за пределами куска остаются непрочитанными. Письмо открывается целиком — ему время не нужно.
export function seenRows(rows, messages) {
  const span = new Map();
  for (const m of messages) {
    const k = `${m.svc}:${m.chat}`, s = span.get(k) || [Infinity, -Infinity];
    span.set(k, [Math.min(s[0], m.ts), Math.max(s[1], m.ts)]);
  }
  return rows.filter((r) => {
    const s = r.unread && span.get(`${r.svc}:${r.chat}`);
    return !!s && (r.svc === "mail" || (r.ts >= s[0] - 2 && r.ts <= s[1] + 2));
  });
}

// Чистая сборка единого списка «Чаты»: каждый человек и каждый не привязанный чат сохраняются, сортировка по времени.
export function buildChats(state, inboxItems = [], feedCache = {}) {
  const rows = Array.isArray(inboxItems) ? inboxItems : [];
  const mergeIds = new Set();
  for (const m of state?.merge_suggest || []) {
    if (m?.a?.id) mergeIds.add(m.a.id);
    if (m?.b?.id) mergeIds.add(m.b.id);
  }
  const byKey = new Map();
  for (const r of rows) {
    const k = normSvc(r.svc) + ":" + String(r.chat || "");
    if (!byKey.has(k)) byKey.set(k, []);
    byKey.get(k).push(r);
  }
  const out = [];
  for (const e of state?.people || []) {
    let ts = Number(e.ts || 0), line = String(e.line || ""), svc = String(e.last_svc || "");
    let unread = Number(e.unread || 0);
    for (const c of e.channels || []) {
      if (!svc && c.svc) svc = c.svc;
      if (!c.chat) continue;
      const hits = byKey.get(normSvc(c.svc) + ":" + String(c.chat)) || [];
      for (const h of hits) {
        if (h.unread && !e.unread) unread += 1;
        if (Number(h.ts || 0) > ts) { ts = Number(h.ts || 0); line = String(h.line || ""); svc = h.svc || c.svc; }
      }
    }
    const cached = feedCache[e.id];
    if (cached && Number(cached.ts || 0) >= ts && cached.ts > 0) {
      ts = cached.ts; line = cached.line || line; svc = cached.svc || svc;
    }
    out.push({
      id: e.id, kind: "human", name: e.name || "", ts, line,
      svc: svc || e.channels?.[0]?.svc || "", unread, entity: e,
      hasMerge: mergeIds.has(e.id),
    });
  }
  for (const c of state?.unlinked || []) {
    const id = "u:" + c.svc + ":" + c.chat;
    const hits = byKey.get(normSvc(c.svc) + ":" + String(c.chat)) || [];
    let ts = Number(c.ts || 0), line = String(c.line || ""), unread = Number(c.unread || 0);
    for (const h of hits) {
      if (h.unread && !c.unread) unread += 1;
      if (Number(h.ts || 0) > ts) { ts = Number(h.ts || 0); line = String(h.line || ""); }
    }
    const cached = feedCache[id];
    if (cached && Number(cached.ts || 0) >= ts && cached.ts > 0) {
      ts = cached.ts; line = cached.line || line;
    }
    out.push({
      id, kind: "free", name: c.title || c.chat || "", ts, line,
      svc: c.svc || "", channel: c.channel || "", unread, free: c, hasMerge: false,
    });
  }
  out.sort((a, b) => (b.ts - a.ts) || a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));
  return out;
}

export function buildAgents(sessionList = [], hubAgents = [], lang = langNow()) {
  const out = [];
  const seen = new Set();
  for (const a of (sessionList || []).filter((s) => s && s.name).slice(0, 40)) {
    const sid = "s:" + a.id;
    seen.add(sid);
    const st = agentStatusLabel(a.status, lang);
    out.push({
      id: sid, kind: "agent", name: a.title || a.name,
      sub: a.preview || st || a.name,
      statusKey: String(a.status || "").toLowerCase(),
      statusText: st, sessionId: a.id,
    });
  }
  for (const e of hubAgents || []) {
    if (seen.has(e.id)) continue;
    out.push({ id: e.id, kind: "agent", name: e.name || "", sub: e.note || "", statusKey: "idle", statusText: agentStatusLabel("idle", lang), entity: e });
  }
  return out;
}

// Монотонный счётчик запросов: устаревший ответ (медленный чат A после перехода в B или повторного A) отбрасывается.
export function createSeqGuard() {
  let seq = 0;
  return {
    next: () => ++seq,
    isCurrent: (t) => t === seq,
    invalidate: () => { seq += 1; },
  };
}

// Подпись канала в списке отправки: при двух одинаковых каналах (например, два WhatsApp) добавляем пометку, чтобы различать.
export function wayLabel(c, ways = []) {
  const one = (x) => {
    const same = ways.filter((y) => normSvc(y.svc) === normSvc(x.svc)).length > 1;
    const extra = x.from || x.label || x.value || (same && x.chat ? String(x.chat).replace(/@.+$/, "") : "");
    return extra ? `${svcTitle(x.svc)} · ${extra}` : svcTitle(x.svc);
  };
  // два канала с одинаковой подписью (одно имя, один сервис) — различаем полным адресом чата, а не его хвостом
  return ways.filter((y) => one(y) === one(c)).length > 1 && c.chat ? `${one(c)} · ${c.chat}` : one(c);
}

// Канал ответа по умолчанию: выбор человека в текущем диалоге → единственный канал → канал последнего входящего
// (сначала точный cid, чтобы не путать два одинаковых канала, затем (svc, chat), затем svc). Если каналов несколько
// и входящих по ним нет — пусто («— выберите канал —»), чтобы первый канал не подставлялся молча.
export function pickDefaultChannel(ways = [], messages = [], manualCid = "") {
  if (!ways.length) return "";
  if (manualCid && ways.some((c) => c.id === manualCid)) return manualCid;
  if (ways.length === 1) return ways[0].id;
  const match = (m) => {
    if (m.cid) {
      const byCid = ways.find((c) => c.id === m.cid);
      if (byCid) return byCid.id;
    }
    if (m.chat) {
      const byChat = ways.find((c) => normSvc(c.svc) === normSvc(m.svc) && c.chat === m.chat);
      if (byChat) return byChat.id;
    }
    const bySvc = ways.find((c) => normSvc(c.svc) === normSvc(m.svc));
    return bySvc ? bySvc.id : "";
  };
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].mine) continue;
    const hit = match(messages[i]);
    if (hit) return hit;
  }
  return "";
}

// Предупреждение до отправки, если выбранный канал сейчас не на связи (wait / login).
export function channelStatusWarning(svc, lights = [], lang = langNow()) {
  const l = (lights || []).find((x) => normSvc(x.svc) === normSvc(svc));
  if (!l || l.state === "ok") return null;
  const title = l.title || svcTitle(svc);
  const ru = {
    wait: "Канал не на связи: переподключается — сообщение может не уйти",
    login: "Канал не на связи: нужен вход — сообщение не уйдёт",
    off: "Канал не на связи — сообщение может не уйти",
  };
  const en = {
    wait: "Channel offline: reconnecting — the message may not go through",
    login: "Channel offline: sign in needed — the message will not be sent",
    off: "Channel offline — the message may not go through",
  };
  const key = l.state === "wait" ? "wait" : l.state === "login" ? "login" : "off";
  const text = (typeof DICT !== "undefined" && DICT && DICT["hub.send.warn_" + key] && lang === langNow())
    ? DICT["hub.send.warn_" + key]
    : (lang === "en" ? en[key] : ru[key]);
  return { state: l.state, text: `${title}: ${text}` };
}

let S = null, inboxRows = [], sel = null, bg = null, busy = false, gen = 0;
let seg = "all", src = "";                             // фильтры живут до закрытия: при новом открытии видно всё
let tab = "chats", query = "", logos = null, cardSheet = null, viewerSheet = null, feedMsgs = [], micTimer = 0;
let manualVia = null, sendOp = null, forceKey = "", pendingFile = null;   // forceKey — «Отправить всё равно» только для того же человека, канала и текста
const MAX_FILE_BYTES = 25 * 1024 * 1024;
const opId = () => (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36)).replace(/[^A-Za-z0-9_-]/g, "").padEnd(16, "0");
const listScroll = { chats: 0, mail: 0, agents: 0 };
const feedScroll = {};
const drafts = {};
const feedCache = {};

const hhmm = (ts) => {
  if (!ts) return "";
  const d = new Date(ts * 1000), n = new Date(), p = (x) => String(x).padStart(2, "0");
  return d.toDateString() === n.toDateString()
    ? `${p(d.getHours())}:${p(d.getMinutes())}`
    : `${p(d.getDate())}.${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
};
const ini = (s) => (String(s || "?").trim().match(/[\p{L}\p{N}]/u) || ["?"])[0].toUpperCase();
const boxOf = (chat) => (S?.boxes || []).find((b) => b.box === String(chat || "").split(":")[0]);
const svcIcon = (svc, chat) => {
  const box = svc === "mail" && chat ? boxOf(chat) : null;
  const s = box ? box.logo : normSvc(svc);
  const lg = logos?.byId(s);
  if (lg) return lg;
  if (s === "mail") return ic("mail", "s16");
  if (s === "phone") return ic("phone", "s16");
  return ic("chat", "s16");
};
const chip = (svc, t) => `<span class="hub-chip">${esc(t || svcTitle(svc))}</span>`;

// Существующая диктовка ядра (voiceStart): текст идёт в #hubText; отправка — только по кнопке «Отправить».
const HUB_MIC = {
  inp: "hubText",
  hide: ["hubInpRow"],
  after: "hubInpRow",
  liveHide: ["hubMic", "hubSendBtn"],
  liveAfter: "hubInpRow",
  send: () => { syncComposer(); bg?.querySelector("#hubText")?.focus(); },
};

function watchMic() {
  clearTimeout(micTimer);
  syncComposer();
  if (!bg) return;
  if ((typeof vs !== "undefined" && vs?.where === HUB_MIC) || (typeof micBar !== "undefined" && micBar)) {
    micTimer = setTimeout(watchMic, 200);
  }
}

function stopMicIfOurs() {
  clearTimeout(micTimer);
  if (typeof vs !== "undefined" && vs?.where === HUB_MIC && typeof voiceCancel === "function") voiceCancel(vs);
}

function syncComposer() {
  if (!bg) return;
  const ta = bg.querySelector("#hubText"), via = bg.querySelector("#hubVia"), btn = bg.querySelector("[data-send]");
  if (!ta) return;
  const val = String(ta.value || "");
  if (sel?.id) drafts[sel.id] = val;
  if (forceKey && sel?.id && via && forceKey !== [sel.id, via.value, val.trim(), pendingFile?.name || ""].join("|")) {
    forceKey = "";
    if (btn) { btn.classList?.remove?.("hub-force"); btn.innerHTML = ic("send"); }
  }
  if (btn) btn.disabled = !((val.trim() || pendingFile) && via?.value);
  if (ta.style) {
    ta.style.height = "auto";
    ta.style.height = Math.min(120, Math.max(44, ta.scrollHeight || 44)) + "px";
  }
}

function paintFileBar() {
  if (!bg) return;
  const bar = bg.querySelector("#hubFileBar");
  if (!bar) return;
  if (!pendingFile) { bar.hidden = true; bar.innerHTML = ""; return; }
  const sz = fmtSize(pendingFile.size, langNow());
  bar.hidden = false;
  bar.innerHTML = `${ic("file", "s16")}<span>${esc(pendingFile.name)}${sz ? " · " + esc(sz) : ""}</span><button type="button" class="x" data-fclear aria-label="${esc(tr("hub.media.remove", "Убрать вложение"))}">${ic("x", "s16")}</button>`;
}

function clearPendingFile() {
  pendingFile = null;
  const inp = bg?.querySelector("#hubFileInp");
  if (inp) inp.value = "";
  paintFileBar();
  syncComposer();
}

function saveCurrentState() {
  if (!bg) return;
  const list = bg.querySelector(".hub-list");
  if (list && !bg.classList.contains?.("hub-pick")) listScroll[tab] = list.scrollTop || 0;
  if (sel?.id) {
    const f = bg.querySelector("#hubFeed");
    if (f) feedScroll[sel.id] = { top: f.scrollTop || 0, atEnd: (f.scrollHeight || 0) - (f.scrollTop || 0) - (f.clientHeight || 0) < 28 };
    const ta = bg.querySelector("#hubText");
    if (ta && typeof ta.value === "string") drafts[sel.id] = ta.value;
  }
}

export async function init() {                       // кнопка в шапке; выключен модуль (hub = false) — кнопки нет
  if (document.getElementById("hubBtn")) return;
  try { if (!(await api("/api/hub?probe=1")).enabled) return; } catch (e) { return; }
  const label = tr("hub.title", "Сообщения");
  const nn = document.getElementById("navNew");         // главное место — слева, сразу под «Новый чат»
  if (nn && !document.getElementById("navHub")) {
    const b = document.createElement("button"); b.className = "nav-new hub-nav"; b.id = "navHub"; b.type = "button";
    b.innerHTML = `${ic("chat")}<span>${esc(label)}</span><b hidden></b>`;
    nn.after(b); b.onclick = open;
    const count = (n) => { const c = b.querySelector("b"); c.hidden = !n; c.textContent = n > 99 ? "99+" : String(n); b.setAttribute("aria-label", n ? `${label}: ${n}` : label); };
    document.addEventListener("inbox-total", (e) => count(Number(e.detail) || 0));
    part("inbox").then((m) => count(m.count?.() || 0)).catch(() => {});
    document.body.classList.add("hub-on"); if (typeof renderRail === "function") renderRail();
  }
  for (const [id, anchorId] of [["hubBtn", "settingsBtn"], ["hubBtnS", "sSet"]]) {
    const anchor = document.getElementById(anchorId); if (!anchor) continue;
    const b = document.createElement("button"); b.className = "icon"; b.id = id; b.type = "button";
    b.setAttribute("aria-label", label); b.title = label; b.innerHTML = ic("chat");
    anchor.parentElement.insertBefore(b, anchor); b.onclick = open;
  }
}

let loadErr = null;                                     // T680: почему не загрузилось — открытие показывает «Повторить»
async function load() {
  try {
    const [hubRes, inRes] = await Promise.all([
      api("/api/hub"),
      api("/api/inbox?limit=100").catch(() => ({ items: [] })),
    ]);
    S = hubRes;
    inboxRows = Array.isArray(inRes?.items) ? inRes.items : [];
  } catch (e) { loadErr = e; return false; }
  loadErr = null;
  return !!S?.enabled;
}

const agentRows = () => (typeof sessions !== "undefined" ? sessions : []).filter((s) => s.name).slice(0, 40);

function worstLight(lights) {
  if (!lights?.length) return "none";
  if (lights.some((l) => l.state === "login")) return "login";
  if (lights.some((l) => l.state === "wait")) return "wait";
  return "ok";
}

function openChannelLogin() {
  close();
  if (typeof SIM !== "undefined" && SIM?.on && typeof part === "function") {
    part("sconnect").then((m) => m.open?.()).catch(() => typeof go === "function" && go("go:integrations"));
  } else if (typeof go === "function") {
    go("go:integrations");
  }
}

function paintLights() {
  if (!bg || !S) return;
  const ls = S.lights || [];
  const bad = ls.filter((l) => l.state === "login" || l.state === "wait");
  const okOnly = ls.filter((l) => l.state === "ok");
  const topList = bad.length ? okOnly : ls;             // проблемные каналы — ниже в полосе с кнопкой «Войти», без повтора
  bg.querySelector(".hub-lights").innerHTML = ls.length
    ? topList.map((l) => `<span><i class="hub-dot ${esc(l.state)}"></i>${esc(l.title)} — ${esc(lightLabel(l.state, l.text))}</span>`).join("")
    : `<span>${esc(tr("hub.lights.none", "Каналы не подключены"))}</span>`;
  const dotBtn = bg.querySelector("[data-lights]");
  if (dotBtn) {
    const w = worstLight(ls);
    const lbl = !ls.length ? tr("hub.lights.title", "Каналы")
      : bad.length ? `${okOnly.length}/${ls.length} ${tr("hub.lights.ok", "на связи")}`
        : tr("hub.lights.ok", "на связи");
    dotBtn.innerHTML = `<i class="hub-dot ${esc(w)}"></i><span>${esc(lbl)}</span>`;
    dotBtn.setAttribute?.("aria-label", tr("hub.lights.title", "Состояние каналов"));
    dotBtn.title = tr("hub.lights.title", "Состояние каналов");
  }
  const bar = bg.querySelector("#hubStatusBar");
  if (bar) {
    bar.hidden = !bad.length;
    bar.innerHTML = bad.map((l) => l.state === "login"
      ? `<span class="hub-st-item login"><i class="hub-dot login"></i><span>${esc(l.title)}: ${esc(lightLabel(l.state, l.text))}</span><button type="button" class="hub-st-act" data-login="${esc(l.svc)}">${esc(tr("hub.lights.signin", "Войти"))}</button></span>`
      : `<span class="hub-st-item wait"><i class="hub-dot wait"></i><span>${esc(l.title)}: ${esc(lightLabel(l.state, l.text))}</span></span>`
    ).join("");
  }
}

function paintTabs(chats) {
  if (!bg) return;
  const chatUnread = chats.filter((c) => inTab(c, "chats")).reduce((n, x) => n + (x.unread || 0), 0);
  const mailUnread = chats.filter((c) => inTab(c, "mail")).reduce((n, x) => n + (x.unread || 0), 0);
  const el = bg.querySelector(".hub-tabs");
  el.innerHTML = `<div class="sseg" role="tablist">
    <button type="button" role="tab" aria-selected="${tab === "chats"}" class="${tab === "chats" ? "on" : ""}" data-htab="chats">${esc(tr("hub.tab.chats", "Чаты"))}${chatUnread ? `<span class="hub-tab-cnt">${chatUnread > 99 ? "99+" : chatUnread}</span>` : ""}</button>
    <button type="button" role="tab" aria-selected="${tab === "mail"}" class="${tab === "mail" ? "on" : ""}" data-htab="mail">${esc(tr("hub.tab.mail", "Почта"))}${mailUnread ? `<span class="hub-tab-cnt">${mailUnread > 99 ? "99+" : mailUnread}</span>` : ""}</button>
    <button type="button" role="tab" aria-selected="${tab === "agents"}" class="${tab === "agents" ? "on" : ""}" data-htab="agents">${esc(tr("hub.tab.agents", "Агенты"))}</button>
  </div>`;
}

const SEGS = (tabName = "chats") => tabName === "mail"
  ? [["all", tr("hub.seg.all", "Все")], ["unread", tr("hub.seg.unread", "Непрочитанные")], ["fav", tr("hub.seg.fav", "Избранное")]]
  : [
    ["all", tr("hub.seg.all", "Все")], ["unread", tr("hub.seg.unread", "Непрочитанные")], ["fav", tr("hub.seg.fav", "Избранное")],
    ["people", tr("hub.seg.people", "Личные")], ["groups", tr("hub.seg.groups", "Группы")],
    ["channels", tr("hub.seg.channels", "Каналы")],
  ];

function sources(chats, tabName = "chats") {            // источники: для «Почты» — ящики, для «Чатов» — мессенджеры
  const out = new Map();
  if (tabName === "mail") {
    for (const b of S.boxes || []) out.set("mail:" + b.box, { id: "mail:" + b.box, svc: "mail", chat: b.box, title: b.who, who: b.who });
    for (const id of chats.flatMap((c) => c.srcs).filter((s) => s.startsWith("mail:"))) {
      if (out.has(id)) continue;
      out.set(id, { id, svc: "mail", chat: id.slice(5), title: id.slice(5), who: "" });
    }
    return [...out.values()];
  }
  for (const l of S.lights || []) if (l.svc !== "mail") out.set(l.svc, { id: l.svc, svc: l.svc, title: l.title, who: l.who || "" });
  for (const id of chats.flatMap((c) => c.srcs).filter((s) => !s.startsWith("mail:"))) {
    if (out.has(id)) continue;
    out.set(id, { id, svc: id, chat: "", title: svcTitle(id), who: "" });
  }
  return [...out.values()];
}

function paintFilters(chats, shown) {
  const box = bg.querySelector(".hub-filters");
  box.hidden = tab === "agents";
  if (box.hidden) return;
  const folders = S.folders || [], srcs = sources(chats, tab);
  const n = (id) => chats.filter((c) => c.unread && passes(c, id, src)).length;
  const chipOf = (attr, id, on, inner, tip = "") => `<button type="button" class="hub-fchip${on ? " on" : ""}" ${attr}="${esc(id)}" aria-pressed="${on}"${tip ? ` title="${esc(tip)}"` : ""}>${inner}</button>`;
  const num = (id) => { const k = n(id); return k ? `<b>${k > 99 ? "99+" : k}</b>` : ""; };
  const base = SEGS(tab).filter(([id]) => ["all", "unread", "fav"].includes(id) || seg === id || chats.some((c) => passes(c, id)));
  const put = (el, html) => { if (el.innerHTML !== html) { const x = el.scrollLeft; el.innerHTML = html; el.scrollLeft = x; } };
  put(box.querySelector("[data-segs]"), base.map(([id, t]) => chipOf("data-seg", id, seg === id, `<span>${esc(t)}</span>${id === "all" ? "" : num(id)}`)).join("")
    + folders.map((f) => chipOf("data-seg", f.id, seg === f.id, `${ic("folder", "s16")}<span>${esc(f.name)}</span>${num(f.id)}`)).join("")
    + `<button type="button" class="hub-fchip" data-newfolder>${ic("plus", "s16")}<span>${esc(tr("hub.folder.new", "Папка"))}</span></button>`);
  const srow = box.querySelector("[data-srcs]");
  srow.hidden = srcs.length < 2;
  put(srow, srcs.map((s) => chipOf("data-src", s.id, src === s.id, `${svcIcon(s.svc, s.chat)}<span>${esc(s.title)}</span>`, [s.title, s.who].filter((x, i, a) => x && a.indexOf(x) === i).join(" · "))).join(""));
  const line = box.querySelector(".hub-shown"), narrowed = seg !== "all" || !!src;   // сужен список — всегда видно, сколько скрыто
  line.hidden = !narrowed;
  line.innerHTML = narrowed ? `<span>${esc(tr("hub.shown", "Показано {a} из {b}", { a: shown, b: chats.length }))}</span>${seg.startsWith("f-") ? `<button type="button" data-foldermenu aria-haspopup="menu">${esc(tr("hub.folder.edit", "Изменить папку"))}</button>` : ""}<button type="button" data-unfilter>${esc(tr("hub.shown.all", "Показать все"))}</button>` : "";
}

function paintList() {
  if (!bg || !S) return;
  const allChats = annotate(buildChats(S, inboxRows, feedCache), S);
  const tabChats = tab === "agents" ? [] : allChats.filter((c) => inTab(c, tab));
  if (seg.startsWith("f-") && !(S.folders || []).some((f) => f.id === seg)) seg = "all";     // папку убрали — до отбора
  if (src && !sources(tabChats, tab).some((s) => s.id === src)) src = "";
  paintTabs(allChats);
  const list = bg.querySelector(".hub-list");
  const prevTop = list.scrollTop;
  const q = query.trim().toLowerCase();

  if (tab === "agents") {
    const items = buildAgents(agentRows(), S.agents || [], langNow()).filter((a) =>
      !q || a.name.toLowerCase().includes(q) || a.sub.toLowerCase().includes(q) || a.statusText.toLowerCase().includes(q));
    list.innerHTML = items.length ? items.map((a) => `<button type="button" class="hub-row agent${sel?.id === a.id ? " on" : ""}" data-sel="${esc(a.id)}">
      <span class="hub-av-wrap"><span class="hub-av">${esc(ini(a.name))}</span></span>
      <span class="hub-meta">
        <span class="hub-r1"><b>${esc(a.name)}</b></span>
        <span class="hub-r2"><span class="hub-prev hub-prev-ag"><i class="hub-dot ${esc(a.statusKey || "idle")}"></i><span>${esc(a.statusText || a.sub)}</span></span></span>
      </span></button>`).join("")
      : `<div class="hub-note">${esc(q ? tr("hub.empty.search", "Ничего не нашлось.") : tr("hub.empty.agents", "Окон агентов пока нет."))}</div>`;
  } else {
    const items = tabChats.filter((c) => {
      if (!passes(c, seg, src, sel?.id)) return false;
      if (!q) return true;
      const chs = (c.entity?.channels || []).map((x) => `${svcTitle(x.svc)} ${x.value || ""}`).join(" ").toLowerCase();
      return c.name.toLowerCase().includes(q) || c.line.toLowerCase().includes(q) || svcTitle(c.svc).toLowerCase().includes(q) || chs.includes(q);
    });
    const emptyBase = tab === "mail"
      ? tr("hub.empty.mail", "Писем пока нет. Подключите почтовый ящик — письма появятся здесь.")
      : tr("hub.empty.chats", "Чатов пока нет. Нажмите «+», чтобы добавить человека или импортировать контакты.");
    list.innerHTML = items.length ? items.map((c) => {
      const dr = (drafts[c.id] || "").trim();
      const preview = dr
        ? `<span class="hub-draft-tag">${esc(tr("hub.draft", "Черновик"))}:</span> <span>${esc(dr)}</span>`
        : c.line ? `<span>${esc(c.line)}</span>`
          : c.entity?.channels?.length ? `<span>${esc(c.entity.channels.map((x) => svcTitle(x.svc)).join(", "))}</span>`
            : `<span>${esc(c.kind === "free" ? c.channel || svcTitle(c.svc) : tr("hub.no_channels", "Каналов нет"))}</span>`;
      const isMuted = !dr && !c.line;
      return `<button type="button" class="hub-row ${c.kind}${sel?.id === c.id ? " on" : ""}" data-sel="${esc(c.id)}">
        <span class="hub-av-wrap"><span class="hub-av">${esc(ini(c.name))}</span>${c.svc ? `<span class="hub-svc-ico" title="${esc(boxOf(c.free?.chat)?.who || svcTitle(c.svc))}">${svcIcon(c.svc, c.free?.chat)}</span>` : ""}</span>
        <span class="hub-meta">
          <span class="hub-r1"><b>${esc(c.name)}</b>${c.free?.kind === "group" ? `<span class="hub-chip">${esc(tr("hub.group", "Группа"))}</span>` : c.free?.kind === "channel" ? `<span class="hub-chip">${esc(tr("hub.chan", "Канал"))}</span>` : ""}${c.fav ? `<span class="hub-star" title="${esc(tr("hub.seg.fav", "Избранное"))}">${STAR}</span>` : ""}${c.ts ? `<time class="hub-time">${esc(hhmm(c.ts))}</time>` : ""}</span>
          <span class="hub-r2"><span class="hub-prev${isMuted ? " muted" : ""}">${preview}</span>${c.unread ? `<span class="hub-unread">${c.unread > 99 ? "99+" : c.unread}</span>` : ""}</span>
        </span></button>`;
    }).join("")
      : `<div class="hub-note">${esc(q ? tr("hub.empty.search", "Ничего не нашлось.") : seg === "fav" ? tr("hub.empty.fav", "Здесь будут избранные. Откройте чат → «⋯» → «В избранное».") : seg !== "all" || src ? tr("hub.empty.filter", "По этому фильтру чатов нет.") : emptyBase)}</div>`;
  }
  paintFilters(tabChats, tabChats.filter((c) => passes(c, seg, src)).length);
  if (!bg.classList.contains?.("hub-pick")) list.scrollTop = prevTop || listScroll[tab] || 0;
}

const STAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="m12 2.600 2.900 5.900 6.500.95-4.700 4.580 1.110 6.470L12 17.450 6.190 20.500l1.110-6.470-4.700-4.580 6.500-.95z"/></svg>';

function paint() {
  paintLights();
  paintList();
}

function findInboxId(svc, chat, ts, text) {
  const ns = normSvc(svc);
  const hits = inboxRows.filter((r) => normSvc(r.svc) === ns && (!chat || r.chat === chat));
  const exact = hits.find((r) => Math.abs(Number(r.ts || 0) - Number(ts || 0)) <= 2);
  if (exact) return exact.id;
  const line = String(text || "").trim().slice(0, 60);
  const byText = line && hits.find((r) => String(r.line || "").startsWith(line.slice(0, 30)));
  return byText ? byText.id : "";
}

function renderAttachment(x, idx) {
  const k = String(x.kind || "");
  if (!x.has_media && !x.file && (!k || k === "text")) return "";
  const f = x.file || {};
  const sz = fmtSize(f.size, langNow());
  const dur = fmtDur(f.seconds);
  const url = x.url || "";
  if (k === "image" || k === "sticker") {
    const label = f.name || (k === "sticker" ? tr("hub.media.sticker", "Стикер") : tr("hub.media.photo", "Фото"));
    if (url) {
      return `<div class="hub-media"><button type="button" class="hub-thumb-btn${k === "sticker" ? " sticker" : ""}" data-mview="${idx}" aria-label="${esc(label)}"><img class="hub-thumb" src="${esc(url)}" alt="${esc(label)}" loading="lazy"></button></div>`;
    }
    return `<div class="hub-media"><div class="hub-file">${ic("image", "s16")}<span class="hub-file-meta"><b>${esc(label)}</b>${sz ? `<small>${esc(sz)}</small>` : ""}</span></div></div>`;
  }
  if (k === "video" || k === "video_note") {
    const label = f.name || tr("hub.media.video", "Видео");
    if (url) {
      return `<div class="hub-media"><div class="hub-vid-wrap${k === "video_note" ? " note" : ""}"><video class="hub-vid" controls preload="metadata" playsinline src="${esc(url)}"></video></div></div>`;
    }
    const metaStr = [dur, sz].filter(Boolean).join(" · ");
    return `<div class="hub-media"><div class="hub-file">${ic("play", "s16")}<span class="hub-file-meta"><b>${esc(label)}</b>${metaStr ? `<small>${esc(metaStr)}</small>` : ""}</span></div></div>`;
  }
  if (k === "voice" || k === "audio") {
    const label = f.name || (k === "voice" ? tr("hub.media.voice", "Голосовое") : tr("hub.media.audio", "Аудио"));
    if (url) {
      return `<div class="hub-media"><div class="hub-aud-wrap"><audio class="hub-aud" controls preload="metadata" src="${esc(url)}"></audio>${dur ? `<span class="hub-aud-dur">${esc(dur)}</span>` : ""}</div></div>`;
    }
    const metaStr = [dur, sz].filter(Boolean).join(" · ");
    return `<div class="hub-media"><div class="hub-file">${ic("mic", "s16")}<span class="hub-file-meta"><b>${esc(label)}</b>${metaStr ? `<small>${esc(metaStr)}</small>` : ""}</span></div></div>`;
  }
  const label = f.name || tr("hub.media.file", "Файл");
  const metaStr = [sz, dur].filter(Boolean).join(" · ");
  return `<div class="hub-media"><div class="hub-file">${ic("file", "s16")}<span class="hub-file-meta"><b>${esc(label)}</b>${metaStr ? `<small>${esc(metaStr)}</small>` : ""}</span>${url ? `<button type="button" class="btn ghost sm hub-file-open" data-mview="${idx}">${esc(tr("hub.media.open", "Открыть"))}</button>` : ""}</div></div>`;
}

function renderFeed(messages, opts = {}) {
  const chans = sel?.id ? entOf(sel.id)?.channels || [] : [];
  feedMsgs = messages.map((m) => {
    const svc = m.svc || opts.svc || "";
    const chat = m.chat || opts.chat || chans.find((c) => c.id === m.cid)?.chat || "";
    const item = {
      id: m.id || "",
      cid: m.cid || "",
      svc,
      chat,
      channel: m.channel || opts.channel || svcTitle(svc),
      from: m.from || "",
      text: m.text || "",
      ts: Number(m.ts || 0),
      mine: !!m.mine,
      kind: m.kind || "",
      file: m.file || null,
      has_media: !!m.has_media,
      media_url: m.media_url || "",
      inboxId: findInboxId(svc, chat, m.ts, m.text),
    };
    item.url = mediaUrl(item);
    return item;
  });
  const feed = bg?.querySelector("#hubFeed");
  if (!feed) return;
  const isGroup = !!opts.isGroup;
  const body = feedMsgs.length
    ? feedMsgs.map((x, i) => {
      const att = renderAttachment(x, i);
      const author = isGroup
        ? `<div class="hub-msg-author">${esc(x.mine ? tr("hub.msg.you", "Вы") : (x.from || tr("hub.msg.member", "Участник")))}</div>`
        : "";
      return `<div class="hub-msg${x.mine ? " me" : ""}" data-mi="${i}">
        <div class="hub-msg-top">
          <span class="hub-msg-svc">${svcIcon(x.svc, x.chat)}<span>${esc(x.channel || svcTitle(x.svc))}</span></span>
          ${!isGroup && !x.mine ? `<span>${esc(x.from)}</span>` : ""}
          <time class="hub-msg-t">${esc(hhmm(x.ts))}</time>
          <button type="button" class="hub-mbtn" data-mmenu="${i}" aria-haspopup="menu" aria-label="${esc(tr("hub.msg.menu", "Действия с сообщением"))}" title="${esc(tr("hub.msg.menu", "Действия с сообщением"))}">${ic("more", "s16")}</button>
        </div>
        ${author}
        ${att}
        ${x.text || !att ? `<div class="hub-msg-body">${esc(x.text)}</div>` : ""}
      </div>`;
    }).join("")
    : `<div class="hub-note">${esc(opts.emptyText || tr("hub.no_msgs", "Сообщений пока нет."))}</div>`;
  const tail = (opts.errors?.length ? `<div class="hub-note">${esc(tr("hub.msg.fail_open", "Не открылось: {ch}", { ch: opts.errors.map((x) => svcTitle(x.svc)).join(", ") }))}</div>` : "")
    + (opts.memberNote ? `<div class="hub-note">${esc(tr("hub.member_ro", "Ответить отсюда пока нельзя — используйте «Входящие» с кнопкой «Да»."))}</div>` : "");
  feed.innerHTML = body + tail;
  if (feedMsgs.length) seenChat();
  const saved = sel?.id ? feedScroll[sel.id] : null;
  if (saved && !saved.atEnd) feed.scrollTop = saved.top;
  else {
    feed.scrollTop = feed.scrollHeight;
    feed.querySelectorAll?.("img.hub-thumb").forEach((img) => {
      if (!img.complete) img.addEventListener("load", () => { if (bg && feed.isConnected) feed.scrollTop = feed.scrollHeight; }, { once: true });
    });
  }
  if (feedMsgs.length && sel?.id) {
    const last = feedMsgs[feedMsgs.length - 1];
    const lastIn = [...feedMsgs].reverse().find((x) => !x.mine) || last;
    const previewText = last.text.replace(/\s+/g, " ").trim() || last.file?.name || (last.kind === "image" ? tr("hub.media.photo", "Фото") : last.kind === "voice" ? tr("hub.media.voice", "Голосовое") : last.kind === "video" ? tr("hub.media.video", "Видео") : "");
    feedCache[sel.id] = {
      ts: last.ts, line: previewText.slice(0, 120),
      svc: last.svc, inCid: lastIn.cid || "", inSvc: lastIn.svc || "", inChat: lastIn.chat || "",
    };
    paintList();
  }
}

// Писать отсюда могут владелец и человек пространства, где открыты его каналы (space_channels.py)
const canSend = () => meta?.role === "owner" || !!meta?.space?.channels;
const freeOf = (id) => { const [, svc, ...rest] = String(id).split(":"); return (S?.unlinked || []).find((x) => x.svc === svc && x.chat === rest.join(":")); };
// Чат без карточки (группа или собеседник) — как «человек» с одним каналом: тот же блок отправки
const freeEnt = (id, c) => ({ id, name: c.title || c.chat, channels: [{ id: c.svc + ":" + c.chat, svc: c.svc, chat: c.chat, label: "" }] });
const entOf = (id) => { if (!String(id).startsWith("u:")) return (S?.people || []).find((x) => x.id === id) || null; const c = freeOf(id); return c ? freeEnt(id, c) : null; };
const sendableWays = (e) => (e?.channels || []).filter((c) => c.chat && !["mail", "pult"].includes(c.svc));

function paintChannelWarn(e) {
  if (!bg) return;
  const box = bg.querySelector("#hubChWarn"), via = bg.querySelector("#hubVia");
  if (!box || !via) return;
  const ent = e || (sel?.id ? entOf(sel.id) : null);
  const ch = sendableWays(ent).find((c) => c.id === via.value);
  const warn = ch ? channelStatusWarning(ch.svc, S?.lights || [], langNow()) : null;
  if (!warn) { box.hidden = true; box.innerHTML = ""; box.className = "hub-chwarn"; return; }
  box.className = "hub-chwarn " + esc(warn.state);
  box.innerHTML = `${ic("warn", "s16")}<span>${esc(warn.text)}</span>`;
  box.hidden = false;
}

function syncDefaultVia(e, messages) {
  const via = bg?.querySelector("#hubVia");
  if (!via || !e) return;
  const ways = sendableWays(e);
  if (via.value && bg.querySelector("#hubText")?.value.trim()) { paintChannelWarn(e); return syncComposer(); }   // уже пишут — канал меняет только человек
  const picked = pickDefaultChannel(ways, messages, manualVia?.id === e.id ? manualVia.cid : "");
  if (via.options && [...via.options].some((o) => o.value === picked)) via.value = picked;
  paintChannelWarn(e);
  syncComposer();
}

function wireComposer(e) {
  const id = e.id;
  pendingFile = null;
  paintFileBar();
  const ta = bg?.querySelector("#hubText"), mic = bg?.querySelector("#hubMic");
  if (ta && drafts[id]) ta.value = drafts[id];
  const cached = feedCache[id];
  const seed = cached?.inSvc ? [{ cid: cached.inCid, svc: cached.inSvc, chat: cached.inChat, mine: false }] : [];
  syncDefaultVia(e, seed);
  if (mic) {
    mic.onpointerdown = (ev) => { if (typeof micDown === "function") { micDown(ev, HUB_MIC); watchMic(); } };
    mic.onclick = (ev) => { if (ev.detail === 0 && typeof micTap === "function") { micTap(HUB_MIC); watchMic(); } };
    mic.oncontextmenu = (ev) => ev.preventDefault();
  }
}

function composer(e) {                                  // ответ текстом: канал и адрес видны до отправки; уходит только по кнопке
  const ways = sendableWays(e);
  if (!canSend()) return "";                            // у участника вне пространства — следующим шагом
  if (e.archived || e.merged_into) return `<div class="hub-bar"><span class="hub-note" style="padding:0">${esc(tr("hub.send.archived", "Карточка в архиве или объединена — пишите из основной."))}</span></div>`;
  if (!ways.length) return `<div class="hub-bar"><span class="hub-note" style="padding:0">${esc(tr("hub.need_send_ch", "Чтобы написать отсюда, привяжите чат в карточке человека."))}</span><button type="button" class="btn ghost sm" data-card="${esc(e.id)}">${esc(tr("hub.card.add", "Добавить канал"))}</button></div>`;
  const opt = (c) => `<option value="${esc(c.id)}" data-svc="${esc(c.svc)}" data-chat="${esc(c.chat)}"${ways.length === 1 ? " selected" : ""}>${esc(wayLabel(c, ways))}</option>`;
  const attachBtn = canSendFile(S)
    ? `<input type="file" id="hubFileInp" hidden><button type="button" id="hubAttach" class="icon hub-attbtn" data-attach aria-label="${esc(tr("hub.media.attach", "Прикрепить файл"))}" title="${esc(tr("hub.media.attach", "Прикрепить файл"))}">${ic("attach")}</button>`
    : "";
  return `<div class="hub-send">
    <div class="hub-viarow">
      <label for="hubVia">${esc(tr("hub.send.via", "Канал"))}</label>
      <select id="hubVia" aria-label="${esc(tr("hub.send.via_aria", "Канал отправки"))}">${ways.length > 1 ? `<option value="">${esc(tr("hub.send.pick_ch", "— выберите канал —"))}</option>` : ""}${ways.map(opt).join("")}</select>
      <span class="hub-sendnote" id="hubSendNote">${esc(tr("hub.send.hint", "От вашего аккаунта"))}</span>
    </div>
    <div class="hub-chwarn" id="hubChWarn" role="status" hidden></div>
    <div class="hub-filebar" id="hubFileBar" hidden></div>
    <div class="hub-inprow" id="hubInpRow">
      ${attachBtn}
      <textarea id="hubText" rows="1" maxlength="4000" placeholder="${esc(tr("hub.send.placeholder", "Сообщение"))}" aria-label="${esc(tr("hub.send.placeholder", "Сообщение"))}"></textarea>
      <button type="button" id="hubMic" class="icon hub-micbtn" aria-label="${esc(tr("hub.send.mic", "Продиктовать"))}" title="${esc(tr("hub.send.mic", "Продиктовать"))}">${ic("mic")}</button>
      <button type="button" id="hubSendBtn" class="btn hub-sendbtn" data-send="${esc(e.id)}" aria-label="${esc(tr("hub.send.btn", "Отправить"))}" title="${esc(tr("hub.send.btn", "Отправить"))}" disabled>${ic("send")}</button>
    </div>
  </div>`;
}

async function view(id) {
  saveCurrentState();
  stopMicIfOurs();
  if (sel?.id && sel.id !== id) { manualVia = null; forceKey = ""; pendingFile = null; }   // сменили диалог — ручной выбор канала сбрасывается
  const g = ++gen;
  const list = bg.querySelector(".hub-list");
  if (list && !bg.classList.contains?.("hub-pick")) listScroll[tab] = list.scrollTop || 0;
  if (id.startsWith("s:")) {
    const s = agentRows().find((x) => "s:" + x.id === id);
    close();
    if (s && typeof openSession === "function") openSession(s.id);
    return;
  }
  const wasPick = !!bg.classList.contains?.("hub-pick");
  sel = { id };
  bg.classList.add("hub-pick");
  if (!wasPick) pushNav();
  paintList();
  const v = bg.querySelector(".hub-view");
  if (id.startsWith("u:")) return viewFree(v, id);
  const e = S.people.find((x) => x.id === id) || S.agents.find((x) => x.id === id);
  if (!e) return;
  const hasMerge = (S.merge_suggest || []).some((m) => m.a.id === e.id || m.b.id === e.id);
  const chSub = e.channels.length ? e.channels.map((c) => svcTitle(c.svc)).join(" · ") : tr("hub.no_channels", "Каналов нет");
  v.innerHTML = `<div class="hub-head">
      <button type="button" class="icon hub-back" data-back aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button>
      <button type="button" class="hub-who" data-card="${esc(e.id)}" aria-label="${esc(tr("hub.card.open", "Открыть карточку контакта"))}">
        <span class="hub-av sm">${esc(ini(e.name))}</span>
        <span class="hub-who-t"><b>${esc(e.name)}</b><small>${hasMerge ? '<i class="hub-who-dot"></i>' : ""}${esc(chSub)}</small></span>
      </button>
      <button type="button" class="icon" data-chatmenu="${esc(e.id)}" aria-haspopup="menu" aria-label="${esc(tr("hub.menu.chat", "Меню чата"))}">${ic("more")}</button>
    </div>
    <div class="hub-feed" id="hubFeed"><div class="hub-note">${esc(tr("hub.loading", "Загружаю…"))}</div></div>
    ${composer(e)}`;
  wireComposer(e);
  try {
    const f = await api("/api/hub/feed?id=" + encodeURIComponent(id) + "&limit=30");
    if (g !== gen || !bg || sel?.id !== id) return;
    renderFeed(f.messages || [], {
      errors: f.errors,
      memberNote: !canSend(),
      emptyText: e.channels.some((c) => c.chat)
        ? tr("hub.no_msgs", "Сообщений пока нет.")
        : tr("hub.need_link", "Переписка появится, когда к человеку привязан чат."),
    });
    syncDefaultVia(e, feedMsgs);
  } catch (err) {
    if (g === gen && bg && sel?.id === id) bg.querySelector("#hubFeed").innerHTML = feedFail(err);
  }
}

const feedFail = (err) => `<div class="hub-note">${esc(errText(err, tr("hub.feed_fail", "Переписка не загрузилась")))}<br><button type="button" class="btn ghost sm" data-feedretry style="width:auto;margin-top:8px">${esc(tr("Повторить", "Retry"))}</button></div>`;

async function viewFree(v, id) {
  const g = ++gen;
  const [, svc, ...rest] = id.split(":"), chat = rest.join(":");
  const c = S.unlinked.find((x) => x.svc === svc && x.chat === chat);
  if (!c) return;
  const grp = c.kind === "group", chn = c.kind === "channel", ent = freeEnt(id, c), solo = !grp && !chn;
  const ro = (chn && c.can_send !== true) || c.can_send === false;
  const sub = grp ? tr("hub.group", "Группа") : ro ? tr("hub.channel_ro", "Канал · только чтение") : svc === "mail" ? (boxOf(chat)?.who || tr("hub.ch.mail", "Почта")) : tr("hub.unlinked.tap", "Не привязан · нажмите, чтобы связать");
  const bottom = ro
    ? `<div class="hub-bar hub-ro" role="status">${ic("eye", "s16")}<span>${esc(tr("hub.ro_bar", "Канал: только чтение — писать сюда нельзя."))}</span></div>`
    : svc === "mail" ? "" : composer(ent);
  v.innerHTML = `<div class="hub-head">
      <button type="button" class="icon hub-back" data-back aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button>
      <button type="button" class="hub-who"${solo && svc !== "mail" ? ` data-freecard="${esc(id)}" aria-label="${esc(tr("hub.link.title", "Привязать чат"))}"` : " disabled"}>
        <span class="hub-av sm">${esc(ini(c.title || c.chat))}</span>
        <span class="hub-who-t"><b>${esc(c.title || c.chat)}</b><small>${esc(c.channel || svcTitle(svc))} · ${esc(sub)}</small></span>
      </button>
      <button type="button" class="icon" data-chatmenu="${esc(id)}" aria-haspopup="menu" aria-label="${esc(tr("hub.menu.chat", "Меню чата"))}">${ic("more")}</button>
    </div>
    <div class="hub-feed" id="hubFeed"><div class="hub-note">${esc(tr("hub.loading", "Загружаю…"))}</div></div>${bottom}`;
  if (bg.querySelector("#hubText")) wireComposer(ent);
  try {
    const r = await api(`/api/inbox/chat?svc=${encodeURIComponent(svc)}&chat=${encodeURIComponent(chat)}&limit=30`);
    if (g !== gen || !bg || sel?.id !== id) return;
    renderFeed(r.messages || [], { svc, chat, channel: c.channel || svcTitle(svc), isGroup: grp });
  } catch (err) {
    if (g === gen && bg && sel?.id === id) bg.querySelector("#hubFeed").innerHTML = feedFail(err);
  }
}

// Открыл переписку — новые сообщения этого чата прочитаны (отметка только в пульте, в самом мессенджере не ставится)
async function seenChat() {
  const chans = sel?.id ? entOf(sel.id)?.channels || [] : [];           // у ленты человека чат сообщения — по каналу (cid)
  const rows = seenRows(inboxRows, feedMsgs.map((m) => ({ ...m, chat: m.chat || chans.find((c) => c.id === m.cid)?.chat || "" })));
  if (!rows.length) return;
  try { await api("/api/inbox/read", { ids: rows.map((r) => r.id) }); } catch (e) { return; }
  rows.forEach((r) => { r.unread = false; });
  if (bg) paintList();
  part("inbox").then((m) => m.refresh?.()).catch(() => {});
}

// Изменения отметок — по одному: каждый ответ несёт полный снимок, запоздалый не должен затереть новый
let markQueue = Promise.resolve();
function changeMarks(path, body) {
  const run = markQueue.then(async () => { const r = await api(path, body); if (S) Object.assign(S, { favs: r.favs, folders: r.folders }); return r; });
  markQueue = run.catch(() => {});
  return run;
}

async function setMark(id, folder, on) {
  try { await changeMarks("/api/hub/mark", { id, folder, on }); } catch (e) { return toast(errText(e, tr("Не получилось", "Failed")), 5000); }
  paintList();
  const name = folder === "fav" ? tr("hub.seg.fav", "Избранное") : (S.folders || []).find((f) => f.id === folder)?.name || "";
  toast(on ? tr("hub.mark.on", "Добавлено: {n}", { n: name }) : tr("hub.mark.off", "Убрано: {n}. Чат остался в списке «Все».", { n: name }), 3000);
}

function folderForm(fid, putId) {                       // новая папка (сразу с этим чатом) или новое имя
  closeCard();
  const f = (S.folders || []).find((x) => x.id === fid);
  const sh = document.createElement("div"); sh.className = "sheet-bg hub-card-bg";
  const title = f ? tr("hub.folder.rename", "Переименовать папку") : tr("hub.folder.new_title", "Новая папка");
  sh.innerHTML = `<form class="sheet hub-card" role="dialog" aria-label="${esc(title)}">
    <div class="hub-card-top">
      <button type="button" class="icon hub-back-card" data-cback aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button>
      <h3>${esc(title)}</h3>
    </div>
    <div class="hub-add"><input id="hubFolder" maxlength="24" value="${esc(f?.name || "")}" placeholder="${esc(tr("hub.folder.ph", "Например: Клиенты"))}" aria-label="${esc(tr("hub.folder.name", "Название папки"))}"><button class="btn sm">${esc(tr("hub.folder.save", "Сохранить"))}</button></div>
    <div class="hub-card-foot"><button type="button" class="btn ghost sm" data-cclose>${esc(tr("hub.close", "Закрыть"))}</button></div></form>`;
  sh.addEventListener("click", (ev) => { if (ev.target === sh || ev.target.closest("[data-cclose]") || ev.target.closest("[data-cback]")) closeCard(); });
  sh.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const name = sh.querySelector("#hubFolder").value.trim(); if (!name || busy) return;
    busy = true;
    try {
      const r = await changeMarks("/api/hub/folder", f ? { act: "rename", id: f.id, name } : { act: "create", name }); closeCard();
      if (putId) await setMark(putId, r.id, true); else { if (!f) seg = r.id; paintList(); }
    } catch (e) { toast(errText(e, tr("Не получилось", "Failed")), 5000); } finally { busy = false; }
  });
  document.body.append(sh); cardSheet = sh; pushNav(); sh.querySelector("#hubFolder").focus();
}

function folderMenu(btn) {
  const f = (S.folders || []).find((x) => x.id === seg); if (!f) return;
  const act = async (a) => { try { await changeMarks("/api/hub/folder", { act: a, id: f.id }); } catch (e) { toast(errText(e, tr("Не получилось", "Failed")), 5000); } if (bg) paintList(); };
  popMenu(btn, [
    { label: tr("hub.folder.rename", "Переименовать папку"), icon: "edit", run: () => folderForm(f.id) },
    { label: tr("hub.folder.remove", "Убрать папку"), sub: tr("hub.folder.remove_sub", "Чаты останутся в списке «Все»"), icon: "archive", run: async () => {
      await act("remove");
      if (typeof undoBar === "function") undoBar(tr("hub.folder.removed", "Папка «{n}» убрана", { n: f.name }), () => act("restore"), () => {}, 8000);
    } },
  ]);
}

function pickFolder(btn, id) {
  const row = annotate(buildChats(S, inboxRows, feedCache), S).find((x) => x.id === id);
  popMenu(btn, [
    ...(S.folders || []).map((f) => { const on = !!row?.folders.includes(f.id); return { label: f.name, icon: on ? "check" : "folder", on, run: () => setMark(id, f.id, !on) }; }),
    { label: tr("hub.folder.new_title", "Новая папка"), icon: "plus", run: () => folderForm("", id) },
  ]);
}

function closeCard() { cardSheet?.remove(); cardSheet = null; }
function closeViewer() { viewerSheet?.remove(); viewerSheet = null; }

function openMediaViewer(idx) {
  const x = feedMsgs[idx];
  if (!x || !x.url) return;
  closeViewer();
  const f = x.file || {};
  const name = f.name || (x.kind === "image" ? tr("hub.media.photo", "Фото") : x.kind === "video" ? tr("hub.media.video", "Видео") : tr("hub.media.file", "Файл"));
  const sz = fmtSize(f.size, langNow());
  const dur = fmtDur(f.seconds);
  const k = String(x.kind || "");
  let body = "";
  if (k === "image" || k === "sticker") body = `<img src="${esc(x.url)}" alt="${esc(name)}">`;
  else if (k === "video" || k === "video_note") body = `<video controls playsinline src="${esc(x.url)}"></video>`;
  else if (k === "voice" || k === "audio") body = `<audio controls src="${esc(x.url)}"></audio>`;
  else body = `<div class="hub-file">${ic("file", "s16")}<span class="hub-file-meta"><b>${esc(name)}</b>${sz ? `<small>${esc(sz)}</small>` : ""}</span></div>`;
  const sh = document.createElement("div");
  sh.className = "sheet-bg hub-viewer-bg";
  sh.innerHTML = `<div class="hub-viewer" role="dialog" aria-label="${esc(tr("hub.media.view", "Просмотр файла"))}">
    <div class="hub-viewer-head">
      <button type="button" class="icon hub-back-card" data-vback aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button>
      <b>${esc(name)}</b>
      <button type="button" class="icon" data-vclose aria-label="${esc(tr("hub.close", "Закрыть"))}">${ic("x")}</button>
    </div>
    <div class="hub-viewer-body">${body}</div>
    <div class="hub-viewer-foot">
      <span>${esc([sz, dur, x.channel || svcTitle(x.svc)].filter(Boolean).join(" · "))}</span>
      <a class="btn sm" href="${esc(x.url)}" download="${esc(name)}" target="_blank" rel="noopener">${ic("down", "s16")}${esc(tr("hub.media.download", "Скачать"))}</a>
    </div>
  </div>`;
  sh.addEventListener("click", (ev) => {
    if (ev.target === sh || ev.target.closest("[data-vback]") || ev.target.closest("[data-vclose]")) closeViewer();
  });
  document.body.append(sh);
  viewerSheet = sh;
  pushNav();
}

function openCard(eid) {
  closeCard();
  const e = S?.people?.find((x) => x.id === eid) || S?.agents?.find((x) => x.id === eid);
  if (!e) return;
  const sh = document.createElement("div");
  sh.className = "sheet-bg hub-card-bg";
  const merges = (S.merge_suggest || []).filter((m) => m.a.id === e.id || m.b.id === e.id);
  sh.innerHTML = `<div class="sheet hub-card" role="dialog" aria-label="${esc(tr("hub.card.title", "Карточка человека"))}">
    <div class="hub-card-top">
      <button type="button" class="icon hub-back-card" data-cback aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button>
      <span class="hub-av">${esc(ini(e.name))}</span>
      <h3>${esc(e.name)}</h3>
    </div>
    ${merges.map((m) => {
      const o = m.a.id === e.id ? m.b : m.a;
      return `<div class="hub-merge" data-mbox="${esc(o.id)}">
        <span>${esc(tr("hub.card.same", "Похоже, это один человек: «{n}».", { n: o.name }))}</span>
        <div class="acts"><button type="button" class="btn sm" data-mprev="${esc(e.id)}" data-other="${esc(o.id)}">${esc(tr("hub.card.merge", "Объединить…"))}</button></div>
      </div>`;
    }).join("")}
    ${(e.merged || []).map((m) => `<div class="hub-merge">
      <span>${esc(tr("hub.card.merged", "Объединён: «{n}». Его каналы — в этой ленте.", { n: m.name }))}</span>
      <div class="acts"><button type="button" class="btn ghost sm" data-mundo="${esc(m.id)}">${esc(tr("hub.card.unmerge", "Разъединить"))}</button></div>
    </div>`).join("")}
    <div class="hub-sec">${esc(tr("hub.card.channels", "Каналы"))}</div>
    <div class="hub-chs">
      ${e.channels.length ? e.channels.map((c) => `<div class="hub-chrow">
        <span class="hub-chico">${svcIcon(c.svc)}</span>
        <span class="hub-chtxt">
          <b>${esc(svcTitle(c.svc))}</b>${c.value ? " · " + esc(c.value) : ""}
          <small>${[c.chat ? tr("hub.ch.chat", "чат") : "", c.from ? tr("hub.ch.from", "из «{n}»", { n: c.from }) : ""].filter(Boolean).join(" · ")}</small>
        </span>
        <button type="button" class="x" data-unlink="${esc(c.id)}" aria-label="${esc(tr("hub.card.unlink", "Отвязать канал"))}" title="${esc(tr("hub.card.unlink", "Отвязать канал"))}">${ic("x", "s16")}</button>
      </div>`).join("") : `<div class="hub-note" style="padding:4px 0">${esc(tr("hub.no_channels", "Каналов нет"))}</div>`}
    </div>
    <div class="hub-sec">${esc(tr("hub.card.add", "Добавить канал"))}</div>
    <div class="hub-add">
      <select id="hubKind" aria-label="${esc(tr("hub.card.kind", "Канал"))}">${kinds().map(([k, t]) => `<option value="${k}">${esc(t)}</option>`).join("")}</select>
      <input id="hubVal" placeholder="${esc(tr("hub.card.addr", "+79990000000, @ник или почта"))}" aria-label="${esc(tr("hub.card.addr_lbl", "Адрес"))}">
      <button type="button" class="btn sm" data-addch="${esc(e.id)}">${esc(tr("hub.card.add", "Добавить канал"))}</button>
    </div>
    <div class="hub-card-foot">
      <button type="button" class="btn ghost sm" data-arch="${esc(e.id)}">${ic("archive", "s16")}${esc(tr("hub.card.archive", "В архив"))}</button>
      <button type="button" class="btn ghost sm" data-cclose>${esc(tr("hub.close", "Закрыть"))}</button>
    </div>
  </div>`;
  sh.addEventListener("click", (ev) => {
    const t = ev.target;
    if (t === sh || t.closest("[data-cclose]") || t.closest("[data-cback]")) return closeCard();
    const mp = t.closest("[data-mprev]"); if (mp) return mergePreview(mp.dataset.mprev, mp.dataset.other, mp.closest("[data-mbox]"));
    const mu = t.closest("[data-mundo]"); if (mu) return post("/api/hub/merge", { act: "undo", id: mu.dataset.mundo }, () => { view(e.id); openCard(e.id); });
    const a = t.closest("[data-addch]");
    if (a) {
      const v = sh.querySelector("#hubVal").value.trim();
      if (!v) return toast(tr("hub.new.need_addr", "Впишите адрес"), 3000);
      return post("/api/hub/channel", { act: "add", id: a.dataset.addch, svc: sh.querySelector("#hubKind").value, value: v }, () => { view(e.id); openCard(e.id); });
    }
    const u = t.closest("[data-unlink]");
    if (u) return confirmAsk(tr("hub.card.unlink.ask", "Отвязать и убрать канал? Переписка и история останутся, чат снова станет не привязанным."), () => post("/api/hub/channel", { act: "unlink", cid: u.dataset.unlink }, () => { view(e.id); openCard(e.id); }));
    const ar = t.closest("[data-arch]");
    if (ar) return confirmAsk(tr("hub.card.archive.ask", "Убрать человека в архив? Переписка и каналы останутся."), () => {
      closeCard();
      return post("/api/hub/entity", { act: "archive", id: ar.dataset.arch }, () => {
        sel = null;
        bg.classList.remove("hub-pick");
        archivedNote(ar.dataset.arch);
      });
    });
  });
  document.body.append(sh);
  cardSheet = sh;
  pushNav();
}

function openFreeCard(id) {
  closeCard();
  const [, svc, ...rest] = id.split(":"), chat = rest.join(":");
  const c = S?.unlinked?.find((x) => x.svc === svc && x.chat === chat);
  if (!c) return;
  const sg = (S.suggest || []).filter((x) => x.svc === svc && x.chat === chat);
  const sh = document.createElement("div");
  sh.className = "sheet-bg hub-card-bg";
  sh.innerHTML = `<div class="sheet hub-card" role="dialog" aria-label="${esc(tr("hub.link.title", "Привязать чат"))}">
    <div class="hub-card-top">
      <button type="button" class="icon hub-back-card" data-cback aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button>
      <span class="hub-av">${esc(ini(c.title || c.chat))}</span>
      <h3>${esc(c.title || c.chat)}</h3>
    </div>
    <div>${chip(svc, c.channel)}</div>
    ${sg.map((x) => `<div class="hub-merge">
      <span>${esc(tr("hub.link.suggest", "Похоже на «{n}» ({w}).", { n: x.name, w: x.why }))}</span>
      <div class="acts"><button type="button" class="btn sm" data-bind="${esc(x.entity)}" data-svc="${esc(svc)}" data-chat="${esc(chat)}">${esc(tr("hub.link.btn", "Связать"))}</button></div>
    </div>`).join("")}
    <div class="hub-sec">${esc(tr("hub.link.who", "Это человек"))}</div>
    <div class="hub-add">
      <select id="hubWho" aria-label="${esc(tr("hub.link.who", "Это человек"))}">${S.people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select>
      <button type="button" class="btn sm" data-bind-sel data-svc="${esc(svc)}" data-chat="${esc(chat)}"${S.people.length ? "" : " disabled"}>${esc(tr("hub.link.btn", "Связать"))}</button>
    </div>
    <div class="hub-card-foot">
      <button type="button" class="btn ghost sm" data-mk data-svc="${esc(svc)}" data-chat="${esc(chat)}" data-name="${esc(c.title || "")}">${esc(tr("hub.link.new", "Новый человек «{n}»", { n: (c.title || "").slice(0, 24) }))}</button>
      <button type="button" class="btn ghost sm" data-cclose>${esc(tr("hub.close", "Закрыть"))}</button>
    </div>
  </div>`;
  sh.addEventListener("click", (ev) => {
    const t = ev.target;
    if (t === sh || t.closest("[data-cclose]") || t.closest("[data-cback]")) return closeCard();
    const b = t.closest("[data-bind]");
    if (b) { closeCard(); return post("/api/hub/channel", { act: "add", id: b.dataset.bind, svc: b.dataset.svc, chat: b.dataset.chat, confirmed: true }, () => view(b.dataset.bind)); }
    const bs = t.closest("[data-bind-sel]");
    if (bs) { const target = sh.querySelector("#hubWho").value; closeCard(); return post("/api/hub/channel", { act: "add", id: target, svc: bs.dataset.svc, chat: bs.dataset.chat, confirmed: true }, () => view(target)); }
    const mk = t.closest("[data-mk]");
    if (mk) { closeCard(); return post("/api/hub/entity", { act: "create", kind: "human", name: mk.dataset.name || "Без имени" }, (e2) => post("/api/hub/channel", { act: "add", id: e2.id, svc: mk.dataset.svc, chat: mk.dataset.chat, confirmed: true }, () => view(e2.id))); }
  });
  document.body.append(sh);
  cardSheet = sh;
  pushNav();
}

async function delegateMsg(msg) {
  const from = msg.mine ? tr("hub.msg.you", "Вы") : (msg.from || "");
  const cleanLine = String(msg.text || "").replace(/\s+/g, " ").trim();
  const title = ((from ? from + ": " : "") + cleanLine).slice(0, 80) || tr("hub.send.placeholder", "Сообщение");
  const next = msg.svc === "mail" ? "Прочитать письмо" : "Ответить";
  const src = `hub:${msg.svc || "chat"}:${msg.chat || sel?.id || ""}:${Math.floor(msg.ts || 0)}`.slice(0, 200);
  try {
    let t;
    if (msg.inboxId) {
      try { t = await api("/api/inbox/task", { id: msg.inboxId }); }
      catch (_) { t = await api("/api/tasks/add", { title, text: cleanLine.slice(0, 2000), status: "todo", kind: "other", next, src }); }
    } else {
      t = await api("/api/tasks/add", { title, text: cleanLine.slice(0, 2000), status: "todo", kind: "other", next, src });
    }
    toast(t?.dup ? tr("hub.msg.task_dup", "Задача уже есть — «Задачи»") : tr("hub.msg.task_ok", "Задача создана — «Задачи»"), 6000,
      { label: tr("ov.act.task", "Открыть задачу"), run: () => part("msgact").then((m) => m.openTask(t)) });
    if (typeof tasksCount === "function") Promise.resolve(tasksCount()).catch(() => {});
  } catch (e) { toast(errText(e, tr("Не получилось", "Failed")), 4500); }
}

function openMsgMenu(btn, idx) {
  const msg = feedMsgs[idx];
  if (!msg) return;
  const items = [
    ...(PERS() ? [{ label: tr("hub.msg.delegate", "Поручить"), sub: tr("hub.msg.delegate_sub", "Сделать задачей"), icon: "tasks", run: () => delegateMsg(msg) }] : []),
    { label: tr("hub.msg.copy", "Копировать"), icon: "copy", run: () => typeof copyText === "function" && copyText(msg.text, tr("hub.msg.copied", "Скопировано")) },
  ];
  if (typeof popMenu === "function") popMenu(btn, items);
}

function openPlusMenu(btn) {
  const items = [
    { label: tr("hub.new.person", "Новый человек"), icon: "compose", run: () => newForm("human") },
    { label: tr("hub.imp.title", "Импорт контактов"), icon: "down", run: () => importView() },
    { label: tr("hub.match.menu", "Объединить контакты"), sub: tr("hub.match.sub", "Один человек в разных каналах"), icon: "team", run: () => part("hubmatch").then((m) => m.open()) },
  ];
  if (typeof popMenu === "function") popMenu(btn, items);
}

function openLightsMenu(btn) {
  const ls = S?.lights || [];
  const items = ls.length
    ? ls.map((l) => ({
      label: `${l.title} — ${lightLabel(l.state, l.text)}`,
      ...(l.state === "login" ? { sub: tr("hub.lights.signin", "Войти") } : {}),
      icon: l.state === "ok" ? "check" : l.state === "wait" ? "wait" : "warn",
      run: () => { if (l.state === "login") openChannelLogin(); },
    }))
    : [{ label: tr("hub.lights.none", "Каналы не подключены"), icon: "info", run: () => {} }];
  if (typeof popMenu === "function") popMenu(btn, items);
}

function openChatMenu(btn, eid) {
  const row = annotate(buildChats(S, inboxRows, feedCache), S).find((x) => x.id === eid), free = String(eid).startsWith("u:");
  const marks = row ? [
    { label: row.fav ? tr("hub.fav.off", "Убрать из избранного") : tr("hub.fav.on", "В избранное"), icon: row.fav ? "check" : "plus", run: () => setMark(eid, "fav", !row.fav) },
    { label: tr("hub.folder.put", "В папку…"), icon: "folder", run: () => setTimeout(() => pickFolder(btn, eid), 0) },
  ] : [];
  if (free) return popMenu(btn, [...marks, ...(row?.cls === "groups" || row?.cls === "channels" ? [] : [{ label: tr("hub.link.title", "Привязать чат"), icon: "team", run: () => openFreeCard(eid) }])]);
  const items = [
    ...marks,
    { label: tr("hub.card.title", "Карточка человека"), icon: "team", run: () => openCard(eid) },
    { label: tr("hub.card.add", "Добавить канал"), icon: "plus", run: () => openCard(eid) },
    { sep: true },
    { label: tr("hub.card.archive", "В архив"), icon: "archive", danger: true, run: () => confirmAsk(tr("hub.card.archive.ask", "Убрать человека в архив? Переписка и каналы останутся."), () => post("/api/hub/entity", { act: "archive", id: eid }, () => {
      sel = null;
      bg.classList.remove("hub-pick");
      archivedNote(eid);
    })) },
  ];
  if (typeof popMenu === "function") popMenu(btn, items);
}

function archivedNote(id) {                              // «В архиве» — с кнопкой «Вернуть»: ничего не пропадает без возврата
  const v = bg?.querySelector(".hub-view");
  if (!v) return;
  v.innerHTML = `<div class="hub-note">${esc(tr("hub.card.archived", "Человек в архиве. Переписка и каналы сохранены."))}
    <div class="acts"><button type="button" class="btn sm" data-unarch>${esc(tr("hub.card.restore", "Вернуть"))}</button></div></div>`;
  v.querySelector("[data-unarch]").onclick = () => post("/api/hub/entity", { act: "restore", id }, () => { v.innerHTML = ""; view(id); });
}

async function reloadList() {                            // только перечитать список; само действие не повторяется
  await load();
  if (loadErr) return listFail();
  paint(); if (sel) view(sel.id);
}
const listFail = () => toast(tr("hub.list_fail", "Действие выполнено, но список не обновился") + ". " + errText(loadErr, tr("Причина неизвестна", "Unknown reason")), 7000,
  { label: tr("Повторить", "Retry"), run: reloadList });

async function post(path, body, then) {
  if (busy) return; busy = true;
  try {
    const r = await api(path, body);
    await load();
    if (loadErr) return listFail();                       // действие прошло, список не обновился — «Повторить» перечитывает только список
    paint(); await (then ? then(r) : sel && view(sel.id));
  } catch (e) { toast(errText(e, tr("Не получилось", "Failed")), 5000); }
  finally { busy = false; }
}

function pushNav() {
  if (typeof history !== "undefined" && typeof history.pushState === "function") {
    try { history.pushState({ hub: 1 }, ""); } catch (_) {}
  }
}

function backToList() {
  if (!bg) return;
  saveCurrentState();
  gen++;
  manualVia = null;
  forceKey = "";
  pendingFile = null;
  stopMicIfOurs();
  const wasForm = !sel;
  bg.classList.remove("hub-pick");
  if (wasForm || (typeof window !== "undefined" && window.innerWidth > 700)) {
    sel = null;
    bg.querySelector(".hub-view").innerHTML = `<div class="hub-empty-view">${ic("chat")}<div>${esc(tr("hub.pick", "Выберите чат слева"))}</div></div>`;
  }
  paintList();
  const list = bg.querySelector(".hub-list");
  if (list) list.scrollTop = listScroll[tab] || 0;
}

function stepBack() {
  if (!bg) return;
  const hm = typeof document !== "undefined" ? [...document.querySelectorAll(".hm-sheet")] : [];
  const mp = cardSheet?.querySelector?.("[data-mpreview]");
  const act = stepBackAction({
    ask: typeof document !== "undefined" && !!document.querySelector(".ask-bg"),
    pop: typeof document !== "undefined" && !!document.querySelector(".pop"),
    viewer: !!viewerSheet,
    hubmatch: hm.length > 0,
    mergePreview: !!mp,
    card: !!cardSheet,
    subview: !!bg.classList.contains?.("hub-pick"),
  });
  if (act === "ignore") return;
  if (act === "pop") { if (typeof closePop === "function") closePop(); return; }
  if (act === "viewer") return closeViewer();
  if (act === "hubmatch") { hm[hm.length - 1]?.remove(); return; }
  if (act === "merge-preview") { const into = mp?.dataset?.mpreview; if (into) openCard(into); else closeCard(); return; }
  if (act === "card") return closeCard();
  if (act === "list") return backToList();
  if (typeof document === "undefined" || !document.querySelector(".sheet-bg")) close();
}

const onPop = () => { if (bg) stepBack(); };
const onTgBack = () => { if (bg) stepBack(); };

function close() {
  saveCurrentState();
  gen++;
  manualVia = null;
  forceKey = "";
  pendingFile = null;
  stopMicIfOurs();
  closeViewer();
  closeCard();
  seg = "all"; src = "";
  if (typeof closePop === "function") closePop();
  bg?.remove(); bg = null;
  document.removeEventListener("keydown", esc2);
  if (typeof window !== "undefined") window.removeEventListener?.("popstate", onPop);
  if (typeof tg !== "undefined" && tg?.BackButton) {
    try { tg.BackButton.offClick?.(onTgBack); tg.BackButton.hide?.(); } catch (_) {}
  }
}
const esc2 = (e) => {
  if (e.key !== "Escape" || e.defaultPrevented) return;
  stepBack();
};

export async function open() {
  if (bg) return;
  if (typeof navOpen === "function") navOpen(false);
  if (typeof part === "function") part("logos").then((m) => { logos = m; if (bg && S) paint(); }).catch(() => {});
  bg = document.createElement("div"); bg.className = "hub-bg"; bg.setAttribute("role", "dialog"); bg.setAttribute("aria-label", tr("hub.title", "Сообщения"));
  bg.innerHTML = `<div class="hub-top">
      <h2>${esc(tr("hub.title", "Сообщения"))}</h2>
      <div class="hub-lights-wrap">
        <div class="hub-lights"></div>
        <button type="button" class="hub-light-btn" data-lights aria-haspopup="menu" aria-label="${esc(tr("hub.lights.title", "Состояние каналов"))}"><i class="hub-dot"></i></button>
      </div>
      <div class="hub-top-acts">
        <button type="button" class="icon" data-plus aria-haspopup="menu" aria-label="${esc(tr("hub.add", "Добавить"))}" title="${esc(tr("hub.add", "Добавить"))}">${ic("plus")}</button>
        <button type="button" class="icon" data-x aria-label="${esc(tr("hub.close", "Закрыть"))}" title="${esc(tr("hub.close", "Закрыть"))}">${ic("x")}</button>
      </div>
    </div>
    <div class="hub-status-bar" id="hubStatusBar" role="status" hidden></div>
    <div class="hub-main">
      <div class="hub-side">
        <div class="hub-tabs"></div>
        <div class="hub-search">
          <span class="hub-sico">${ic("search", "s16")}</span>
          <input id="hubSearch" type="search" value="${esc(query)}" placeholder="${esc(tr("hub.search", "Поиск по людям и сообщениям"))}" aria-label="${esc(tr("hub.search", "Поиск по людям и сообщениям"))}">
          <button type="button" class="hub-qclear" data-qclear aria-label="${esc(tr("hub.search.clear", "Очистить поиск"))}"${query ? "" : " hidden"}>${ic("x", "s16")}</button>
        </div>
        <div class="hub-filters" hidden>
          <div class="hub-chips" data-segs role="group" aria-label="${esc(tr("hub.seg.aria", "Раздел"))}"></div>
          <div class="hub-chips" data-srcs role="group" aria-label="${esc(tr("hub.src.aria", "Откуда пришло"))}" hidden></div>
          <div class="hub-shown" role="status" hidden></div>
        </div>
        <div class="hub-list"><div class="hub-note">${esc(tr("hub.loading", "Загружаю…"))}</div></div>
      </div>
      <div class="hub-view">
        <div class="hub-empty-view">${ic("chat")}<div>${esc(tr("hub.pick", "Выберите чат слева"))}</div></div>
      </div>
    </div>`;
  document.body.append(bg); document.addEventListener("keydown", esc2);
  if (typeof window !== "undefined") window.addEventListener?.("popstate", onPop);
  if (typeof tg !== "undefined" && tg?.BackButton) {
    try { tg.BackButton.onClick?.(onTgBack); tg.BackButton.show?.(); } catch (_) {}
  }
  pushNav();
  bg.addEventListener("click", (e) => {
    const t = e.target;
    if (t.closest("[data-x]")) return close();
    if (t.closest("[data-feedretry]")) return sel && view(sel.id);
    if (t.closest("[data-back]")) return backToList();
    if (t.closest("[data-login]")) return openChannelLogin();
    if (t.closest("[data-attach]")) { bg.querySelector("#hubFileInp")?.click(); return; }
    if (t.closest("[data-fclear]")) return clearPendingFile();
    const mv = t.closest("[data-mview]"); if (mv) return openMediaViewer(+mv.dataset.mview);
    const tb = t.closest("[data-htab]");
    if (tb) {
      const list = bg.querySelector(".hub-list");
      if (list) listScroll[tab] = list.scrollTop;
      tab = tb.dataset.htab;
      seg = "all"; src = "";
      paintList();
      if (list) list.scrollTop = listScroll[tab] || 0;
      return;
    }
    if (t.closest("[data-qclear]")) {
      query = "";
      const inp = bg.querySelector("#hubSearch");
      if (inp) { inp.value = ""; inp.focus(); }
      bg.querySelector("[data-qclear]").hidden = true;
      return paintList();
    }
    const narrow = () => { bg.querySelector(".hub-list").scrollTop = 0; listScroll[tab] = 0; paintList(); };
    const sg = t.closest("[data-seg]"); if (sg) { seg = seg === sg.dataset.seg ? "all" : sg.dataset.seg; return narrow(); }
    const sc = t.closest("[data-src]"); if (sc) { src = src === sc.dataset.src ? "" : sc.dataset.src; return narrow(); }
    if (t.closest("[data-unfilter]")) { seg = "all"; src = ""; return narrow(); }
    if (t.closest("[data-newfolder]")) return folderForm("");
    const fm = t.closest("[data-foldermenu]"); if (fm) return folderMenu(fm);
    const lp = t.closest("[data-lights]"); if (lp) return openLightsMenu(lp);
    const pl = t.closest("[data-plus]"); if (pl) return openPlusMenu(pl);
    const cm = t.closest("[data-chatmenu]"); if (cm) return openChatMenu(cm, cm.dataset.chatmenu);
    const cd = t.closest("[data-card]"); if (cd) return openCard(cd.dataset.card);
    const fc = t.closest("[data-freecard]"); if (fc) return openFreeCard(fc.dataset.freecard);
    const mm = t.closest("[data-mmenu]"); if (mm) return openMsgMenu(mm, +mm.dataset.mmenu);
    const r = t.closest("[data-sel]"); if (r) return view(r.dataset.sel);
    const sd = t.closest("[data-send]"); if (sd) return sendMsg(sd);
    const cr = t.closest("[data-create]");
    if (cr) {
      const name = bg.querySelector("#hubName").value.trim();
      if (!name) return toast(tr("hub.new.need_name", "Впишите имя"), 3000);
      return post("/api/hub/entity", { act: "create", kind: cr.dataset.create, name }, (e2) => view(e2.id));
    }
  });
  bg.addEventListener("wheel", (e) => {                 // мышь: колесо листает ряд фильтров вбок
    const row = e.target.closest?.(".hub-chips");
    if (!row || row.scrollWidth <= row.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
    e.preventDefault(); row.scrollLeft += e.deltaY;
  }, { passive: false });
  bg.addEventListener("input", (e) => {
    if (e.target.id === "hubText") syncComposer();
    if (e.target.id === "hubSearch") {
      query = e.target.value;
      const clr = bg.querySelector("[data-qclear]");
      if (clr) clr.hidden = !query;
      paintList();
    }
  });
  bg.addEventListener("change", (e) => {
    if (e.target.id === "hubVia" && sel?.id) {
      manualVia = { id: sel.id, cid: e.target.value };
      paintChannelWarn();
      syncComposer();
    }
    if (e.target.id === "hubFileInp") {
      const f = e.target.files?.[0];
      if (!f) return;
      if (f.size > MAX_FILE_BYTES) {
        e.target.value = "";
        toast(tr("hub.media.too_big", "Файл больше 25 МБ — выберите файл поменьше."), 4500);
        return;
      }
      pendingFile = f;
      paintFileBar();
      syncComposer();
    }
  });
  if (!(await load())) {
    close();
    if (loadErr) toast(errText(loadErr, tr("hub.title", "Мессенджер") + " не открылся"), 7000, { label: tr("Повторить", "Retry"), run: open });
    return;
  }
  paint();
  if (sel?.id && typeof window !== "undefined" && window.innerWidth > 700) view(sel.id);
}

function giveBackText(entity, text) {                   // не ушло — текст возвращаем в поле, чтобы не набирать заново
  if (!text) return;
  const ta = bg?.querySelector("#hubText");
  if (sel?.id === entity && ta && !ta.value) { ta.value = text; syncComposer(); }
  if (!drafts[entity]) drafts[entity] = text;
}

async function watchSend(op, note, entity, text) {        // итог отправки: ушло / не ушло / исход неизвестен
  for (let i = 0; i < 45 && bg; i++) {
    await new Promise((r) => setTimeout(r, 2000));
    let r; try { r = await api("/api/hub/send/state?op=" + encodeURIComponent(op)); } catch (e) { continue; }
    if (!bg || !note.isConnected) return;
    if (r.state === "sent") {
      sendOp = null; forceKey = "";
      note.textContent = tr("hub.send.sent_ok", "Отправлено.");
      if (bg && sel?.id === entity) view(entity);
      return;
    }
    if (r.state === "failed") {
      sendOp = null; forceKey = ""; giveBackText(entity, text);
      note.textContent = r.why ? tr("hub.send.failed_why", "Не ушло: {w}", { w: r.why }) : tr("hub.send.failed", "Не ушло — повторите (в «Ждут вашего Да» есть причина).");
      return;
    }
    if (r.state === "unknown") {
      if (sel?.id !== entity || !sendOp) return;                // уже открыт другой человек — его кнопку не трогаем
      forceKey = sendOp.key;
      note.textContent = tr("hub.send.unknown", "Результат неизвестен: сообщение могло уйти. Проверьте переписку; если не ушло — «Отправить всё равно».");
      const b = bg.querySelector("[data-send]");
      if (b) { b.textContent = tr("hub.send.force", "Отправить всё равно"); b.classList.add("hub-force"); b.disabled = false; }
      return;
    }
  }
}

async function uploadFile(fields, file) {
  if (typeof DEMO !== "undefined" && DEMO) {
    return api("/api/hub/send-file", { ...fields, file_name: file.name, file_size: file.size, file_type: file.type || "" });
  }
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) if (v !== undefined && v !== null) fd.append(k, String(v));
  fd.append("file", file, file.name);
  const headers = typeof tg !== "undefined" && tg?.initData ? { "X-Telegram-Init-Data": tg.initData } : {};
  const res = await fetch("/api/hub/send-file", { method: "POST", credentials: "same-origin", headers, body: fd });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText || "Ошибка отправки файла");
  return data;
}

async function sendMsg(btn) {                           // нажатие — отправка; текст и файл не уходят иначе
  const via = bg.querySelector("#hubVia"), opt = via?.selectedOptions?.[0], ta = bg.querySelector("#hubText"), note = bg.querySelector("#hubSendNote");
  const text = ta?.value.trim() || "";
  const file = pendingFile;
  if ((!text && !file) || !via?.value || !opt || busy) return;
  const key = [btn.dataset.send, via.value, text, file?.name || ""].join("|");
  if (!sendOp || sendOp.key !== key) sendOp = { key, id: opId() };
  busy = true; btn.disabled = true; note.textContent = tr("hub.send.sending", "Отправляю…");
  try {
    const base = { id: btn.dataset.send.startsWith("u:") ? "" : btn.dataset.send, cid: via.value, svc: opt.dataset.svc, chat: opt.dataset.chat, text, op: sendOp.id, ...(forceKey && forceKey === key ? { force: true } : {}) };
    const r = file ? await uploadFile(base, file) : await api("/api/hub/send", base);
    forceKey = ""; btn.classList.remove("hub-force"); btn.innerHTML = ic("send");
    ta.value = "";
    delete drafts[btn.dataset.send];
    clearPendingFile();
    syncComposer();
    note.textContent = r.dup
      ? tr("hub.send.dup", "Это сообщение уже отправлено или отправляется: {svc} · {to}.", { svc: svcTitle(r.svc), to: r.to })
      : tr("hub.send.sending_to", "Отправляется: {svc} · {to}…", { svc: svcTitle(r.svc), to: r.to });
    watchSend(r.op || sendOp.id, note, btn.dataset.send, text);
  } catch (e) {
    note.textContent = sendErr(e, tr("Не отправилось", "Not sent")); toast(note.textContent, 5000);
    if (/Результат неизвестен/.test(e.message)) { forceKey = key; btn.textContent = tr("hub.send.force", "Отправить всё равно"); btn.classList.add("hub-force"); }
    btn.disabled = false;
  } finally { busy = false; syncComposer(); }
}

async function mergePreview(into, other, box) {        // предпросмотр: что поменяется, и только потом «Да»
  try {
    const pv = await api("/api/hub/merge", { act: "preview", into, id: other });
    box.dataset.mpreview = into;
    box.innerHTML = `<div class="hub-merge-top">
        <button type="button" class="icon hub-back-card" data-mback aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button>
        <b>${esc(tr("hub.card.merge.q", "Объединить «{a}» в «{b}»?", { a: pv.from.name, b: pv.into.name }))}</b>
      </div>
      <ul>${pv.moves.map((m) => `<li>${esc(svcTitle(m.svc))}${m.value ? " · " + esc(m.value) : ""}${m.chat ? " · " + esc(tr("hub.ch.chat", "чат")) : ""} — ${esc(tr("hub.card.merge.to_feed", "в общую ленту"))}</li>`).join("") || `<li>${esc(tr("hub.card.merge.no_ch", "каналов у него нет"))}</li>`}</ul>
      <span class="hub-note" style="padding:0">${esc(tr("hub.card.merge.note", "Ничего не удаляется и не переносится: каналы остаются у прежней записи, «Разъединить» вернёт всё как было."))}</span>
      <div class="acts"><button type="button" class="btn sm" data-mdo>${esc(tr("hub.card.merge.do", "Объединить"))}</button> <button type="button" class="btn ghost sm" data-mno>${esc(tr("hub.card.merge.no", "Не надо"))}</button></div>`;
    box.querySelector("[data-mdo]").onclick = () => post("/api/hub/merge", { act: "merge", into, id: other, confirmed: true }, () => { view(into); openCard(into); });
    box.querySelector("[data-mno]").onclick = () => openCard(into);
    box.querySelector("[data-mback]").onclick = () => openCard(into);
    pushNav();
  } catch (e) { toast(errText(e, tr("Не получилось", "Failed")), 5000); }
}

async function importView() {                           // импорт галочками: пульт показывает, человек отмечает
  saveCurrentState();
  gen++;
  manualVia = null;
  sel = null; bg.classList.add("hub-pick"); pushNav(); paintList();
  const v = bg.querySelector(".hub-view");
  v.innerHTML = `<div class="hub-head"><button type="button" class="icon hub-back always" data-back aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button><span class="hub-who-t"><b>${esc(tr("hub.imp.title", "Импорт контактов"))}</b></span></div><div class="hub-note">${esc(tr("hub.loading", "Загружаю…"))}</div>`;
  let d; try { d = await api("/api/hub/import"); } catch (e) { v.querySelector(".hub-note").textContent = errText(e, tr("hub.feed_fail", "Список не загрузился")); return; }
  const items = d.items || [], ok = (c) => !c.group;
  v.innerHTML = `<div class="hub-head"><button type="button" class="icon hub-back always" data-back aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button><span class="hub-who-t"><b>${esc(tr("hub.imp.title", "Импорт контактов"))}</b></span><button type="button" class="btn ghost sm" data-all>${esc(tr("hub.imp.all", "Отметить всех"))}</button></div>
    <div class="hub-feed"><div class="hub-imp">${items.map((c, i) => `<label class="${ok(c) ? "" : "off"}"><input type="checkbox" data-i="${i}"${ok(c) ? "" : " disabled"}><span class="t">${esc(c.title || c.chat)} ${chip(c.svc, c.channel)}<small>${c.group ? esc(tr("hub.imp.group", "группа — человеком не станет")) : c.source === "contacts" ? esc(tr("hub.imp.contacts", "из контактов, переписки нет")) : esc(c.line || "")}</small></span></label>`).join("") || `<div class="hub-note">${esc(tr("hub.imp.empty", "Некого импортировать: все чаты уже привязаны."))}</div>`}</div></div>
    <div class="hub-bar"><button type="button" class="btn" data-go disabled>${esc(tr("hub.imp.go", "Создать людей"))}</button><span class="hub-note" style="padding:0" data-cnt></span></div>`;
  const boxes = () => [...v.querySelectorAll("input[data-i]:not(:disabled)")];
  const sync = () => {
    const n = boxes().filter((x) => x.checked).length;
    v.querySelector("[data-go]").disabled = !n;
    v.querySelector("[data-cnt]").textContent = n ? tr("hub.imp.picked", "Отмечено: {n}", { n }) : tr("hub.imp.hint", "Отметьте тех, кого нужно завести");
  };
  v.addEventListener("change", sync); sync();
  v.querySelector("[data-all]")?.addEventListener("click", () => { boxes().forEach((x) => { x.checked = true; }); sync(); });
  v.querySelector("[data-go]").onclick = () => {
    const pick = boxes().filter((x) => x.checked).map((x) => items[+x.dataset.i]).map((c) => ({ svc: c.svc, chat: c.chat, name: c.title }));
    post("/api/hub/import", { items: pick, confirmed: true }, (r) => {
      toast(tr("hub.imp.done", "Создано: {n}", { n: r.created.length }) + (r.skipped.length ? tr("hub.imp.skipped", ", пропущено: {n}", { n: r.skipped.length }) : ""), 4000);
      bg.classList.remove("hub-pick");
      bg.querySelector(".hub-view").innerHTML = `<div class="hub-empty-view">${ic("chat")}<div>${esc(tr("hub.pick", "Выберите чат слева"))}</div></div>`;
    });
  };
}

function newForm(kind) {
  saveCurrentState();
  gen++;
  manualVia = null;
  sel = null; bg.classList.add("hub-pick"); pushNav(); paintList();
  bg.querySelector(".hub-view").innerHTML = `<div class="hub-head"><button type="button" class="icon hub-back always" data-back aria-label="${esc(tr("hub.back.step", "Назад"))}">${ic("back")}</button><span class="hub-who-t"><b>${esc(tr("hub.new.person", "Новый человек"))}</b></span></div>
    <div style="padding:14px">
      <div class="hub-add"><input id="hubName" maxlength="80" placeholder="${esc(tr("hub.new.name", "Имя"))}" aria-label="${esc(tr("hub.new.name", "Имя"))}"><button type="button" class="btn sm" data-create="${esc(kind)}">${esc(tr("hub.new.create", "Создать"))}</button></div>
      <div class="hub-note" style="padding:10px 0 0">${esc(tr("hub.new.note", "Каналы добавите после: адрес вручную или чат из списка. Человек не становится пользователем пульта."))}</div>
    </div>`;
  bg.querySelector("#hubName").focus();
}

function confirmAsk(text, ok) { if (typeof confirmDanger === "function") confirmDanger(text, ok); }
