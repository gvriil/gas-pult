// Подделка Baileys для настоящего wa_bridge.mjs: сокет проигрывает FAKE_SCRIPT — список событий connection.update,
// по одному на каждое подключение; FAKE_EVENTS — события messages.upsert (по одному объекту {type, messages}) после open.
import { EventEmitter } from "node:events";
export const DisconnectReason = { loggedOut: 401, restartRequired: 515, connectionReplaced: 440 };
export const Browsers = { ubuntu: () => ["x"] };
export const useMultiFileAuthState = async () => ({ state: { creds: { me: { id: "49@s.whatsapp.net" } } }, saveCreds() {} });
export const extractMessageContent = (m) => (m?.ephemeralMessage?.message || m?.viewOnceMessage?.message || m?.documentWithCaptionMessage?.message || m);
export const getContentType = (c) => Object.keys(c || {}).find((k) => k !== "messageContextInfo");
export const downloadMediaMessage = async (m) => Buffer.from(String(m?.message?.fake || "данные"));
const SCRIPT = JSON.parse(process.env.FAKE_SCRIPT || "[]"), EVENTS = JSON.parse(process.env.FAKE_EVENTS || "[]");
let n = 0;
export default function makeWASocket() {
  const ev = new EventEmitter(), step = SCRIPT[Math.min(n++, SCRIPT.length - 1)];
  process.stderr.write(JSON.stringify({ ev: "fake-connect", n }) + "\n");
  setTimeout(() => ev.emit("connection.update", step), 30);
  if (step?.connection === "open") EVENTS.forEach((e, i) => setTimeout(() => ev.emit("messages.upsert", e), 80 + i * 20));
  return { ev: { on: (e, f) => ev.on(e, f) }, user: { id: "49:1@s.whatsapp.net" }, sendMessage: async () => ({}),
    groupFetchAllParticipating: async () => ({}), updateMediaMessage: async (m) => m };
}
