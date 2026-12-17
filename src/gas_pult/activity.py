"""Живая строка статуса сессии: что агент делает сейчас — по хвосту журнала Claude Code и экрану окна.

Фазы (поле ``phase``):

- ``sent`` — «Отправлено»: пульт вставляет текст в окно;
- ``delivered`` — «Доставлено в сессию»: вставка прошла, ход ещё не начался;
- ``queued`` — прошло 20 с, нового хода нет, а окно занято прошлой задачей — «сообщение в очереди»;
- ``stuck`` — прошло 20 с, нового хода нет и окно свободно — «не видно реакции» (кнопка «Экран»);
- ``started`` — «Взял в работу»: в журнале новый запрос, Claude ещё ничего не сделал;
- ``working`` — выполняет инструмент: «Читает файл X», «Выполняет команду …» (``tool`` — имя инструмента);
- ``thinking`` — «Думает…»: ход идёт, инструмента сейчас нет;
- ``waiting`` — «Ждёт вашего ответа»: вопрос или меню на экране (кнопка «Ответить»);
- ``retrying`` — поставщик отказал, Claude Code повторяет запрос: «Модель временно недоступна. Повтор 4 из 10»;
- ``failed`` — ответа не будет: ``error`` — вид отказа (``humanize.error_key``), кнопка «Сменить модель»;
- ``stopped`` — человек остановил; ``interrupted`` — ответ прервался, конца хода в журнале нет (кнопка «Продолжить»);
- ``done`` — «Готово»; ``idle`` — ничего не происходит.

До 16.12 отказ и остановка назывались «Готово»: 72 хода из 1 426 за 14 дней. ``key`` и ``args`` — фраза словаря
для панели (язык, простой режим), ``state`` — то же одним словом для API и диагностики (``STATES``).

``since`` — с какого момента (Unix-время) идёт фаза: от него панель и бот считают таймер «12 с».
Только стандартная библиотека; журнал читается с хвоста, разбор кэшируется по (файл, размер, время).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from gas_pult import humanize, transcripts

TAIL = 262144                     # байт хвоста журнала: что происходит сейчас
FAR = 32 << 20                    # байт: дальше начало хода не ищем
NO_REACTION = 20                  # с после «Доставлено» без нового хода — честно сказать почему
KEEP = 900                        # с: запись об отправке живёт 15 минут
UNSENT_KEEP = 6 * 3600            # «Не отправлено» — пока текст висит в поле ввода, но не дольше 6 ч


def _expired(rec: dict, now: float) -> bool:
    if rec.get("unsent_at"):
        return now - rec["unsent_at"] > UNSENT_KEEP
    return now - rec["sent_at"] > KEEP
NO_START = 300                     # с: ход «взят», а ни слова агента — сбой, а не «в работе» (#189 п. 4, приём bb)
STALE = 15                        # с: журнал говорит «ход идёт», а экран — «свободно» дольше этого — ход прерван

TEXTS = {"sent": "Отправлено", "delivered": "Доставлено в чат", "started": "Взял в работу",
         "thinking": "Думает…", "waiting": "Ждёт вашего ответа", "done": "Готово", "idle": "",
         "queued": "Занят предыдущей задачей — в очереди",
         "stuck": "Не видно реакции — показать экран?",
         "unsent": "Не отправлено — текст в поле ввода"}
ACTIVE = {"sent", "delivered", "started", "working", "thinking", "queued", "retrying"}         # ход идёт или начнётся
NO_ANSWER = {"failed", "stopped", "interrupted"}                               # ход кончился, а ответа не будет
STATES = {"queued": "QUEUED", "sent": "PREPARING", "delivered": "PREPARING", "stuck": "PREPARING",
          "unsent": "PREPARING", "started": "RUNNING", "working": "RUNNING", "thinking": "RUNNING",
          "waiting": "WAITING_FOR_USER", "retrying": "RETRYING", "stopped": "CANCELLED", "done": "COMPLETED",
          "failed": "FAILED", "interrupted": "INTERRUPTED"}
NEED_LOGIN = {"auth", "hold", "unpaid", "account"}


def phrase(phase: str, key: str, action: str = "", args: dict | None = None, **kw) -> dict:
    """Фаза с фразой словаря: ``text`` — по-русски (бот), ``key`` и ``args`` — для панели на языке человека."""
    text = humanize.text(key)["ru"]
    for k, v in (args or {}).items():
        text = text.replace("{" + k + "}", str(v))
    return {"phase": phase, "text": text, "key": key, "args": args or {}, "action": action, "tool": "", **kw}


def state_of(st: dict) -> str:
    """Состояние хода одним словом (docs/OBSERVABILITY.md); ничего не идёт — ""."""
    phase, err = st.get("phase"), st.get("error")
    if phase == "failed" and err in NEED_LOGIN:
        return "WAITING_FOR_AUTH"
    if phase == "failed" and err == "nostart":
        return "TIMED_OUT"
    if phase == "interrupted" and st.get("key") == "status.unfinished":      # итог действия неизвестен
        return "RECONCILIATION_REQUIRED"
    return STATES.get(str(phase), "")

# ---------- маскировка: в строке статуса не должно быть секретов ----------
SECRET_KEY = r"[A-Za-z0-9_.-]*(?:token|secret|passw(?:or)?d|pass|pwd|api[_-]?key|apikey|auth|credential|cookie|" \
             r"session|private|key)[A-Za-z0-9_.-]*"
MASKS = [
    (re.compile(r"(://)[^/\s:@]+:[^/\s@]+@"), r"\1***@"),                                   # https://user:pass@
    (re.compile(r"(?i)\b(bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 ***"),        # Authorization: Bearer …
    (re.compile(r"(?i)(" + SECRET_KEY + r")(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)"), r"\1\2***"),   # token=…, KEY: …
    (re.compile(r"\b([A-Z][A-Z0-9_]{2,})=(\"[^\"]*\"|'[^']*'|\S+)"), r"\1=***"),           # ENV_VAR=… перед командой
    (re.compile(r"(?i)(--?[a-z-]*(?:token|secret|password|passwd|key|auth)[a-z-]*)(\s+|=)(\S+)"), r"\1\2***"),
    (re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghs|github_pat|xox[abposr]|glpat|AKIA|AIza)[-_A-Za-z0-9]{8,}"), "***"),
    (re.compile(r"\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{32,}\b"), "***"),   # длинные ключи
    (re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}"), "***"),                                    # токен бота Telegram
]


def mask(text: str) -> str:
    """Скрыть то, что похоже на секрет: значения после ``token=``/``KEY=``, пароли в адресах, длинные ключи."""
    for rx, repl in MASKS:
        text = rx.sub(repl, text)
    return text


def clip(text: str, limit: int = 40) -> str:
    """Одна строка, не длиннее ``limit`` знаков (с «…»)."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def base(path: str) -> str:
    return clip(Path(str(path).rstrip("/")).name or str(path), 48)


def domain(url: str) -> str:
    """Только домен ссылки: путь и параметры могут содержать ключи."""
    try:
        host = urllib.parse.urlsplit(str(url).strip()).hostname or ""
    except ValueError:
        host = ""
    return host.removeprefix("www.") or "сайт"


def mcp_server(name: str) -> str:
    """mcp__claude_ai_Notion__notion-search → «Notion»; mcp__github__get_me → «github»."""
    server = name.split("__")[1] if name.count("__") >= 2 else name.removeprefix("mcp__")
    server = re.sub(r"^(claude_ai_|plugin_[a-z0-9-]+_)", "", server)
    return clip(server.replace("_", " ").strip() or "сервисом", 30)


def describe(name: str, arg: dict | None) -> str:
    """Инструмент Claude Code и его входные данные → что агент делает, человеческими словами."""
    a = arg if isinstance(arg, dict) else {}
    if name == "Read":
        return f"Читает файл {base(a.get('file_path', ''))}"
    if name in ("Edit", "MultiEdit"):
        return f"Правит файл {base(a.get('file_path', ''))}"
    if name == "Write":
        return f"Создаёт файл {base(a.get('file_path', ''))}"
    if name == "NotebookEdit":
        return f"Правит файл {base(a.get('notebook_path') or a.get('file_path', ''))}"
    if name in ("Grep", "Glob"):
        return f"Ищет в коде: {clip(mask(str(a.get('pattern', ''))), 40)}"
    if name == "WebSearch":
        return f"Ищет в интернете: {clip(mask(str(a.get('query', ''))), 50)}"
    if name == "WebFetch":
        return f"Открывает ссылку {domain(a.get('url', ''))}"
    if name in ("Bash", "PowerShell"):
        what = a.get("description") or a.get("command") or ""
        return f"Выполняет команду: {clip(mask(str(what)), 50)}" if what else "Выполняет команду"
    if name in ("Task", "Agent"):
        what = a.get("description") or ""
        return f"Запустил помощника: {clip(mask(str(what)), 40)}" if what else "Запустил помощника"
    if name in ("TodoWrite", "TaskCreate", "TaskUpdate"):
        return "Обновляет план"
    if name in ("AskUserQuestion", "ExitPlanMode"):
        return TEXTS["waiting"]
    if name == "Skill":
        return f"Использует навык {clip(str(a.get('skill', '')), 30)}".strip()
    if name.startswith("mcp__"):
        return f"Работает с {mcp_server(name)}"
    return f"Работает: {clip(name, 30)}"


# ---------- разбор журнала ----------
def stamp(ts: str) -> float:
    """ISO-время журнала («2026-11-02T10:00:00.123Z») → Unix-время; не разобрали — 0."""
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _blocks(e: dict) -> list[dict]:
    c = (e.get("message") or {}).get("content")
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def parse(entries, subagent: dict | None = None) -> dict:
    """Записи журнала (по порядку) → статус последнего хода.

    Ответ: ``phase`` (working, thinking, waiting, started, done, idle), ``text``, ``tool``, ``since``;
    служебные ``turn`` (когда начался ход), ``last`` (время последней записи), ``said`` (последний текст агента),
    ``prompt`` (отпечаток запроса),
    ``queued`` (сколько сообщений ждёт в очереди Claude Code). ``subagent`` — статус помощника (его журнал), если он
    сейчас работает: добавляется к «Запустил помощника».
    """
    turn = last = enq = picked = said = 0.0
    prompt, done, queued, state, fail = "", True, 0, "idle", ""
    open_tools: dict[str, tuple[str, dict, float]] = {}
    for e in entries:
        if not isinstance(e, dict) or e.get("isSidechain"):
            continue
        kind, ts = e.get("type"), stamp(e.get("timestamp", ""))
        # сообщение, отправленное во время хода, Claude Code ставит в очередь (enqueue) и забирает по ходу работы
        # (remove/dequeue + attachment queued_command) или следующим ходом
        if kind == "queue-operation":
            op = e.get("operation")
            if op == "enqueue":
                queued, enq = queued + 1, ts or enq
            elif op in ("dequeue", "remove"):
                queued, picked = max(0, queued - 1), ts or picked
            continue
        if kind == "attachment" and (e.get("attachment") or {}).get("type") == "queued_command":
            picked = max(picked, ts)
            continue
        if kind == "system" and e.get("subtype") == "turn_duration":
            done, open_tools = True, {}
            state, last = state if state in ("failed", "stopped") else "done", ts or last
            continue
        if kind == "user":
            blocks = _blocks(e)
            results = [b.get("tool_use_id") for b in blocks if b.get("type") == "tool_result"]
            if results:
                for r in results:
                    open_tools.pop(r, None)
                last, state = ts or last, "thinking"
                continue
            text = transcripts.text_of((e.get("message") or {}).get("content")).strip()
            if text.startswith("[Request interrupted"):
                done, state, open_tools, last = True, "stopped", {}, ts or last
                continue
            if transcripts.is_real_prompt(e) or transcripts.is_note(text):     # записка пульта тоже начинает ход
                turn = last = ts or last
                prompt = fingerprint(text)
                done, state, open_tools = False, "started", {}
            continue
        if kind != "assistant" or transcripts.is_filler(e):
            continue
        last = ts or last
        msg = e.get("message") or {}
        blocks = _blocks(e)
        if e.get("isApiErrorMessage"):                           # Claude Code перестал повторять: ответа не будет
            fail = humanize.error_key(transcripts.text_of(msg.get("content")), str(e.get("error") or ""))
            done, state, open_tools = True, "failed", {}
            continue
        for b in blocks:
            if b.get("type") == "tool_use":
                open_tools[str(b.get("id"))] = (str(b.get("name", "")), b.get("input") or {}, ts)
                state = "tool"
            elif b.get("type") in ("thinking", "redacted_thinking"):
                state = "thinking"
            elif b.get("type") == "text":
                state, said = "text", ts or said
        done = False
        # конец хода: end_turn у записи с текстом (у «размышления» того же ответа stop_reason тоже end_turn)
        kinds = {b.get("type") for b in blocks}
        if msg.get("stop_reason") in ("end_turn", "stop_sequence") and kinds - {"thinking"} and "tool_use" not in kinds:
            done, state, open_tools = True, "done", {}
    out = {"turn": turn, "last": last, "said": said, "prompt": prompt, "queued": queued, "enq": enq, "picked": picked,
           "tool": ""}
    if not turn and not last:
        return {**out, "phase": "idle", "text": "", "since": 0.0}
    if done and state == "failed":
        return {**out, **phrase("failed", f"fail.{fail}", "switch", error=fail), "since": last}
    if done and state == "stopped":
        return {**out, **phrase("stopped", "status.stopped"), "since": last}
    if done:
        return {**out, "phase": "done", "text": TEXTS["done"], "since": last}
    if open_tools:
        name, arg, ts = list(open_tools.values())[-1]
        text = describe(name, arg)
        phase = "waiting" if name in ("AskUserQuestion", "ExitPlanMode") else "working"
        if name in ("Task", "Agent") and subagent and subagent.get("phase") == "working":
            text = clip(f"{text} · {subagent['text']}", 90)
        return {**out, "phase": phase, "text": text, "tool": name, "since": ts or last}
    if state == "started":
        return {**out, "phase": "started", "text": TEXTS["started"], "since": turn}
    return {**out, "phase": "thinking", "text": TEXTS["thinking"], "since": last}


def fingerprint(text: str) -> str:
    """Отпечаток текста запроса: сравнить «наше ли это сообщение», не храня сам текст."""
    norm = " ".join(transcripts.PASTED.sub("", str(text)).split())
    return hashlib.sha1(norm.encode()).hexdigest()[:12]


def read_tail(f: Path, tail: int = TAIL) -> tuple[list[dict], int]:
    """Записи хвоста журнала и с какого байта они начинаются (целые строки: обрывок в начале хвоста пропускаем)."""
    with open(f, "rb") as fh:
        start = max(0, fh.seek(0, 2) - tail)
        fh.seek(start)
        data = fh.read()
    if start:
        cut = data.find(b"\n") + 1
        start, data = (start + cut, data[cut:]) if cut else (start + len(data), b"")
    out = []
    for line in data.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out, start


USER, SAID, CALL, RESULT = (re.compile(x) for x in (
    rb'"type": ?"user"', rb'"type": ?"(?:user|assistant)"', rb'"type": ?"tool_use"', rb'"tool_use_id": ?"([^"]+)"'))


def _entry(line: bytes) -> dict:
    try:
        e = json.loads(line)
    except ValueError:                               # обрывок первой строки
        return {}
    return e if isinstance(e, dict) and not e.get("isSidechain") else {}


@dataclass(frozen=True)
class Start:
    """Начало хода, которое не попало в хвост журнала."""
    prompt: dict | None = None                       # последний вопрос человека
    calls: dict = field(default_factory=dict)        # вызовы инструментов после него, ещё без итога: {id: запись}
    sign: dict | None = None                         # последнее, что было после вопроса: ход не «только начался»

    def entries(self) -> list[dict]:
        calls = {id(e): e for e in self.calls.values()}                  # одна запись — несколько вызовов
        return [e for e in (self.prompt, *calls.values(), self.sign if id(self.sign) not in calls else None) if e]


def turn_start(f: Path, a: int, b: int, known: Start) -> Start:
    """Начало хода в байтах журнала [a, b), границы по строкам; ``known`` — то же из байтов до ``a``. Итог бывает дальше
    от вызова, чем хвост журнала (139 из 38 094 вызовов за две недели, до 7,6 МБ): без вызова оборванное действие
    выглядело обычным обрывом, и пульт предлагал продолжить, а не проверить итог (рецензия 17.12). JSON разбираем только
    у похожих строк."""
    with open(f, "rb") as fh:
        fh.seek(a)
        lines = fh.read(max(0, b - a)).splitlines()
    prompt, calls, sign, at = known.prompt, dict(known.calls), known.sign, 0
    for n in range(len(lines) - 1, -1, -1):
        if USER.search(lines[n][:600]) and b'"tool_result"' not in lines[n][:2000] \
                and (e := _entry(lines[n])) and transcripts.is_real_prompt(e):
            prompt, calls, sign, at = e, {}, None, n + 1
            break
    for line in lines[at:]:
        if b'"tool_result"' in line:
            for i in RESULT.findall(line):
                calls.pop(i.decode(), None)
        elif CALL.search(line) and (e := _entry(line)).get("type") == "assistant":
            calls |= {str(x.get("id")): e for x in _blocks(e) if x.get("type") == "tool_use"}
    sign = next((e for line in reversed(lines[at:]) if SAID.search(line[:600]) and (e := _entry(line))), sign)
    return Start(prompt, calls, sign)


class Journal:
    """Разбор хвоста журнала с кэшем по (файл, размер, время): опрос раз в 1,5 с не перечитывает файл зря."""

    def __init__(self):
        self.cache: dict[str, tuple[tuple, dict]] = {}
        self.asked: dict[str, tuple[int, int, Start]] = {}               # файл → (inode, до байта, начало хода там)
        self.lock = threading.Lock()

    def entries(self, f: Path, ino: int) -> list[dict]:
        """Хвост журнала вместе с началом хода. Ход длиннее хвоста — вопрос человека и незакрытые действия берём
        отдельно: без них статус не знал, что ход идёт. Claude Code 2.1.350 (16.12) пишет между вопросом и ответом
        260 КБ служебных записей, и у каждого нового чата пульт говорил «Не видно реакции», хотя ответ уже пришёл."""
        rows, start = read_tail(f)
        if not start or any(isinstance(e, dict) and e.get("type") == "user" and transcripts.is_real_prompt(e)
                            for e in rows):
            return rows
        with self.lock:
            was, upto, known = self.asked.get(str(f), (0, 0, Start()))
        if was != ino or upto > start:
            upto, known = max(0, start - FAR), Start()
        known = turn_start(f, upto, start, known)
        with self.lock:
            if len(self.asked) > 200:
                self.asked.clear()
            self.asked[str(f)] = (ino, start, known)
        return [*known.entries(), *rows]

    def _parsed(self, f: Path, sub: dict | None = None) -> dict:
        st = f.stat()
        key = (st.st_size, st.st_mtime_ns, json.dumps(sub, sort_keys=True) if sub else "")
        with self.lock:
            hit = self.cache.get(str(f))
            if hit and hit[0] == key:
                return hit[1]
        res = parse(self.entries(f, st.st_ino), sub)
        with self.lock:
            if len(self.cache) > 200:
                self.cache.clear()
            self.cache[str(f)] = (key, res)
        return res

    def status(self, path: str, home: Path | None = None, sid: str = "", h=None) -> dict:
        """Статус журнала сессии: окно с ``sid`` — его журнал, иначе последний журнал папки ``path`` (у участника — в
        его папке Claude ``home``). ``h`` — адаптер агента окна (``harness.of(w)``, R13): не Claude Code — статус
        из его журнала (``h.status``, та же форма); без ``h`` и у Claude Code — журнал Claude, как раньше."""
        if h is not None and h.name != "claude":
            return h.status(h.journal(path, home, sid))
        f = transcripts.current(path, home, sid)
        if not f:
            return parse([])
        sub = None
        subs = sorted((f.with_suffix("") / "subagents").glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        if subs and time.time() - subs[-1].stat().st_mtime < 120:   # помощник пишет сейчас — что он делает
            s = self._parsed(subs[-1])
            sub = {"phase": s["phase"], "text": s["text"]} if s["phase"] == "working" else None
        return self._parsed(f, sub)


# ---------- экран ----------
SPINNER = re.compile(r"^\s*[✻✶✳✢✽·*●]\s+([A-Za-zА-Яа-яЁё][\w\s'-]{0,30}?(?:…|\.\.\.))")
TIMER = re.compile(r"\((\d+[smh](?:\s*\d+[sm])?)\b")


def spinner(lines: list[str]) -> str:
    """Текст спиннера Claude Code с экрана: «✻ Pondering… (12s · esc to interrupt)» → «Pondering… · 12s»."""
    for line in reversed(lines[-15:]):
        if m := SPINNER.search(line):
            word = m.group(1).strip()
            t = TIMER.search(line)
            return clip(word + (f" · {t.group(1)}" if t else ""), 40)
    return ""


RETRY = re.compile(r"retrying in\b[^\n]{0,40}?\battempt\s+(\d+)\s*(?:/|of)\s*(\d+)", re.I)


def retrying(lines: list[str]) -> tuple[int, int] | None:
    """«✻ 503 busy · retrying in 5s · attempt 4/10» внизу экрана → (4, 10): поставщик отказал, Claude Code повторяет."""
    m = next((m for line in reversed(lines[-15:]) if (m := RETRY.search(line))), None)
    return (int(m.group(1)), int(m.group(2))) if m else None


TOKENS = re.compile(r"[↓↑]\s*([\d.]+)\s*(k?)\s*tokens")


def tokens(lines: list[str]) -> float:
    """Счётчик токенов в спиннере («↓ 3.4k tokens»): поставщик отвечает — ход идёт, даже если журнал молчит
    (долгое размышление на высоком уровне усилий). Нет счётчика — 0."""
    for line in reversed(lines[-15:]):
        if SPINNER.search(line) and (m := TOKENS.search(line)):
            return float(m.group(1)) * (1000 if m.group(2) else 1)
    return 0.0


# ---------- фазы до хода: отправлено → доставлено → взял в работу ----------
class Sends:
    """Что и когда отправили в окно (только в памяти процесса): фазы до того, как ход появится в журнале."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self.items: dict[str, dict] = {}
        self.lock = threading.Lock()

    def sent(self, wid: str, text: str) -> dict:
        now = self.clock()
        with self.lock:
            for k in [k for k, v in self.items.items() if _expired(v, now)]:
                del self.items[k]
            rec = {"sent_at": now, "hash": fingerprint(text), "delivered_at": None}
            self.items[wid] = rec
            return rec

    def delivered(self, wid: str):
        with self.lock:
            if rec := self.items.get(wid):
                rec["delivered_at"] = self.clock()
                rec.pop("unsent_at", None)

    def unsent(self, wid: str):
        """Перепроверка или сторож: текст висит в поле ввода неотправленным — строка статуса «Не отправлено»."""
        with self.lock:
            if rec := self.items.get(wid):
                rec["unsent_at"] = self.clock()
            else:
                self.items[wid] = {"sent_at": self.clock(), "hash": "", "delivered_at": None,
                                   "unsent_at": self.clock()}

    def failed(self, wid: str):
        with self.lock:
            self.items.pop(wid, None)

    def get(self, wid: str) -> dict | None:
        with self.lock:
            rec = self.items.get(wid)
            if rec and _expired(rec, self.clock()):
                self.items.pop(wid, None)
                return None
            return dict(rec) if rec else None

    def taken(self, wid: str, sent_at: float):
        """Сообщение в работе. Пока смотрели журнал, могли отправить следующее — его запись не трогаем."""
        with self.lock:
            if (self.items.get(wid) or {}).get("sent_at") == sent_at:
                del self.items[wid]


def combine(journal: dict, rec: dict | None = None, screen: dict | None = None, now: float | None = None,
            sends: Sends | None = None, wid: str = "", sure: bool = True) -> dict:
    """Журнал + запись об отправке + экран → статус для панели и бота (``_combine``) и его ``state``."""
    res = _combine(journal, rec, screen, time.time() if now is None else now, sends, wid, sure)
    return {**res, "state": state_of(res)}


def _combine(journal: dict, rec: dict | None, screen: dict | None, now: float, sends: Sends | None, wid: str,
             sure: bool) -> dict:
    """``screen``: ``{"busy": bool, "dialog": bool, "spinner": str, "retry": (n, m) | None}`` — экран окна (или None).
    ``sends``/``wid`` — если запрос уже в журнале, запись об отправке снимается (дальше — только журнал). ``sure`` —
    по экрану этого агента точно видно, что он занят (Claude Code): тогда обрыв называем обрывом."""
    scr = screen or {}
    res = {k: journal[k] for k in ("phase", "text", "tool", "since", "key", "args", "error", "action") if k in journal}
    res["queued"] = journal.get("queued", 0)
    if rec:
        sent, turn = rec["sent_at"], journal.get("turn", 0)
        same = bool(rec["hash"]) and journal.get("prompt") == rec["hash"]
        # ход начался после отправки: часы журнала и пульта — одной машины. У части агентов время — до секунды. Запаса
        # «минус 2 с» больше нет: второе сообщение подряд считалось принятым по первому, а само висело в поле ввода
        took = (turn >= sent or journal.get("picked", 0) >= sent or (same and turn >= sent - 60)
                or (turn == int(turn) and turn >= int(sent)))
        if took:
            if sends is not None and wid:
                sends.taken(wid, sent)
            rec = None
        elif rec.get("unsent_at"):                 # перепроверка: наш текст висит в поле ввода (bot.Pult.recheck)
            res |= {"phase": "unsent", "text": TEXTS["unsent"], "tool": "", "since": rec["unsent_at"],
                    "action": "enter"}
        elif not rec.get("delivered_at"):
            res |= {"phase": "sent", "text": TEXTS["sent"], "tool": "", "since": sent}
        elif journal.get("enq", 0) >= int(sent) and journal.get("queued", 0) > 0:     # Claude Code поставил в очередь
            res |= {"phase": "queued", "text": TEXTS["queued"], "tool": "", "since": journal["enq"]}
        elif now - rec["delivered_at"] < NO_REACTION:
            res |= {"phase": "delivered", "text": TEXTS["delivered"], "tool": "", "since": rec["delivered_at"]}
        else:
            busy = scr.get("busy") or journal.get("phase") in ("working", "thinking", "started") \
                or journal.get("queued", 0) > 0
            phase = "queued" if busy else "stuck"
            res |= {"phase": phase, "text": TEXTS[phase], "tool": "", "since": rec["delivered_at"],
                    "action": "screen" if phase == "stuck" else ""}
    if scr.get("dialog"):                          # вопрос или меню на экране — главное, что нужно знать
        return {"phase": "waiting", "text": TEXTS["waiting"], "tool": "", "action": "answer",
                "since": res.get("since") or now, "spinner": "", "queued": res["queued"], "now": now}
    if res["phase"] == "waiting":
        res["action"] = "answer"
    if scr.get("retry") and res["phase"] in ("started", "thinking", "working", "delivered", "queued"):
        n, m = scr["retry"]
        if now - (journal.get("last") or res.get("since") or now) <= NO_START:
            res |= phrase("retrying", "status.retrying", "switch", {"n": n, "m": m})
        else:                                      # повторяет дольше 5 минут — это уже отказ, а не «подождите»
            err = "nostart" if res["phase"] in ("started", "delivered") else "overloaded"
            res |= phrase("failed", f"fail.{err}", "switch", error=err)
    # журнал говорит «ход идёт», а на экране давно нет «esc to interrupt» — ход прерван (Esc, сбой поставщика)
    if (not rec and screen is not None and res["phase"] in ("working", "thinking", "started") and not scr.get("busy")
            and now - (journal.get("last") or 0) > STALE):
        res |= phrase("interrupted", "status.unfinished" if res["phase"] == "working" else "status.interrupted",
                      "continue") if sure else {"phase": "done", "text": TEXTS["done"], "tool": ""}
        res["since"] = journal.get("last") or now
    # ход «взят» (запрос в журнале), но агент не сказал ни слова и не вызвал ни одного инструмента за NO_START —
    # поставщик принял запрос и не начал; сессия не должна висеть «в работе» часами
    if res["phase"] == "started" and now - (res.get("since") or now) > NO_START and not scr.get("tokens"):
        res |= phrase("failed", "fail.nostart", "switch", error="nostart")
    res["spinner"] = scr.get("spinner", "") if res["phase"] in ("working", "thinking", "started") else ""
    res.setdefault("action", "")
    res["now"] = now
    return res


def elapsed(sec: float) -> str:
    """12 → «12 с», 75 → «1 мин 15 с», 3700 → «1 ч 1 мин»."""
    sec = max(0, int(sec))
    if sec < 60:
        return f"{sec} с"
    if sec < 3600:
        return f"{sec // 60} мин" + (f" {sec % 60} с" if sec % 60 else "")
    return f"{sec // 3600} ч {sec % 3600 // 60} мин"


ICON = {"sent": "⏳", "delivered": "📨", "started": "✅", "working": "⚙️", "thinking": "💭", "queued": "🕓",
        "stuck": "⚠️", "failed": "⚠️", "unsent": "⚠️", "waiting": "⏸", "done": "✅", "idle": "✅"}


def line(st: dict, now: float | None = None, started: bool = False) -> str:
    """Одна строка для бота: «✅ Взял в работу · Читает файл X · 12 с»."""
    now = time.time() if now is None else now
    phase = st.get("phase") or "idle"
    parts = [st.get("text") or TEXTS.get(phase) or "Готово"]
    if started and phase in ("working", "thinking"):
        parts.insert(0, TEXTS["started"])
    if st.get("spinner"):
        parts.append(f"({st['spinner']})")
    if phase in ACTIVE and st.get("since"):
        parts.append(elapsed(now - st["since"]))
    if phase == "waiting":
        parts.append("ответьте в сообщении с вопросом")
    icon = ICON["started"] if started and phase in ("working", "thinking") else ICON.get(phase, "•")
    return f"{icon} " + " · ".join(p for p in parts if p)
