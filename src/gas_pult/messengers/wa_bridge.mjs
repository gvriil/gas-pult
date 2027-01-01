// WhatsApp — связанное устройство через Baileys (неофициальный способ, см. экран выбора в панели).
// Запускает мост пульта (wa.py): node wa_bridge.mjs <папка входа>. Обмен — строки JSON:
//   stdout: {"ev":"qr","qr":…} | {"ev":"open","who":…} | {"ev":"msg",…} | {"ev":"sent","rid":…} | {"ev":"close",…}
//   stdin:  {"op":"pair","phone":…,"rid":…} — код привязки; {"op":"send","to":…,"text":…,"rid":…} — только из подтверждённого черновика (проверяет мост на Python).
// Файлы входа — 0600 (umask), в папке данных человека; в stdout ключей нет.
import { createInterface } from "node:readline";
import { writeFile, chmod } from "node:fs/promises";
process.umask(0o077);
const { default: makeWASocket, useMultiFileAuthState, DisconnectReason, Browsers, extractMessageContent, getContentType,
  downloadMediaMessage } = await import("@whiskeysockets/baileys");
const { default: pino } = await import("pino");

const dir = process.argv[2];
const out = (x) => process.stdout.write(JSON.stringify(x) + "\n");
// Диагностика в stderr → host.log моста (без секретов: только события, коды и тексты ошибок соединения).
const log = (x) => process.stderr.write(JSON.stringify({ t: new Date().toISOString(), ...x }) + "\n");
const MAX_TEXT = 2000;
// Что внутри сообщения (T591 шаг 0, 25.12): раньше терялось всё без текста — голосовые, фото, файлы, кружки и свои с
// телефона. Разбираем содержимое (обёртки «исчезающее», «одноразовое», «документ с подписью» снимает Baileys) и отдаём
// вид, подпись, сведения о файле и то, что нужно для скачивания по запросу (``media``, попадает только в файл 0600).
const KINDS = { conversation: "text", extendedTextMessage: "text", imageMessage: "image", videoMessage: "video", ptvMessage: "video_note",
  audioMessage: "audio", documentMessage: "file", stickerMessage: "sticker", contactMessage: "contact", contactsArrayMessage: "contact",
  locationMessage: "location", liveLocationMessage: "location", pollCreationMessage: "poll", pollCreationMessageV3: "poll" };
const SKIP = new Set(["protocolMessage", "reactionMessage", "senderKeyDistributionMessage", "messageContextInfo", "pollUpdateMessage",
  "keepInChatMessage", "encReactionMessage", "stickerSyncRmrMessage"]);
const num = (x) => (x == null ? 0 : typeof x === "number" ? x : typeof x.toNumber === "function" ? x.toNumber() : Number(x) || 0);
function describe(message) {
  const c = extractMessageContent(message);
  if (!c) return null;
  const type = getContentType(c);
  if (!type || SKIP.has(type)) return null;
  const body = c[type];
  let kind = KINDS[type] || "other", caption = "";
  if (type === "conversation") caption = String(body || "");
  else if (type === "extendedTextMessage") caption = String(body?.text || "");
  else caption = String(body?.caption || "");
  if (kind === "audio" && body?.ptt) kind = "voice";
  if (kind === "video" && body?.gifPlayback) kind = "gif";
  const file = {};
  if (body && typeof body === "object") {
    if (body.fileName) file.name = String(body.fileName).slice(0, 120);
    if (body.mimetype) file.mime = String(body.mimetype).slice(0, 80);
    if (body.fileLength != null) file.size = num(body.fileLength);
    if (body.seconds != null) file.seconds = num(body.seconds);
    if (type === "contactMessage" && body.displayName) file.name = String(body.displayName).slice(0, 80);
  }
  const media = ["image", "video", "video_note", "gif", "audio", "voice", "file", "sticker"].includes(kind) && body?.mediaKey ? { type, body } : null;
  return { kind, text: caption.slice(0, MAX_TEXT), file: Object.keys(file).length ? file : undefined, media };
}
// Buffer/Uint8Array/Long → JSON, который можно прочитать обратно (для скачивания позже).
const pack = (v) => JSON.stringify(v, (k, x) => (x instanceof Uint8Array ? { $b64: Buffer.from(x).toString("base64") }
  : x && typeof x === "object" && "low" in x && "high" in x && typeof x.toNumber === "function" ? x.toNumber() : x));
const unpack = (s) => JSON.parse(s, (k, x) => (x && typeof x === "object" && typeof x.$b64 === "string" ? Buffer.from(x.$b64, "base64") : x));
function item(m, d) {
  const jid = m.key.remoteJid, who = m.key.participant || "", name = m.pushName || "";
  return { id: m.key.id, chat: jid, name: m.key.fromMe ? "" : name, from: m.key.fromMe ? "Вы" : name, me: !!m.key.fromMe,
    ts: Number(m.messageTimestamp) || Date.now() / 1000, text: d.text, kind: d.kind, ...(d.file ? { file: d.file } : {}),
    ...(who ? { sender: who.split("@")[0] } : {}), ...(d.media ? { media: pack(d.media) } : {}) };
}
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
  // Телефон за внутренним номером (lid): у контакта Baileys — phoneNumber / lid; в сообщении — remoteJidAlt. Пары идут в
  // Python (phones.json, 0600) для объединения контактов; значения в лог не пишем.
  const phones = (rows) => {
    const list = [];
    for (const x of rows || []) {
      if (!x?.id) continue;
      if (x.id.endsWith("@lid") && x.phoneNumber) list.push([x.id, x.phoneNumber]);
      else if (x.id.endsWith("@s.whatsapp.net") && x.lid) list.push([x.lid, x.id]);
    }
    if (list.length) out({ ev: "phones", list });
  };
  sock.ev.on("contacts.upsert", (c) => { names(c); phones(c); });
  sock.ev.on("contacts.update", (c) => { names(c); phones(c); });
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
      const d = describe(m.message), jid = m.key.remoteJid, ts = Number(m.messageTimestamp) || 0;
      if (!d || !jid || jid === "status@broadcast" || ts < since) continue;
      const n = per.get(jid) || 0; if (n >= HIST_PER_CHAT) continue; per.set(jid, n + 1);
      items.push(item(m, d));
    }
    for (let i = 0; i < items.length; i += 100) out({ ev: "history", items: items.slice(i, i + 100) });
    log({ ev: "history", chats: (chats || []).length, messages: (messages || []).length, kept: items.length });
  });
  // Все виды событий: notify — новое; append — своё с телефона и то, что пришло, пока мост спал (раньше отбрасывалось).
  // Повторы по id снимает Python (inbox_append). Тексты в лог не пишем — только счётчики по видам.
  sock.ev.on("messages.upsert", ({ messages, type }) => {
    const items = [], kinds = {};
    const alts = messages.filter((m) => m.key?.remoteJidAlt && m.key.remoteJid).map((m) => [m.key.remoteJid, m.key.remoteJidAlt]);
    if (alts.length) out({ ev: "phones", list: alts });
    for (const m of messages) {
      if (!m.key?.remoteJid || m.key.remoteJid === "status@broadcast") continue;
      const d = describe(m.message);
      if (!d) continue;
      items.push(item(m, d)); kinds[d.kind] = (kinds[d.kind] || 0) + 1;
    }
    if (!items.length) return;
    for (const x of items) out({ ev: "msg", ...x });
    log({ ev: "upsert", type, n: items.length, kinds });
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
  if (r.op === "download") {                          // вложение по запросу: сразу в файл 0600, лимит размера; содержимое не логируем
    const done = (x) => out({ ev: "downloaded", rid: r.rid, ...x });
    try {
      if (!sock) return done({ error: "соединение ещё не готово" });
      const { type, body } = unpack(String(r.media)), max = Number(r.max) || 0;
      if (max && Number(body?.fileLength) > max) return done({ error: "too_big", size: Number(body.fileLength) });
      const buf = await downloadMediaMessage({ key: r.key, message: { [type]: body } }, "buffer", {},
        { reuploadRequest: sock.updateMediaMessage });
      if (max && buf.length > max) return done({ error: "too_big", size: buf.length });
      await writeFile(String(r.path), buf, { mode: 0o600 });
      await chmod(String(r.path), 0o600);
      log({ ev: "download", ok: true, size: buf.length });
      done({ size: buf.length });
    } catch (e) { log({ ev: "download", ok: false }); done({ error: String(e?.message || e).slice(0, 200) }); }
    return;
  }
  if (r.op !== "send") return;
  try { const sent = await sock.sendMessage(r.to, { text: String(r.text) }); out({ ev: "sent", rid: r.rid, id: sent?.key?.id || "" }); }
  catch (e) { out({ ev: "sent", rid: r.rid, error: String(e?.message || e).slice(0, 300) }); }
}).on("close", () => process.exit(0));                // мост на Python закрылся — выходим и мы
await connect();
