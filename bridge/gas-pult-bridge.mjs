#!/usr/bin/env node
// Мост пульта к браузеру пользователя (Mac, Windows, Linux) — один файл, Node 22+, без зависимостей.
//
//   node gas-pult-bridge.mjs pair https://<адрес панели> <КОД>   — привязать компьютер (код — панель → Настройки → Компьютеры)
//   node gas-pult-bridge.mjs                                      — работать: держит связь с пультом
//   node gas-pult-bridge.mjs allow <домен>                        — разрешить сайт из запретного списка (банк, госуслуги)
//   node gas-pult-bridge.mjs status                               — что настроено
//
// Мост сам подключается к пульту (исходящий WebSocket, wss) и локально запускает Playwright MCP в режиме
// --extension (Microsoft, Apache-2.0): управление уже открытым Chrome/Edge, где вы вошли в свои сервисы. Нужно
// расширение «Playwright Extension» в браузере. Команды агентов пульта приходят сюда, ответы уходят обратно.
// «Сохранить на компьютер» — файл в папку Загрузки (save_to_computer). Заметки, Напоминания, Календарь Мака — через
// osascript; новая заметка или напоминание — только после «Да» человека в пульте. Банки и госуслуги — выключены, пока вы сами их
// не разрешите командой allow (прочитав правила сервиса: автоматизация там может быть запрещена).
// Настройки — ~/.gas-pult-bridge.json (только для вас: 0600).

import { spawn, execFile } from "node:child_process";
import { createInterface } from "node:readline";
import { existsSync, lstatSync, mkdirSync, readFileSync, writeFileSync, chmodSync, readdirSync, statSync, rmSync, realpathSync } from "node:fs";
import { homedir, hostname, platform, tmpdir } from "node:os";
import { join, basename, dirname, delimiter, sep, isAbsolute } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";

// Установщик с панели (install.sh / install.ps1) кладёт свой Node в папку пользователя и запускает мост без Терминала
// (LaunchAgent, «Автозагрузка»): npx берём рядом с этим node, а не из PATH системы.
process.env.PATH = dirname(process.execPath) + delimiter + (process.env.PATH || "");

// Версия моста: растёт с каждым изменением файла. Самообновление не ставит версию старее своей (GAS-70, 30.11).
export const BRIDGE_VERSION = "2026.12.04.2";
const PW_MCP = "@playwright/mcp@0.0.85";                 // выпуск 09.11.2026 (старше 14 дней — правило портфеля)
const CONF = join(homedir(), ".gas-pult-bridge.json");
const BLOCKED = ["gosuslugi.ru", "nalog.gov.ru", "nalog.ru", "pfr.gov.ru", "sfr.gov.ru", "mos.ru", "sberbank.ru", "sber.ru",
  "tbank.ru", "tinkoff.ru", "vtb.ru", "alfabank.ru", "raiffeisen.ru", "gazprombank.ru", "psbank.ru", "open.ru", "rshb.ru",
  "pochtabank.ru", "sovcombank.ru", "mkb.ru", "paypal.com", "revolut.com", "wise.com", "bunq.com", "n26.com"];
const SAVE_TOOL = {
  name: "save_to_computer",
  description: "Сохранить файл на компьютер пользователя в папку Загрузки (или подпапку). Текст — content, двоичное — " +
    "content_base64. Существующий файл не перезаписывается — к имени добавляется номер.",
  inputSchema: { type: "object", properties: { name: { type: "string" }, content: { type: "string" },
    content_base64: { type: "string" }, folder: { type: "string", description: "подпапка в Загрузках" } }, required: ["name"] },
};

// Уровень 1 «руки на компьютере» (владелец 17.11): белый список, без свободной командной строки. Каждое действие —
// в журнал устройства на сервере пульта (как и всё, что идёт через мост).
const MAC_TOOLS = [
  { name: "list_dir", description: "Список файлов и папок в папке пользователя (внутри домашней папки). Скрытые — нет.",
    inputSchema: { type: "object", properties: { path: { type: "string", description: "путь от домашней папки, например Documents" } } } },
  { name: "open_app", description: "Открыть программу на Маке по имени (из /Applications или /System/Applications), например Safari, Notes.",
    inputSchema: { type: "object", properties: { name: { type: "string" } }, required: ["name"] } },
  { name: "screenshot", description: "Снимок экрана компьютера (JPEG, длинная сторона до 1600 px). На macOS нужно разрешение «Запись экрана» для Терминала. Несколько мониторов (расширенный рабочий стол) — display: 1 основной, 2, 3…",
    inputSchema: { type: "object", properties: { display: { type: "integer", minimum: 1, maximum: 9, description: "номер дисплея; нет — основной" } } } },
];
// Терминал на компьютере (владелец 21.11): только команды из белого списка, каждая — после «Да» человека в пульте.
// Сервер проверяет строку и делает черновик; сюда приходит готовый список аргументов с отметкой _confirmed — мост
// проверяет его ещё раз сам. Без оболочки: execFile, ни конвейеров, ни подстановок.
export const RUN_TOOL = { name: "run_allowed",
  description: "Команда на компьютере пользователя — только из белого списка: ls [-l|-a|-la|-lh] [папка в доме]; df -h; " +
    "du -sh <папка в доме>; open <файл или папка в доме> (документы, картинки, музыка, видео — не программы; macOS); " +
    "ping -c 3 <адрес сайта>; brew list (macOS); sw_vers (macOS); uptime. Без ; | & $( ) кавычек и «..». " +
    "Каждая — только после «Да» человека: первый вызов вернёт черновик; после подтверждения вызовите снова с draft. " +
    "На Windows — пока только ping.",
  inputSchema: { type: "object", properties: { command: { type: "string", description: "например: df -h" },
    draft: { type: "string", description: "id черновика — только после «Да» человека; первый вызов — без него" } }, required: ["command"] } };
const DOC_EXT = new Set(("pdf txt rtf md csv doc docx xls xlsx ppt pptx odt ods odp pages numbers key jpg jpeg png gif heic " +
  "webp bmp tif tiff mp3 m4a wav aac flac mp4 mov m4v avi mkv epub").split(" "));
const BAD = /[;|&$`<>(){}[\]*?!\\"'\n\r\t#%^=]/;

export function checkArgv(argv, home = homedir(), os = platform()) {
  const no = (t) => { throw new Error(t || "команды нет в белом списке"); };
  if (!Array.isArray(argv) || !argv.length || argv.some((x) => typeof x !== "string" || BAD.test(x) || x.split(/[\\/]/).includes(".."))) no();
  const [p, ...a] = argv, key = argv.join(" ");
  const inHome = (x) => {
    if (!x || x.startsWith("-") || x.startsWith("/") || /^[a-z]:/i.test(x)) no("только путь внутри домашней папки");
    const real = realpathSync(join(home, x.replace(/^~[\\/]?/, ""))), base = realpathSync(home);
    if (real !== base && !real.startsWith(base + sep)) no("только путь внутри домашней папки");
    return real;
  };
  if (os === "win32" && p !== "ping") no("на Windows — пока только ping");
  if (p === "ls") {
    const flags = a.filter((x) => x.startsWith("-")), rest = a.filter((x) => !x.startsWith("-"));
    if (flags.length > 1 || (flags.length && !["-l", "-a", "-la", "-al", "-lh"].includes(flags[0])) || rest.length > 1) no("ls: -l, -a, -la, -lh и одна папка");
    return ["ls", ...flags, ...(rest.length ? [inHome(rest[0])] : [])];
  }
  if (p === "df") { if (key !== "df -h") no("df: только df -h"); return ["df", "-h"]; }
  if (p === "du") { if (a.length !== 2 || a[0] !== "-sh") no("du: только du -sh <папка>"); return ["du", "-sh", inHome(a[1])]; }
  if (p === "open") {
    if (os !== "darwin") no("open — только на macOS");
    if (a.length !== 1) no("open: один файл или папка");
    const real = inHome(a[0]), last = basename(real), ext = last.includes(".") && !/^\.[^.]*$/.test(last) ? last.split(".").pop().toLowerCase() : "";
    if (ext && !DOC_EXT.has(ext)) no(`open: файлы .${ext} не открываю — только документы, картинки, музыку, видео и папки`);
    if (!ext && !statSync(real).isDirectory()) no("open: файл без расширения не открываю");
    return ["open", real];
  }
  if (p === "ping") {
    const host = String(a[2] || "").toLowerCase();
    if (a.length !== 3 || a[0] !== "-c" || a[1] !== "3" || !/^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?)*$/.test(host)) no("ping: только ping -c 3 <адрес сайта>");
    return os === "win32" ? ["ping", "-n", "3", host] : ["ping", "-c", "3", host];
  }
  if (p === "brew") { if (os !== "darwin" || key !== "brew list") no("brew: только brew list на macOS"); return ["brew", "list"]; }
  if (p === "sw_vers" || p === "uptime") { if (a.length || (p === "sw_vers" && os !== "darwin")) no(); return [p]; }
  return no();
}

// Окружение дочерних процессов — по белому списку (T072 п.1, 04.12). Раньше `...process.env` отдавал им всё, что есть у
// моста: токены, ключи API, GAS_PULT_*. Теперь — только то, без чего программа не работает: путь, дом, язык, терминал,
// временные папки, системные переменные Windows, display, прокси и настройки npm (без ключей). Любое имя с TOKEN, SECRET,
// KEY, PASS, AUTH, CRED отбрасывается даже из списка; значения с переводом строки и нулевым символом — тоже. Явные
// добавки (`extra`: PATH, GAS_PULT_BRIDGE_BROWSER, путь браузера) — как есть, но тоже без \n.
const ENV_ALLOW = /^(PATH|HOME|USER|USERNAME|LOGNAME|SHELL|LANG|LANGUAGE|LC_[A-Z_]+|TERM|COLORTERM|TZ|TMPDIR|TEMP|TMP|SystemRoot|windir|COMSPEC|PATHEXT|USERPROFILE|APPDATA|LOCALAPPDATA|ProgramData|ProgramFiles(\(x86\))?|ProgramW6432|HOMEDRIVE|HOMEPATH|DISPLAY|WAYLAND_DISPLAY|XDG_[A-Z_]+|PLAYWRIGHT_BROWSERS_PATH|HTTPS?_PROXY|NO_PROXY|http_proxy|https_proxy|no_proxy|npm_config_[a-z_]+|NPM_CONFIG_[A-Z_]+)$/;
const ENV_SECRET = /(TOKEN|SECRET|KEY|PASS|AUTH|CRED)/i;
const envOk = (v) => typeof v === "string" && !/[\n\r\0]/.test(v);
export function childEnv(extra = {}, base = process.env) {
  const out = {};
  for (const [k, v] of Object.entries(base)) {
    if (!ENV_ALLOW.test(k) || ENV_SECRET.test(k) || !envOk(v)) continue;
    if (/^(https?_proxy)$/i.test(k) && /\/\/[^/]*:[^/]*@/.test(v)) continue;       // прокси с паролем в адресе — не отдаём
    out[k] = v;
  }
  for (const [k, v] of Object.entries(extra)) if (envOk(v)) out[k] = v;
  return out;
}

export async function runAllowed(args = {}, run = execFile, home = homedir(), os = platform()) {
  if (!args._confirmed) throw new Error("команда — только после «Да» человека в пульте: сначала черновик");
  const [cmd, ...rest] = checkArgv(args.argv, home, os);
  const env = childEnv({ PATH: `${process.env.PATH}${delimiter}/opt/homebrew/bin${delimiter}/usr/local/bin` });
  return new Promise((ok) => run(cmd, rest, { timeout: 60000, maxBuffer: 2 << 20, cwd: home, env, shell: false },
    (e, out, err) => {
      const text = `${out || ""}${err ? "\n" + err : ""}`.trim().slice(0, 20000);
      ok(e && !text ? `не выполнилось: ${e.message}` : text || "(пусто)");
    }));
}

const exec = (cmd, args) => new Promise((ok, no) => execFile(cmd, args, { timeout: 20000 }, (e, out) => (e ? no(e) : ok(out))));

// Заметки, Напоминания, Календарь на Маке (GAS-15, владелец 18.11) — через osascript (JXA), без чужих программ.
// Аргументы уходят в скрипт строкой JSON (argv), в текст скрипта ничего не подставляется. Запись (notes_create,
// reminders_create) мост выполняет только с отметкой пульта _confirmed: её ставит сервер после «Да» человека.
// Права macOS «Автоматизация» спрашиваются по одной программе при первом обращении к ней.
export const APPLE_JS = {
  notes_list: `function run(argv){const a=JSON.parse(argv[0]);const N=Application("Notes");const q=(a.query||"").toLowerCase();
const folders=[],rows=[];N.folders().forEach(f=>{const fn=f.name();folders.push(fn);if(a.folder&&fn!==a.folder)return;
const ids=f.notes.id(),names=f.notes.name(),mods=f.notes.modificationDate();const txt=q?f.notes.plaintext():null;
for(let i=0;i<ids.length;i++){if(q&&names[i].toLowerCase().indexOf(q)<0&&String(txt[i]||"").toLowerCase().indexOf(q)<0)continue;
rows.push({id:ids[i],name:names[i],folder:fn,modified:mods[i].toISOString()});}});
rows.sort((x,y)=>y.modified<x.modified?-1:1);return JSON.stringify({folders:folders,total:rows.length,notes:rows.slice(0,a.limit)});}`,
  notes_get: `function run(argv){const a=JSON.parse(argv[0]);const n=Application("Notes").notes.byId(a.id);
let folder="";try{folder=n.container().name();}catch(e){}
return JSON.stringify({id:n.id(),name:n.name(),folder:folder,modified:n.modificationDate().toISOString(),text:String(n.plaintext()).slice(0,a.max)});}`,
  notes_create: `function run(argv){const a=JSON.parse(argv[0]);const N=Application("Notes");
const esc=s=>String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
const body="<div><b>"+esc(a.title)+"</b></div>"+String(a.body||"").split("\\n").map(l=>"<div>"+(esc(l)||"<br>")+"</div>").join("");
const f=a.folder?N.folders.byName(a.folder):N.defaultAccount().defaultFolder();const n=N.Note({body:body});f.notes.push(n);
return JSON.stringify({id:n.id(),name:n.name(),folder:f.name()});}`,
  reminders_lists: `function run(argv){const R=Application("Reminders");
return JSON.stringify({lists:R.lists().map(l=>({name:l.name(),open:l.reminders.completed().filter(c=>!c).length}))});}`,
  reminders_list: `function run(argv){const a=JSON.parse(argv[0]);const R=Application("Reminders");const q=(a.query||"").toLowerCase();const rows=[];
R.lists().forEach(l=>{const ln=l.name();if(a.list&&ln!==a.list)return;const r=l.reminders;
const ids=r.id(),names=r.name(),done=r.completed(),due=r.dueDate(),body=r.body();
for(let i=0;i<ids.length;i++){if(done[i]&&!a.include_completed)continue;
if(q&&names[i].toLowerCase().indexOf(q)<0&&String(body[i]||"").toLowerCase().indexOf(q)<0)continue;
rows.push({id:ids[i],name:names[i],list:ln,done:!!done[i],due:due[i]?due[i].toISOString():null,notes:String(body[i]||"").slice(0,200)});}});
return JSON.stringify({total:rows.length,reminders:rows.slice(0,a.limit)});}`,
  reminders_create: `function run(argv){const a=JSON.parse(argv[0]);const R=Application("Reminders");
const l=a.list?R.lists.byName(a.list):R.defaultList();const p={name:a.title};if(a.notes)p.body=a.notes;if(a.due)p.dueDate=new Date(a.due);
const r=R.Reminder(p);l.reminders.push(r);return JSON.stringify({id:r.id(),name:r.name(),list:l.name()});}`,
  mac_calendar_events: `function run(argv){const a=JSON.parse(argv[0]);const C=Application("Calendar");const s=new Date(a.from),e=new Date(a.to);const rows=[];
C.calendars().forEach(c=>{const cn=c.name();if(a.calendar&&cn!==a.calendar)return;
const ev=c.events.whose({_and:[{startDate:{_lessThan:e}},{endDate:{_greaterThan:s}}]});
const t=ev.summary(),st=ev.startDate(),en=ev.endDate(),loc=ev.location(),ad=ev.alldayEvent();
for(let i=0;i<t.length;i++)rows.push({calendar:cn,summary:t[i],start:st[i].toISOString(),end:en[i].toISOString(),all_day:!!ad[i],location:loc[i]||""});});
rows.sort((x,y)=>x.start<y.start?-1:1);return JSON.stringify({total:rows.length,events:rows.slice(0,a.limit),
note:"повторяющиеся события — по первому событию серии (ограничение AppleScript)"});}`,
};

const LIM = { type: "integer", minimum: 1, maximum: 200, description: "сколько показать, по умолчанию 50" };
const DRAFT = { type: "string", description: "id черновика — только после «Да» человека; первый вызов — без него" };
export const APPLE_TOOLS = [
  { name: "notes_list", description: "Заметки на Маке (приложение «Заметки», в т. ч. iCloud): папки и заметки — название, папка, когда изменена; поиск query — по названию и тексту. Ничего не меняет. При первом вызове macOS спросит разрешение «Терминал → Заметки».",
    inputSchema: { type: "object", properties: { folder: { type: "string" }, query: { type: "string" }, limit: LIM } } },
  { name: "notes_get", description: "Текст одной заметки по id из notes_list (до 20000 знаков). Ничего не меняет.",
    inputSchema: { type: "object", properties: { id: { type: "string" } }, required: ["id"] } },
  { name: "notes_create", description: "Новая заметка на Маке. Только после «Да» человека: первый вызов вернёт черновик (на Маке ничего не пишется) — покажите его человеку; после его подтверждения вызовите снова с draft. Изменять и удалять заметки нельзя.",
    inputSchema: { type: "object", properties: { title: { type: "string" }, body: { type: "string" }, folder: { type: "string", description: "папка; нет — по умолчанию" }, draft: DRAFT }, required: ["title"] } },
  { name: "reminders_lists", description: "Списки «Напоминаний» на Маке и сколько в каждом невыполненных. Ничего не меняет. При первом вызове macOS спросит разрешение «Терминал → Напоминания».",
    inputSchema: { type: "object", properties: {} } },
  { name: "reminders_list", description: "Напоминания: невыполненные (include_completed — и выполненные), поиск query по названию и заметке, срок. Ничего не меняет.",
    inputSchema: { type: "object", properties: { list: { type: "string" }, query: { type: "string" }, include_completed: { type: "boolean" }, limit: LIM } } },
  { name: "reminders_create", description: "Новое напоминание на Маке (через iCloud появится и на iPhone). Только после «Да» человека: первый вызов вернёт черновик — покажите его человеку; после подтверждения вызовите снова с draft. due — ГГГГ-ММ-ДД или ГГГГ-ММ-ДДTЧЧ:ММ по часам Мака (дата без времени — 09:00).",
    inputSchema: { type: "object", properties: { title: { type: "string" }, list: { type: "string" }, due: { type: "string" }, notes: { type: "string" }, draft: DRAFT }, required: ["title"] } },
  { name: "mac_calendar_events", description: "События приложения «Календарь» на Маке (все его календари, в т. ч. iCloud) за период: from–to ГГГГ-ММ-ДД включительно, по умолчанию сегодня и 6 дней; до 62 дней. Повторяющиеся — по первому событию серии. Ничего не меняет. При первом вызове macOS спросит «Терминал → Календарь».",
    inputSchema: { type: "object", properties: { from: { type: "string" }, to: { type: "string" }, calendar: { type: "string" }, limit: LIM } } },
];
export const APPLE_WRITE = ["notes_create", "reminders_create"];
const APP_RU = (name) => (name.startsWith("notes") ? "Заметки" : name.startsWith("reminders") ? "Напоминания" : "Календарь");
export const automationHint = (app) => `macOS не дал пульту доступ к программе «${app}». На Маке: меню Apple → Системные ` +
  `настройки → Защита и безопасность → Конфиденциальность → «Автоматизация» → «Терминал» → включить «${app}». ` +
  `Окна с вопросом не было или нажали «Не разрешать» — включите там же и повторите.`;

const day = (s, what) => {
  if (!s) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s));
  if (!m) throw new Error(`${what} — дата ГГГГ-ММ-ДД`);
  return new Date(+m[1], +m[2] - 1, +m[3]);
};

// Аргументы скрипта: только известные поля, пределы — здесь (скрипт JXA им доверяет).
export function appleArgs(name, a = {}) {
  const lim = Math.min(200, Math.max(1, parseInt(a.limit, 10) || 50)), str = (v, n) => String(v ?? "").slice(0, n);
  if (name === "notes_list") return { folder: str(a.folder, 100), query: str(a.query, 200), limit: lim };
  if (name === "notes_get") { if (!a.id) throw new Error("id — из notes_list"); return { id: str(a.id, 300), max: 20000 }; }
  if (name === "notes_create") return { title: str(a.title, 200), body: str(a.body, 20000), folder: str(a.folder, 100) };
  if (name === "reminders_lists") return {};
  if (name === "reminders_list") return { list: str(a.list, 100), query: str(a.query, 200), include_completed: !!a.include_completed, limit: lim };
  if (name === "reminders_create") {
    let due = str(a.due, 16);
    if (due && !/^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$/.test(due)) throw new Error("due — ГГГГ-ММ-ДД или ГГГГ-ММ-ДДTЧЧ:ММ");
    if (/^\d{4}-\d{2}-\d{2}$/.test(due)) due += "T09:00";
    return { title: str(a.title, 200), list: str(a.list, 100), due, notes: str(a.notes, 5000) };
  }
  if (name === "mac_calendar_events") {
    const now = new Date(), from = day(a.from, "from") || new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const last = day(a.to, "to") || new Date(from.getFullYear(), from.getMonth(), from.getDate() + 6);
    const to = new Date(last.getFullYear(), last.getMonth(), last.getDate() + 1);
    if (to <= from) throw new Error("to раньше from");
    if ((to - from) / 86400000 > 62) throw new Error("период не больше 62 дней");
    return { from: from.toISOString(), to: to.toISOString(), calendar: str(a.calendar, 100), limit: lim };
  }
  throw new Error("нет такого инструмента");
}

const execLong = (cmd, args) => new Promise((ok, no) => execFile(cmd, args, { timeout: 90000, maxBuffer: 20 << 20 },
  (e, out, err) => (e ? no(Object.assign(e, { stderr: String(err || "") })) : ok(out))));

// Вызов инструмента Мака: запись — только с отметкой пульта _confirmed (сервер ставит её после «Да» человека).
export async function appleTool(name, args = {}, run = execLong) {
  if (!APPLE_JS[name]) throw new Error("нет такого инструмента");
  if (APPLE_WRITE.includes(name) && !args._confirmed) throw new Error("запись — только после «Да» человека в пульте: сначала черновик");
  const a = appleArgs(name, args);
  if (APPLE_WRITE.includes(name) && !a.title.trim()) throw new Error("укажите title");
  try {
    return String(await run("osascript", ["-l", "JavaScript", "-e", APPLE_JS[name], JSON.stringify(a)])).trim();
  } catch (e) {
    const m = `${e?.message || e}\n${e?.stderr || ""}`;
    if (e?.code === "ENOENT") throw new Error("Заметки, Напоминания и Календарь — только на Маке (нет osascript)");
    if (/-1743|not authori[sz]ed to send apple events/i.test(m)) throw new Error(automationHint(APP_RU(name)));
    if (/-1728|can.t get|не удается получить/i.test(m)) throw new Error(`${APP_RU(name)}: не найдено (проверьте id, папку или список)`);
    if (e?.killed) throw new Error(`${APP_RU(name)}: не ответили за 90 с — сузьте папку, список или период`);
    throw new Error(`${APP_RU(name)}: ${m.trim().split("\n").slice(-1)[0].slice(0, 300)}`);
  }
}

export function listDir(args, home = homedir()) {
  const want = String(args.path || "").replace(/^~\/?/, "");
  const real = realpathSync(join(home, want)), base = realpathSync(home);
  // разделитель системы: на Windows «\\» — с «/» любая вложенная папка считалась бы чужой (обзор 30.11)
  if (real !== base && !real.startsWith(base + sep)) throw new Error("только папки внутри домашней");
  const items = readdirSync(real).filter((n) => !n.startsWith(".")).slice(0, 300).map((n) => {
    let st; try { st = statSync(join(real, n)); } catch { return null; }
    return st.isDirectory() ? `${n}/` : `${n} (${st.size} байт)`;
  }).filter(Boolean);
  return `${want || "~"}:\n` + (items.join("\n") || "(пусто)");
}

export async function openApp(args, os = platform()) {
  if (os !== "darwin") throw new Error("открыть программу — пока только на macOS");
  const name = String(args.name || "").replace(/\.app$/i, "");
  if (!/^[\p{L}\p{N} ._-]{1,60}$/u.test(name)) throw new Error("имя программы — буквы, цифры, пробел, точка, дефис");
  const app = ["/Applications", "/System/Applications", "/System/Applications/Utilities", "/Applications/Utilities"]
    .map((d) => `${d}/${name}.app`).find((p) => existsSync(p));
  if (!app) throw new Error(`программы «${name}» нет в /Applications`);
  await exec("open", ["-a", app]);
  return `Открыто: ${name}`;
}

export const SCREEN_HINT = "macOS не дал снять экран: нет разрешения «Запись экрана». На Маке: меню  → Системные " +
  "настройки → Защита и безопасность → Конфиденциальность → «Запись экрана» → замок → включить «Терминал»; затем " +
  "закрыть Терминал (Cmd+Q), открыть снова и запустить мост.";

export async function screenshot(os = platform(), run = exec, display = 1) {
  if (os !== "darwin") throw new Error("снимок экрана — пока только на macOS");
  const f = join(tmpdir(), `gp-shot-${Date.now()}.jpg`);
  try {
    const d = Math.min(9, Math.max(1, parseInt(display, 10) || 1));      // screencapture -D: номер дисплея, 1 — основной
    // основной — как раньше (проверено на Big Sur 17.11); -D — только для 2, 3… (расширенный рабочий стол)
    try { await run("screencapture", ["-x", ...(d > 1 ? ["-D", String(d)] : []), "-t", "jpg", f]); }
    catch (e) {
      const m = String(e?.message || e);
      if (/could not create image/i.test(m)) throw new Error(SCREEN_HINT);
      if (/display|invalid/i.test(m)) throw new Error(`дисплея ${d} нет — у этого Мака меньше мониторов (1 — основной)`);
      throw e;
    }
    await run("sips", ["-Z", "1600", f]);
    return readFileSync(f).toString("base64");
  } finally { try { rmSync(f); } catch {} }
}

const load = () => { try { return JSON.parse(readFileSync(CONF, "utf8")); } catch { return {}; } };
const save = (c) => { writeFileSync(CONF, JSON.stringify(c, null, 1)); try { chmodSync(CONF, 0o600); } catch {} };
const log = (...a) => console.error(new Date().toISOString().slice(11, 19), ...a);

// ---------- Самообновление (GAS-70, владелец 30.11: «да») ----------
// Без него уже подключённый человек не получает новых функций: файл моста скачивается только при установке. Мост
// сверяет себя с панелью (/api/bridge/bridge.mjs: SHA256 и версия в заголовках), скачивает новый файл в папку моста,
// проверяет сумму и пробный запуск (selftest), сохраняет прежний (.prev), заменяется и перезапускается. Не подключился
// за UPDATE_CONFIRM — откат на прежний, плохая сумма запоминается и больше не ставится. Выключатель — autoupdate off.
// Всё — в папке пользователя, без прав администратора.
export const UPDATE_EVERY = 3600e3;                 // мс между проверками, пока мост на связи
export const UPDATE_CONFIRM = 120e3;                // мс: новая версия должна подключиться к пульту, иначе откат
const sha256 = (b) => createHash("sha256").update(b).digest("hex");
export function newer(a, b) {                       // «2026.11.30.2» > «2026.11.30.1»
  const x = String(a || "").split(".").map(Number), y = String(b || "").split(".").map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0);
  return false;
}
const verOf = (text) => (/export const BRIDGE_VERSION = "([\d.]+)"/.exec(text) || [])[1] || "";
const selfTest = (file) => {                        // загрузка модуля целиком и версия — до замены рабочего файла
  const r = spawnSync(process.execPath, [file, "selftest"], { encoding: "utf8", timeout: 30000 });
  return r.status === 0 ? String(r.stdout || "").trim() : "";
};
export const marker = (file) => file + ".update.json";

// Один шаг проверки. {action: none|off|older|bad|updated, why}. Ошибки сети и суммы — action "error", файл не тронут.
export async function checkUpdate({ url, file, conf = {}, fetchFn = fetch, test = selfTest } = {}) {
  if (conf.auto_update === false) return { action: "off" };
  let buf, hdr;
  try {
    const r = await fetchFn(url.replace(/\/$/, "") + "/api/bridge/bridge.mjs", { headers: { "Cache-Control": "no-store" } });
    if (!r.ok) return { action: "error", why: "панель ответила " + r.status };
    buf = Buffer.from(await r.arrayBuffer());
    hdr = { sha: r.headers.get("x-bridge-sha256") || "", ver: r.headers.get("x-bridge-version") || "" };
  } catch (e) { return { action: "error", why: "не скачал: " + (e.cause?.code || e.message) }; }
  const sum = sha256(buf), text = buf.toString("utf8"), ver = hdr.ver || verOf(text);
  if (!hdr.sha || sum !== hdr.sha) return { action: "error", why: "сумма не совпала — файл не взят" };
  if (sum === sha256(readFileSync(file))) return { action: "none" };
  if (conf.bad_sha === sum) return { action: "bad", why: "эта версия уже откатывалась" };
  if (!ver || newer(BRIDGE_VERSION, ver)) return { action: "older", why: `на панели ${ver || "?"}, у меня ${BRIDGE_VERSION}` };
  const nf = file.replace(/\.mjs$/, "") + ".new.mjs";        // расширение .mjs: иначе node читает файл как CommonJS
  writeFileSync(nf, buf);
  const got = test(nf);
  if (got !== ver) { rmSync(nf, { force: true }); return { action: "error", why: "пробный запуск не прошёл" }; }
  writeFileSync(file + ".prev", readFileSync(file));
  writeFileSync(file, buf);
  rmSync(nf, { force: true });
  writeFileSync(marker(file), JSON.stringify({ from: BRIDGE_VERSION, to: ver, sha: sum, at: Date.now() }));
  return { action: "updated", why: `${BRIDGE_VERSION} → ${ver}` };
}

// Новая версия не подключилась — вернуть прежнюю и запомнить плохую сумму.
export function rollback(file, conf = {}) {
  let m = {};
  try { m = JSON.parse(readFileSync(marker(file), "utf8")); } catch { return null; }
  if (!existsSync(file + ".prev")) { rmSync(marker(file), { force: true }); return null; }
  writeFileSync(file, readFileSync(file + ".prev"));
  rmSync(marker(file), { force: true });
  return { ...conf, bad_sha: m.sha };
}

// Перезапуск: под LaunchAgent (XPC_SERVICE_NAME) и systemd (INVOCATION_ID) — выход, поднимет система; иначе
// (Windows — ярлык «Автозагрузки», ручной запуск) — мост запускает сам себя отдельным процессом и выходит.
export function supervised(env = process.env) {
  return env.XPC_SERVICE_NAME === "com.gas-pult.bridge" || !!env.INVOCATION_ID;
}
function restart(file) {
  if (!supervised()) spawn(process.execPath, [file], { detached: true, stdio: "ignore", windowsHide: true, cwd: homedir() }).unref();
  process.exit(supervised() ? 75 : 0);
}

export function blockedHost(url, allowed = []) {
  const m = /^[a-z][a-z0-9+.-]*:\/\/([^/:?#]+)/.exec(String(url || "").trim().toLowerCase());
  const host = m ? m[1] : "";
  return BLOCKED.find((d) => (host === d || host.endsWith("." + d)) && !allowed.includes(d)) || "";
}

// Границы путей на машине пользователя, в момент доступа (T072 п.2, 04.12): сервер проверяет только вид строки
// (bridge.py `_home_path`), а симлинки видны лишь здесь. Берём ближайший существующий родитель пути, раскрываем его
// realpath и требуем, чтобы он лежал внутри realpath(дома); несуществующий хвост (новая подпапка, новый файл) добавляется
// как есть — «..» в нём отброшены раньше. Запись (`write`) в любую папку `.git` — отказ.
export function resolveUnderHome(p, home = homedir(), { write = false } = {}) {
  const s = String(p ?? "");
  if (!s || s.includes("\0") || s.split(/[\\/]/).includes("..")) throw new Error("только путь внутри домашней папки");
  const base = realpathSync(home);
  const abs = isAbsolute(s) ? s : join(home, s.replace(/^~[\\/]?/, ""));
  let probe = abs, tail = [];
  while (!existsSync(probe)) {                                // existsSync идёт по ссылке: висячая — «нет»; её ловит lstat
    let dangling = false; try { lstatSync(probe); dangling = true; } catch { /* нет совсем */ }
    if (dangling) throw new Error("путь — висячая символическая ссылка: не пишу");
    const up = dirname(probe); if (up === probe) throw new Error("путь не найден");
    tail.unshift(basename(probe)); probe = up;
  }
  const real = join(realpathSync(probe), ...tail);
  if (real !== base && !real.startsWith(base + sep)) throw new Error("только путь внутри домашней папки");
  if (write && real.split(sep).includes(".git")) throw new Error("запись в .git не разрешена");
  return real;
}

export function saveToComputer(args, root = join(homedir(), "Downloads"), home = homedir()) {
  const sub = String(args.folder || "").replace(/[\\/]+/g, "_").replace(/^\.+/, "");
  const dir = resolveUnderHome(sub ? join(root, sub) : root, home, { write: true });   // корень и подпапка — не наружу
  mkdirSync(dir, { recursive: true });
  const name0 = basename(String(args.name || "файл")).replace(/^\.+/, "_") || "файл";
  const [stem, ext] = /^(.*?)(\.[^.]*)?$/.exec(name0).slice(1);
  const data = args.content_base64 ? Buffer.from(args.content_base64, "base64") : Buffer.from(String(args.content ?? ""), "utf8");
  for (let k = 1; k < 1000; k++) {                           // «wx»: не перезаписывать и не идти по ссылке (в т. ч. висячей)
    const name = k === 1 ? name0 : `${stem}-${k}${ext || ""}`;
    try { writeFileSync(join(dir, name), data, { flag: "wx" }); return join(dir, name); }
    catch (e) { if (e.code !== "EEXIST") throw e; }
  }
  throw new Error("слишком много файлов с таким именем");
}

// Коды выхода «pair» — установщик различает причины (30.11: на Windows падение запуска выдавалось за «код устарел»):
// 4 — панель не приняла код (устарел, использован), 5 — нет связи с панелью, 1 — другая ошибка (текст — в выводе).
export const PAIR_CODE = 4, PAIR_NET = 5;
async function pair(url, code) {
  let r;
  try {
    r = await fetch(url.replace(/\/$/, "") + "/api/bridge/claim", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, name: hostname(), os: platform(), old: load().token || "" }) });   // повторная установка — та же запись
  } catch (e) {
    throw Object.assign(new Error(`нет связи с панелью ${url}: ${e.cause?.code || e.cause?.message || e.message}`), { exit: PAIR_NET });
  }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || "ошибка " + r.status), { exit: r.status < 500 ? PAIR_CODE : 1 });
  save({ ...load(), url: url.replace(/\/$/, ""), token: d.token, id: d.id });
  console.log(`Готово: компьютер «${hostname()}» привязан к пульту. Запустите: node ${basename(process.argv[1])}`);
}

// ---------- Профиль компьютера на Windows и совместимость с Windows 11 (GAS-70, владелец 30.11: «крайне важно») ----------
// Пожилого человека не просим искать и читать сведения о компьютере: мост сам узнаёт, что за компьютер и почему Центр
// обновления пишет «не соответствует требованиям Windows 11». Только чтение, без прав администратора, без аргументов от
// агента (решение 17.11 — без свободной командной строки): сценарий PowerShell зашит здесь. Имени пользователя, имени
// компьютера, серийных номеров и ключей в профиле нет — только поля для вердикта.
export const PROFILE_TOOL = { name: "system_profile",
  description: "Профиль компьютера на Windows и проверка, подходит ли он для Windows 11: версия Windows, процессор, память, " +
    "диск и свободное место, UEFI или BIOS, безопасная загрузка, TPM, видеокарта, BitLocker, ждёт ли перезагрузки, " +
    "активация, браузеры и причина отказа от самой Microsoft (Центр обновления). Без аргументов, только чтение; " +
    "человеку ничего делать не нужно. Ответ — вердикт по пунктам «есть → нужно → можно ли исправить» и профиль.",
  inputSchema: { type: "object", properties: {} } };

export const PROFILE_PS = String.raw`$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$r = [ordered]@{}
$cv = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
$os = Get-CimInstance Win32_OperatingSystem
$r.os = [ordered]@{ caption = $os.Caption; display = $cv.DisplayVersion; build = $cv.CurrentBuild; ubr = $cv.UBR;
  edition = $cv.EditionID; arch = $os.OSArchitecture }
$r.ram_gb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
$c = Get-CimInstance Win32_Processor | Select-Object -First 1
$r.cpu = [ordered]@{ name = ([string]$c.Name).Trim(); maker = $c.Manufacturer; cores = $c.NumberOfCores;
  threads = $c.NumberOfLogicalProcessors; mhz = $c.MaxClockSpeed; width = $c.AddressWidth }
$d = Get-CimInstance Win32_LogicalDisk -Filter ("DeviceID='" + $env:SystemDrive + "'")
$r.disk = [ordered]@{ size_gb = [math]::Round($d.Size / 1GB); free_gb = [math]::Round($d.FreeSpace / 1GB, 1) }
$r.disks = @(Get-PhysicalDisk | ForEach-Object { [ordered]@{ type = [string]$_.MediaType; bus = [string]$_.BusType;
  size_gb = [math]::Round($_.Size / 1GB) } })
$fw = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control').PEFirmwareType
$r.firmware = $(if ($fw -eq 2) { 'UEFI' } elseif ($fw -eq 1) { 'BIOS' } else { $null })
$sb = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\SecureBoot\State').UEFISecureBootEnabled
$r.secure_boot = $(if ($null -eq $sb) { $null } else { [bool]$sb })
$t = $null; $terr = ''
try { $t = Get-CimInstance -Namespace 'root\cimv2\security\microsofttpm' -ClassName Win32_Tpm -ErrorAction Stop } catch { $terr = $_.Exception.Message }
if ($t) { $r.tpm = [ordered]@{ present = $true; version = (([string]$t.SpecVersion) -split ',')[0].Trim();
  enabled = $t.IsEnabled_InitialValue; source = 'Win32_Tpm' } }
else {
  $pnp = Get-CimInstance Win32_PnPEntity -Filter "PNPClass='SecurityDevices'" | Where-Object { $_.Name -match 'Trusted Platform Module' } | Select-Object -First 1
  if ($pnp) { $v = $(if ($pnp.Name -match '(\d\.\d)') { $Matches[1] } else { $null })
    $r.tpm = [ordered]@{ present = $true; version = $v; enabled = $null; source = 'PnP' } }
  elseif ($terr -match 'ccess|оступ') { $r.tpm = [ordered]@{ present = $null; version = $null; enabled = $null; source = 'нет прав' } }
  else { $r.tpm = [ordered]@{ present = $false; version = $null; enabled = $null; source = 'PnP' } }
}
$r.gpu = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{ name = $_.Name; driver = $_.DriverVersion } })
$bl = $null
try { $bl = (New-Object -ComObject Shell.Application).NameSpace($env:SystemDrive + '\').Self.ExtendedProperty('System.Volume.BitLockerProtection') } catch { }
$r.bitlocker = $(switch ($bl) { 1 { 'on' } 2 { 'off' } 3 { 'encrypting' } 4 { 'decrypting' } 5 { 'suspended' } 6 { 'on-locked' } default { $null } })
$r.reboot_pending = (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') -or
  (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired')
$lic = Get-CimInstance SoftwareLicensingProduct -Filter "ApplicationID='55c92734-d682-4d71-983e-d6ec3f16059f' AND LicenseStatus=1" | Select-Object -First 1
$r.activated = [bool]$lic
$pf = @($env:ProgramFiles, [Environment]::GetEnvironmentVariable('ProgramFiles(x86)'), $env:LOCALAPPDATA)
$br = [ordered]@{ edge = 'Microsoft\Edge\Application\msedge.exe'; chrome = 'Google\Chrome\Application\chrome.exe';
  firefox = 'Mozilla Firefox\firefox.exe'; yandex = 'Yandex\YandexBrowser\Application\browser.exe' }
$r.browsers = @($br.Keys | Where-Object { $k = $_; @($pf | Where-Object { $_ -and (Test-Path (Join-Path $_ $br[$k])) }).Count -gt 0 })
$ind = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\TargetVersionUpgradeExperienceIndicators'
$r.ms = @(Get-ChildItem $ind | ForEach-Object { $p = Get-ItemProperty $_.PSPath
  [ordered]@{ target = $_.PSChildName; red = $p.RedReason; upgex = $p.UpgEx; upgexu = $p.UpgExU; dest = $p.DestBuildNum;
    prereqs = $p.FailedPrereqs; drive_full = $p.SystemDriveTooFull } })
$r | ConvertTo-Json -Depth 5 -Compress`;

const encPS = (s) => Buffer.from(s, "utf16le").toString("base64");
export async function systemProfile(os = platform(), run = execLong) {
  if (os !== "win32") throw new Error("профиль компьютера — пока только на Windows");
  const out = await run("powershell.exe", ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encPS(PROFILE_PS)]);
  const p = JSON.parse(String(out).replace(/^﻿/, "").trim());
  return win11Text(p);
}

// Причины Microsoft (RedReason, через пробел или запятую) — словами. Неизвестный код показываем как есть.
const MS_REASON = { cpufms: "процессор не из списка поддерживаемых", cpumodel: "процессор не из списка поддерживаемых",
  cpucores: "мало ядер процессора", cpuspeed: "низкая частота процессора", cpu: "процессор",
  tpm: "нет TPM 2.0", tpmversion: "TPM старой версии (нужна 2.0)", uefisecureboot: "нет UEFI с безопасной загрузкой",
  secureboot: "безопасная загрузка не поддерживается или выключена", memory: "мало памяти (нужно 4 ГБ)",
  systemdrivesize: "мало места на системном диске (нужно 64 ГБ)", storage: "мало места на диске", directx: "видеокарта без DirectX 12",
  wddm: "драйвер видеокарты старой модели", none: "" };
export const msReasons = (red) => String(red || "").split(/[\s,;|]+/).filter(Boolean)
  .map((x) => (x.toLowerCase() in MS_REASON ? MS_REASON[x.toLowerCase()] : x)).filter(Boolean);

// Поколение процессора: Intel Core iN-XXXX(X) — 8-е и новее поддерживаются, 7-е — частично; Core Ultra — да;
// AMD Ryzen серии 3000 и новее — да, 2000 — частично (настольные Zen+ да, мобильные 2xxxU/H — нет), 1000 — нет.
// Остальное (Pentium, Celeron, Atom, старые Athlon) — сверить со списком Microsoft (не проверено).
export function cpuGen(name) {
  const n = String(name || "");
  if (/Core\(TM\)\s*Ultra|Core Ultra/i.test(n)) return { ok: true, gen: "Core Ultra" };
  let m = /\bi[3579]-(\d{4,5})/i.exec(n);
  if (m) { const g = +(m[1].length === 5 ? m[1].slice(0, 2) : m[1][0]); return { ok: g >= 8 ? true : g === 7 ? null : false, gen: `Intel Core ${g}-го поколения` }; }
  m = /Ryzen\s+(?:Threadripper\s+)?\d\s+(?:PRO\s+)?(\d)\d{3}/i.exec(n);
  if (m) { const s = +m[1]; return { ok: s >= 3 ? true : s === 2 ? null : false, gen: `AMD Ryzen ${s}000` }; }
  return { ok: null, gen: "" };
}

export function win11Verdict(p = {}) {
  const items = [], add = (what, have, need, ok, fix) => items.push({ what, have, need, ok, fix });
  const cpu = p.cpu || {}, g = cpuGen(cpu.name);
  add("Разрядность", p.os?.arch || "неизвестно", "64-бит", /64/.test(p.os?.arch || "") ? true : p.os?.arch ? false : null,
    "нельзя без переустановки на 64-битную систему (если процессор 64-битный)");
  add("Процессор", [cpu.name, g.gen].filter(Boolean).join(" — ") || "неизвестно", "Intel 8-го поколения и новее, AMD Ryzen 3000 и новее (список Microsoft)",
    g.ok, "нельзя: замена процессора или компьютера");
  add("Ядра и частота", cpu.cores ? `${cpu.cores} ядер, ${cpu.mhz} МГц` : "неизвестно", "2 ядра, 1 ГГц",
    cpu.cores ? cpu.cores >= 2 && (cpu.mhz || 0) >= 1000 : null, "нельзя");
  add("Память", p.ram_gb != null ? `${p.ram_gb} ГБ` : "неизвестно", "4 ГБ", p.ram_gb != null ? p.ram_gb >= 3.8 : null, "можно: добавить модуль памяти");
  add("Системный диск", p.disk?.size_gb != null ? `${p.disk.size_gb} ГБ` : "неизвестно", "64 ГБ", p.disk?.size_gb != null ? p.disk.size_gb >= 64 : null,
    "можно: диск побольше");
  add("Загрузка", p.firmware || "неизвестно", "UEFI", p.firmware ? p.firmware === "UEFI" : null,
    "можно: включить UEFI в настройках компьютера и перевести диск в GPT (mbr2gpt) — делает специалист");
  add("Безопасная загрузка", p.secure_boot == null ? (p.firmware === "BIOS" ? "нет (BIOS)" : "неизвестно") : p.secure_boot ? "включена" : "выключена",
    "поддерживается", p.firmware === "UEFI" ? true : p.firmware === "BIOS" ? false : null,
    "можно: включить в настройках UEFI (для проверки достаточно, чтобы поддерживалась)");
  const t = p.tpm || {};
  add("TPM", t.present === true ? `есть${t.version ? ", версия " + t.version : ""}` : t.present === false ? "не найден" : "неизвестно (нет прав)",
    "TPM 2.0", t.present === true ? (t.version ? /^2/.test(t.version) : null) : t.present === false ? false : null,
    "часто можно: включить fTPM (AMD) или PTT (Intel) в настройках UEFI");
  const free = p.disk?.free_gb;
  add("Свободное место", free != null ? `${free} ГБ` : "неизвестно", "около 25 ГБ для обновления", free != null ? free >= 25 : null,
    "можно: освободить место");
  const ms = (p.ms || []).filter((x) => x && (x.red || x.upgex));
  const red = [...new Set(ms.flatMap((x) => msReasons(x.red)))];
  const no = items.filter((x) => x.ok === false), unk = items.filter((x) => x.ok === null);
  const fits = red.length ? false : no.length ? false : unk.length ? null : true;
  return { fits, ms: red, ms_raw: ms, items, notes: [
    p.reboot_pending && "Система ждёт перезагрузки — перезагрузить перед обновлением.",
    p.bitlocker && /on|encrypt|suspend/.test(p.bitlocker) && "Диск зашифрован BitLocker — перед переустановкой нужен ключ восстановления.",
    p.activated === false && "Windows не активирована.",
  ].filter(Boolean) };
}

const mark = (ok) => (ok === true ? "да" : ok === false ? "НЕТ" : "?");
export function win11Text(p) {
  const v = win11Verdict(p), o = p.os || {};
  const head = v.fits === true ? "Подходит для Windows 11." : v.fits === false ? "Не подходит для Windows 11." :
    "Подходит ли для Windows 11 — не ясно: часть сведений не прочитана.";
  return [
    `${o.caption || "Windows"} ${o.display || ""} (сборка ${o.build || "?"}${o.ubr ? "." + o.ubr : ""}), ${o.edition || ""}`.replace(/\s+/g, " ").trim(),
    head,
    v.ms.length ? "Причина от Microsoft (Центр обновления): " + v.ms.join("; ") + "." : "",
    "По пунктам (есть → нужно → подходит; если нет — можно ли исправить):",
    ...v.items.map((x) => `- ${x.what}: ${x.have} → ${x.need} → ${mark(x.ok)}${x.ok === false ? " (" + x.fix + ")" : ""}`),
    ...v.notes.map((x) => "! " + x),
    "Профиль: " + JSON.stringify({ ...p, verdict: { fits: v.fits, ms: v.ms } }),
  ].filter(Boolean).join("\n");
}

// Браузер для Playwright Extension (владелец 24.11: работает в Яндекс Браузере, Chrome не основной). @playwright/mcp
// 0.0.85 ищет расширение только в профиле Chrome; если задан PLAYWRIGHT_MCP_EXECUTABLE_PATH, профиль не проверяется,
// а указанный браузер открывает страницу подключения расширения в своём окне (playwright-core: createExtensionBrowser,
// CDPRelayServer). Настройка ``browser`` в ~/.gas-pult-bridge.json: chrome | edge | yandex | auto (по умолчанию):
// auto — Chrome, если в нём стоит расширение, иначе первый браузер, где оно есть.
export const PW_EXT_ID = "mmlmfjhmonkocbjadbfplnigmagldckm";
const LA = process.env.LOCALAPPDATA || join(homedir(), "AppData", "Local");
export const BROWSERS = {
  darwin: {
    chrome: ["", join(homedir(), "Library/Application Support/Google/Chrome")],
    yandex: ["/Applications/Yandex.app/Contents/MacOS/Yandex", join(homedir(), "Library/Application Support/Yandex/YandexBrowser")],
    edge: ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", join(homedir(), "Library/Application Support/Microsoft Edge")],
  },
  win32: {
    chrome: ["", join(LA, "Google", "Chrome", "User Data")],
    yandex: [join(LA, "Yandex", "YandexBrowser", "Application", "browser.exe"), join(LA, "Yandex", "YandexBrowser", "User Data")],
    edge: ["", join(LA, "Microsoft", "Edge", "User Data")],
  },
  linux: {
    chrome: ["", join(homedir(), ".config/google-chrome")],
    yandex: ["/usr/bin/yandex-browser", join(homedir(), ".config/yandex-browser")],
    edge: ["", join(homedir(), ".config/microsoft-edge")],
  },
};

// Расширение стоит в одном из профилей (Default, Profile N) папки браузера — как проверяет сам Playwright MCP.
export function hasExtension(userDataDir) {
  let names = [];
  try { names = readdirSync(userDataDir).filter((n) => n === "Default" || /^Profile \d+$/.test(n)); } catch { return false; }
  return names.some((n) => existsSync(join(userDataDir, n, "Extensions", PW_EXT_ID)) ||
    ["Preferences", "Secure Preferences"].some((f) => { try { return readFileSync(join(userDataDir, n, f), "utf8").includes(PW_EXT_ID); } catch { return false; } }));
}

// Какой браузер дать Playwright MCP: {name, exe} — exe пустой, если Playwright найдёт сам (Chrome, Edge через канал).
export function pickBrowser(conf = {}, os = platform(), env = process.env, has = hasExtension) {
  if (env.PLAYWRIGHT_MCP_EXECUTABLE_PATH) return { name: "свой путь", exe: env.PLAYWRIGHT_MCP_EXECUTABLE_PATH };
  const list = BROWSERS[os] || BROWSERS.linux, want = String(conf.browser || "auto").toLowerCase();
  if (want !== "auto" && list[want]) return { name: want, exe: list[want][0] };
  if (has(list.chrome[1])) return { name: "chrome", exe: "" };
  for (const name of ["yandex", "edge"]) {
    const [exe, dir] = list[name];
    if ((!exe || existsSync(exe)) && has(dir)) return { name, exe };
  }
  return { name: "chrome", exe: "" };
}

// Ответ Playwright MCP «расширения нет в этом браузере» (30.11: у клиента Edge, расширение поставили уже после старта
// моста, а MCP искал его в Chrome). Тогда мост заново выбирает браузер и, если выбор изменился, перезапускает MCP.
export const extMissing = (m) => /Playwright Extension not found/i.test(JSON.stringify(m?.error || m?.result || ""));
export const sameBrowser = (a, b) => !!a && !!b && a.name === b.name && a.exe === b.exe;

function run() {
  const conf = load();
  if (!conf.token) { console.error("Сначала привяжите компьютер: node gas-pult-bridge.mjs pair <адрес панели> <КОД>"); process.exit(2); }
  const allowed = conf.allowed || [];
  const me = realpathSync(process.argv[1]);
  let upAt = 0, confirm = null;
  if (existsSync(marker(me))) {                         // только что обновились — ждём подключения, иначе откат
    confirm = setTimeout(() => {
      const c = rollback(me, load());
      if (c) { save(c); log("новая версия не подключилась — вернул прежнюю"); restart(me); }
    }, UPDATE_CONFIRM);
  }
  const update = async () => {
    if (Date.now() - upAt < UPDATE_EVERY) return;
    upAt = Date.now();
    const r = await checkUpdate({ url: conf.url, file: me, conf: load() });
    if (r.action === "updated") { log("обновление моста:", r.why, "— перезапуск"); restart(me); }
    else if (r.action !== "none" && r.action !== "off") log("обновление моста:", r.action, r.why || "");
  };
  let mcp = null, ws = null, pause = 1000, br = null, init = null, inited = null;
  const sent = new Map();                               // id → запрос: повторить после смены браузера (один раз)
  const startMcp = (pick = pickBrowser(conf)) => {      // Playwright MCP — дочерний процесс, stdio JSON-RPC построчно
    br = pick;
    const cmd = process.env.GAS_PULT_BRIDGE_MCP || `npx -y ${PW_MCP} --extension` + (br.name === "edge" && !br.exe ? " --browser msedge" : "");
    log(`браузер: ${br.name}${br.exe ? " (" + br.exe + ")" : ""}`);
    const env = childEnv({ GAS_PULT_BRIDGE_BROWSER: br.name, ...(br.exe ? { PLAYWRIGHT_MCP_EXECUTABLE_PATH: br.exe } : {}) });
    const proc = mcp = spawn(cmd, { shell: true, stdio: ["pipe", "pipe", "inherit"], env });
    let replay = !!init;                                 // новый MCP — то же рукопожатие, что у прежнего
    if (init) proc.stdin.write(JSON.stringify(init) + "\n" + (inited ? JSON.stringify(inited) + "\n" : ""));
    createInterface({ input: proc.stdout }).on("line", (line) => {
      let m; try { m = JSON.parse(line); } catch { return; }
      if (m?.result?.tools && Array.isArray(m.result.tools)) m.result.tools.push(SAVE_TOOL, ...MAC_TOOLS, ...APPLE_TOOLS, RUN_TOOL, PROFILE_TOOL);   // ответ на tools/list
      if (replay && m && m.id === init.id) { replay = false; return; }   // ответ на повторное рукопожатие — не агенту
      const req = m && m.id !== undefined ? sent.get(m.id) : null;
      if (req && extMissing(m) && !req.retried) {           // расширения нет в выбранном браузере — выбрать заново
        const next = pickBrowser(conf);
        if (!sameBrowser(next, br)) {
          log(`расширение не найдено в ${br.name} — переключаюсь на ${next.name}`);
          req.retried = true;
          proc.kill();
          startMcp(next);
          return mcp.stdin.write(JSON.stringify(req.msg) + "\n");
        }
      }
      if (m && m.id !== undefined) sent.delete(m.id);
      if (ws?.readyState === 1) ws.send(JSON.stringify(m));
    });
    proc.on("exit", (c) => { log("Playwright MCP завершился:", c); if (mcp === proc) mcp = null; });
  };
  const reply = (id, result, error) => ws?.readyState === 1 && ws.send(JSON.stringify({ jsonrpc: "2.0", id, ...(error ? { error } : { result }) }));
  const connect = () => {
    const url = conf.url.replace(/^http/, "ws") + "/api/bridge/ws";
    ws = new WebSocket(url, ["gpb-" + conf.token]);
    ws.onopen = () => {
      pause = 1000; log("связь с пультом есть");
      if (confirm) { clearTimeout(confirm); confirm = null; rmSync(marker(me), { force: true }); log("версия моста", BRIDGE_VERSION, "работает"); }
      ws.send(JSON.stringify({ bridge: { allowed, os: platform() } }));
      update().catch((e) => log("обновление моста:", e.message));
    };
    ws.onmessage = (e) => {
      let m; try { m = JSON.parse(String(e.data)); } catch { return; }
      const p = m.params || {};
      if (m.method === "tools/call" && p.name === "save_to_computer") {
        try { return reply(m.id, { content: [{ type: "text", text: "Сохранено: " + saveToComputer(p.arguments || {}) }] }); }
        catch (err) { return reply(m.id, null, { code: -32010, message: "не сохранил: " + err.message }); }
      }
      if (m.method === "tools/call" && MAC_TOOLS.some((t) => t.name === p.name)) {
        const a = p.arguments || {}, fail = (err) => reply(m.id, null, { code: -32011, message: err.message });
        if (p.name === "list_dir") { try { return reply(m.id, { content: [{ type: "text", text: listDir(a) }] }); } catch (err) { return fail(err); } }
        if (p.name === "open_app") return openApp(a).then((t) => reply(m.id, { content: [{ type: "text", text: t }] }), fail);
        return screenshot(platform(), exec, a.display).then((b64) => reply(m.id, { content: [{ type: "image", data: b64, mimeType: "image/jpeg" }] }), fail);
      }
      if (m.method === "tools/call" && APPLE_TOOLS.some((t) => t.name === p.name)) {
        return appleTool(p.name, p.arguments || {}).then((t) => reply(m.id, { content: [{ type: "text", text: t }] }),
          (err) => reply(m.id, null, { code: -32013, message: err.message }));
      }
      if (m.method === "tools/call" && p.name === PROFILE_TOOL.name) {   // GAS-70: профиль и Windows 11 — без аргументов
        return systemProfile().then((t) => reply(m.id, { content: [{ type: "text", text: t }] }),
          (err) => reply(m.id, null, { code: -32016, message: "профиль не прочитан: " + err.message }));
      }
      if (m.method === "tools/call" && p.name === RUN_TOOL.name) {
        return runAllowed(p.arguments || {}).then((t) => reply(m.id, { content: [{ type: "text", text: t }] }),
          (err) => reply(m.id, null, { code: -32014, message: err.message }));
      }
      if (m.method === "tools/call" && String(p.name || "").endsWith("navigate")) {
        const d = blockedHost((p.arguments || {}).url, allowed);
        if (d) return reply(m.id, null, { code: -32001, message: `сайт ${d} выключен на этом компьютере (банк или госуслуги)` });
      }
      if (!mcp) startMcp();
      if (m.method === "initialize") init = m;
      if (m.method === "notifications/initialized") inited = m;
      if (m.id !== undefined && m.method !== "initialize") sent.set(m.id, { msg: m, retried: false });
      mcp.stdin.write(JSON.stringify(m) + "\n");
    };
    ws.onclose = (e) => {
      if (e.code === 1008 || e.code === 4001) { log("пульт отклонил устройство — привяжите заново"); process.exit(3); }
      log(`нет связи (${e.code}) — повтор через ${pause / 1000} с`);
      setTimeout(connect, pause); pause = Math.min(60000, pause * 2);
    };
    ws.onerror = () => {};
  };
  startMcp();
  connect();
  setInterval(() => ws?.readyState === 1 && update().catch((e) => log("обновление моста:", e.message)), UPDATE_EVERY).unref();
}

const [cmd, a1, a2] = process.argv.slice(2);
// Путь файла из адреса модуля: на Windows «file:///C:/Users/…» → «C:\\Users\\…». Раньше брали URL.pathname
// («/C:/Users/…») — realpathSync превращал его в «C:\\C:\\…» и мост падал на запуске (ENOENT, живой тест 30.11).
export const modulePath = (url, os = platform()) => fileURLToPath(url, { windows: os === "win32" });
export function isMain(argv1, url, os = platform()) {
  if (!argv1) return false;
  const me = modulePath(url, os);
  try { return realpathSync(argv1) === realpathSync(me); } catch { return argv1 === me; }
}
const MAIN = isMain(process.argv[1], import.meta.url);   // импорт в тестах — без запуска
if (!MAIN) { /* модуль импортирован — команды не выполняем */ }
else if (cmd === "pair") pair(a1, a2).catch((e) => {   // причина — и в обычный вывод: установщик показывает её человеку
  console.log("Не привязал: " + e.message); console.error("Не привязал:", e.message); process.exit(e.exit || 1);
});
else if (cmd === "allow") {
  const c = load(), d = String(a1 || "").toLowerCase();
  if (!BLOCKED.includes(d)) { console.error("Этого сайта нет в запретном списке — разрешать не нужно."); process.exit(0); }
  console.log(`Внимание: правила ${d} могут запрещать автоматизацию. Прочитайте условия сервиса. Разрешаю ${d}.`);
  save({ ...c, allowed: [...new Set([...(c.allowed || []), d])] });
} else if (cmd === "browser") {
  const c = load(), b = String(a1 || "").toLowerCase();
  if (!["chrome", "edge", "yandex", "auto"].includes(b)) { console.error("browser chrome | edge | yandex | auto"); process.exit(2); }
  save({ ...c, browser: b });
  const p = pickBrowser({ ...c, browser: b });
  console.log(`Браузер моста: ${p.name}${p.exe ? " (" + p.exe + ")" : ""}. Перезапустите мост, чтобы применить.`);
} else if (cmd === "status") {
  // Как запущен мост (штаб 24.11: у владельца мост шёл из Терминала, а не из автозапуска — команда для LaunchAgent
  // создала пустой plist): файл моста, node, автозапуск и работающие процессы моста.
  const c = load(), p = pickBrowser(c), os = platform();
  const auto = os === "darwin" ? join(homedir(), "Library/LaunchAgents/com.gas-pult.bridge.plist")
    : os === "win32" ? "" : join(homedir(), ".config/systemd/user/gas-pult-bridge.service");
  execFile("pgrep", [os === "darwin" ? "-lf" : "-af", "gas-pult-bridge.mjs"], (err, out) => {   // pid и вся строка запуска
    const procs = String(out || "").split("\n").filter((l) => /gas-pult-bridge\.mjs/.test(l) && !/ (status|browser|pair|allow|selftest|autoupdate)\b/.test(l)
      && !/^\d+ (bash|zsh|sh) /.test(l) && !l.startsWith(String(process.pid) + " "));
    console.log({ url: c.url, id: c.id, token: c.token ? "есть" : "нет", allowed: c.allowed || [],
      browser: c.browser || "auto", using: p.name + (p.exe ? " (" + p.exe + ")" : ""),
      script: realpathSync(process.argv[1]), node: process.execPath,
      autostart: auto && existsSync(auto) ? auto : "нет (мост запущен вручную или не запущен)",
      running: procs.length ? procs : "процесс моста не найден" });
  });
} else if (cmd === "selftest") {                        // самообновление: модуль загрузился — версия
  console.log(BRIDGE_VERSION);
} else if (cmd === "autoupdate") {
  const c = load(), on = String(a1 || "").toLowerCase();
  if (!["on", "off"].includes(on)) { console.error("autoupdate on | off"); process.exit(2); }
  save({ ...c, auto_update: on === "on" });
  console.log(`Самообновление моста ${on === "on" ? "включено" : "выключено"}. Перезапустите мост, чтобы применить.`);
} else if (!cmd) run();
else { console.error("Команды: pair <адрес> <КОД> | allow <домен> | browser chrome|edge|yandex|auto | autoupdate on|off | status | selftest | без аргументов — работать"); process.exit(2); }
