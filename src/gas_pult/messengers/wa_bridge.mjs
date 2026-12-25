// WhatsApp — связанное устройство через Baileys (неофициальный способ, см. экран выбора в панели).
// Запускает мост пульта (wa.py): node wa_bridge.mjs <папка входа>. Обмен — строки JSON:
//   stdout: {"ev":"qr","qr":…} | {"ev":"open","who":…} | {"ev":"msg",…} | {"ev":"sent","rid":…} | {"ev":"close",…}
//   stdin:  {"op":"pair","phone":…,"rid":…} — код привязки; {"op":"send","to":…,"text":…,"rid":…} — только из подтверждённого черновика (проверяет мост на Python).
// Файлы входа — 0600 (umask), в папке данных человека; в stdout ключей нет.
import { createInterface } from "node:readline";
process.umask(0o077);
const { default: makeWASocket, useMultiFileAuthState, DisconnectReason, Browsers } = await import("@whiskeysockets/baileys");
const { default: pino } = await import("pino");

const dir = process.argv[2];
const out = (x) => process.stdout.write(JSON.stringify(x) + "\n");
// Диагностика в stderr → host.log моста (без секретов: только события, коды и тексты ошибок соединения).
const log = (x) => process.stderr.write(JSON.stringify({ t: new Date().toISOString(), ...x }) + "\n");
const text = (m) => m?.conversation || m?.extendedTextMessage?.text || m?.imageMessage?.caption || m?.videoMessage?.caption || "";
let sock = null, failures = 0;

async function connect() {
  const { state, saveCreds } = await useMultiFileAuthState(dir);
  sock = makeWASocket({ auth: state, logger: pino({ level: "silent" }), browser: Browsers.ubuntu("Chrome"),
    markOnlineOnConnect: false, syncFullHistory: false, shouldSyncHistoryMessage: () => true });   // телефон присылает недавнюю историю при привязке
  sock.ev.on("creds.update", saveCreds);
  sock.ev.on("connection.update", (u) => {
    if (u.connection || u.qr || u.lastDisconnect) log({ ev: "conn", connection: u.connection || "", qr: !!u.qr, code: u.lastDisconnect?.error?.output?.statusCode || "", msg: String(u.lastDisconnect?.error?.message || "").slice(0, 200) });
    if (u.qr) out({ ev: "qr", qr: u.qr });
    if (u.isNewLogin) out({ ev: "scanned" });          // QR отсканирован, идёт связывание
    if (u.connection === "open") failures = 0;
    if (u.connection === "open") out({ ev: "open", who: String(sock.user?.id || "").split(":")[0].split("@")[0] });
    if (u.connection === "close") {
      const code = u.lastDisconnect?.error?.output?.statusCode;
      if (code === DisconnectReason.loggedOut) { out({ ev: "close", reason: "logged_out" }); process.exit(0); }
      if (code === DisconnectReason.restartRequired) return setTimeout(connect, 0);   // после скана — переподключиться
      out({ ev: "close", reason: String(code || "") });
      if (!state.creds.me) process.exit(0);           // QR так и не отсканировали — не крутить новые QR без человека
      if (code === DisconnectReason.connectionReplaced) { log({ ev: "conflict", note: "вход открыт в другом месте (440): остановка без переподключения" }); process.exit(0); }
      // Обрыв: пауза растёт 3 → 6 → 12 … до 5 минут и сбрасывается на открытом соединении (раньше — каждые 3 с: 25.12 набралось 111 повторов «503» за 10 минут).
      const wait = Math.min(300000, 3000 * 2 ** Math.min(failures++, 7));
      log({ ev: "retry", in_s: Math.round(wait / 1000) });
      setTimeout(connect, wait);
    }
  });
  // Имена контактов и групп: Python хранит {jid: имя}; тексты сообщений в stderr/лог не пишем — только счётчики.
  const names = (rows, key) => {
    const list = [];
    for (const x of rows || []) { const n = x.name || x.notify || x.verifiedName || x.subject || ""; if (x.id && n) list.push([x.id, String(n).slice(0, 80)]); }
    if (list.length) out({ ev: "names", list });
  };
  sock.ev.on("contacts.upsert", (c) => names(c));
  sock.ev.on("contacts.update", (c) => names(c));
  sock.ev.on("chats.upsert", (c) => names(c));
  sock.ev.on("chats.update", (c) => names(c));
  sock.ev.on("groups.upsert", (g) => names(g));
  sock.ev.on("connection.update", async (u) => {
    if (u.connection !== "open") return;
    try { names(Object.values(await sock.groupFetchAllParticipating())); } catch { /* названия групп — не критично */ }
  });
  // История при привязке: последние HIST_DAYS дней, до HIST_PER_CHAT сообщений на чат (без полного архива).
  const HIST_DAYS = 14, HIST_PER_CHAT = 30;
  sock.ev.on("messaging-history.set", ({ chats, contacts, messages }) => {
    names(contacts); names(chats);
    const since = Date.now() / 1000 - HIST_DAYS * 86400, per = new Map(), items = [];
    for (const m of [...(messages || [])].sort((a, b) => Number(b.messageTimestamp) - Number(a.messageTimestamp))) {
      const t = text(m.message), jid = m.key.remoteJid, ts = Number(m.messageTimestamp) || 0;
      if (!t || !jid || jid === "status@broadcast" || ts < since) continue;
      const n = per.get(jid) || 0; if (n >= HIST_PER_CHAT) continue; per.set(jid, n + 1);
      items.push({ id: m.key.id, chat: jid, name: m.pushName || "", from: m.key.fromMe ? "Вы" : (m.pushName || ""), me: !!m.key.fromMe, ts, text: t.slice(0, 2000) });
    }
    for (let i = 0; i < items.length; i += 100) out({ ev: "history", items: items.slice(i, i + 100) });
    log({ ev: "history", chats: (chats || []).length, messages: (messages || []).length, kept: items.length });
  });
  sock.ev.on("messages.upsert", ({ messages, type }) => {
    if (type !== "notify") return;
    for (const m of messages) {
      const t = text(m.message);
      if (m.key.fromMe || !t || m.key.remoteJid === "status@broadcast") continue;
      out({ ev: "msg", id: m.key.id, chat: m.key.remoteJid, name: m.pushName || "", from: m.pushName || "", ts: Number(m.messageTimestamp) || Date.now() / 1000, text: t.slice(0, 2000) });
    }
  });
}

createInterface({ input: process.stdin }).on("line", async (line) => {
  let r; try { r = JSON.parse(line); } catch { return; }
  if (r.op === "pair") {                              // вход по коду на этом же телефоне (без QR)
    if (!sock) { out({ ev: "pair", rid: r.rid, error: "соединение ещё не готово" }); return; }
    try { const code = await sock.requestPairingCode(String(r.phone)); log({ ev: "pair", ok: true }); out({ ev: "pair", rid: r.rid, code }); }
    catch (e) { log({ ev: "pair", ok: false, msg: String(e?.message || e).slice(0, 200) }); out({ ev: "pair", rid: r.rid, error: String(e?.message || e).slice(0, 300) }); }
    return;
  }
  if (r.op !== "send") return;
  try { await sock.sendMessage(r.to, { text: String(r.text) }); out({ ev: "sent", rid: r.rid }); }
  catch (e) { out({ ev: "sent", rid: r.rid, error: String(e?.message || e).slice(0, 300) }); }
}).on("close", () => process.exit(0));                // мост на Python закрылся — выходим и мы
await connect();
