"""Сторож входа коннекторов (решение владельца 22.11, фаза 1 из трёх; docs/CONNECTORS.md, «Автовход»).

Коннектор (MCP-сервер, плагин) потерял вход — система входит заново сама; от владельца — самое большее одно окно с
уже заполненными полями. Фаза 1 (здесь): **обнаружение, квитанции, задачи владельцу, заготовка базы паролей**.
Фаза 2 — ``relogin.py``: «Разрешить» в Chrome агента — только по отпечатку, который владелец уже разрешал
(``approved`` в состоянии); пароль из базы — только для сервисов из ``relogin.PASSWORD_SERVICES``.

- ``collect`` — статус коннекторов по harness: Claude Code (и FCC — тот же ``claude`` и та же папка) — разбор
  ``claude mcp list``; Pi — ``pi mcp list --json``; OpenCode — разбор ``opencode mcp list`` (формат сверен с
  программой 1.x: «✓ имя connected», «⚠ имя needs authentication», «✗ имя failed»). Hermes — не проверяется:
  ``hermes mcp list`` показывает только «включён в настройках», а не связь (отказавший сервер там «✓ enabled»).
- ``watch`` — сравнение с прошлым разом (``<данные>/connwatch_state.json``): переход в needs_auth / failed —
  событие ``connector_down`` (только harness, имя, состояние — без текстов ошибок), ``relogin``; нельзя
  автоматически — задача «ждёт вас»: одна на причину (``cause``), а не на каждое подключение. Восстановились все —
  задача закрыта. Квитанцию владельцу шлёт бот по этим событиям (``alerts.Watch.connectors``) — одну на пачку.
- ``units`` / ``install`` — systemd user timer раз в 30 минут, служба oneshot (постоянного процесса нет).
- ``vault_init`` / ``vault_get`` — отдельная база паролей коннекторов ``connectors.kdbx`` с ключ-файлом без
  мастер-пароля (её читает только пульт; агентам путь закрыт ``secrets_guard``). Значение не пишется никуда.

Никогда: обход 2FA и капчи, ввод пароля Google и Telegram — только живая сессия человека.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from gas_pult import config, store

RUN = subprocess.run                     # тесты подменяют: без настоящих claude, pi, opencode и keepassxc-cli
TIMEOUT = 180                            # с: claude mcp list проверяет все серверы — бывает минута и больше
STATES = ("ok", "needs_auth", "failed", "unknown")
DOWN = ("needs_auth", "failed")
# плагины без входа владельцу не нужны (22.11); browser-local — мост к компьютеру (выключен компьютер — не потеря
# входа, его видно в «Настройки → Компьютеры»); plugin:telegram — канал бота есть только в сессиях, запущенных с ним
DEFAULT_EXCLUDE = ("plugin:design:*", "plugin:gitlab:*", "browser-local", "plugin:telegram:*")
TITLES = {"claude": "Claude Code", "pi": "Pi", "opencode": "OpenCode", "hermes": "Hermes"}
NOT_CHECKED = {
    "hermes": "hermes mcp list показывает только «включён в настройках» (✓ enabled), а не связь: отказавший сервер "
              "там тоже «✓ enabled»; машиночитаемого вывода нет",
}
UNIT = "gas-pult-connwatch"


# ---------- разбор вывода ----------
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_CLAUDE = re.compile(r"^(?P<name>\S.*?): (?P<transport>.*?) - (?P<icon>[✔✓✘✗!-]) (?P<status>.+)$")


def _detail(s: str) -> str:
    """Текст ошибки — без секретов (``secrets_guard.redact``) и не длиннее 200 знаков."""
    from gas_pult import secrets_guard

    return secrets_guard.redact(" ".join(str(s or "").split()))[0][:200]


def _item(harness: str, name: str, state: str, detail: str = "") -> dict:
    return {"harness": harness, "name": name, "state": state, "detail": _detail(detail)}


def parse_claude(text: str) -> list[dict]:
    """``claude mcp list``: «имя: адрес - ✔ Connected» · «! Needs authentication» · «✘ Failed to connect — …» ·
    «- Not configured» (последнее — unknown: не настроен, а не потерял вход)."""
    out = []
    for line in str(text or "").splitlines():
        m = _CLAUDE.match(line.strip())
        if not m:
            continue
        icon, status = m["icon"], m["status"].strip()
        low = status.lower()
        if icon in "✔✓" and low.startswith("connected"):
            state, detail = "ok", ""
        elif "needs authentication" in low or "needs auth" in low:
            state, detail = "needs_auth", ""
        elif icon in "✘✗" or low.startswith("failed"):
            state, detail = "failed", re.sub(r"^failed to connect\s*[—–-]?\s*", "", status, flags=re.I)
        else:
            state, detail = "unknown", status
        out.append(_item("claude", m["name"].strip(), state, detail))
    return out


def parse_pi(text: str) -> list[dict]:
    """``pi mcp list --json``: {"servers": [{name, enabled, state, error?}]}; state — connected · needs-auth ·
    failed · disabled · connecting · pending."""
    try:
        d = json.loads(text or "{}")
    except ValueError:
        return []
    out = []
    for s in d.get("servers") or [] if isinstance(d, dict) else []:
        if not isinstance(s, dict) or not s.get("name"):
            continue
        st = str(s.get("state") or "")
        state = {"connected": "ok", "needs-auth": "needs_auth", "needs_auth": "needs_auth",
                 "failed": "failed", "error": "failed"}.get(st, "unknown")
        if s.get("enabled") is False:
            state = "unknown"
        out.append(_item("pi", str(s["name"]), state, s.get("error") or ("" if state != "unknown" else st)))
    return out


_OC_HEAD = re.compile(r"^[●○◆◇│\s]*[✓✔⚠✗✘○]\s+(?P<name>\S+)\s+(?P<status>connected|disabled|needs authentication|"
                      r"needs client registration|failed|not initialized)\b")
_OC_STATE = {"connected": "ok", "needs authentication": "needs_auth", "needs client registration": "needs_auth",
             "failed": "failed"}


def parse_opencode(text: str) -> list[dict]:
    """``opencode mcp list`` (только текст, с цветом): «●  ✓ github connected», под ним «│  <ошибка>» (без серого
    цвета) и «│  <адрес>» (серым). Ошибка — в detail; адрес не берём."""
    lines = str(text or "").splitlines()
    out = []
    for i, raw in enumerate(lines):
        m = _OC_HEAD.match(_ANSI.sub("", raw))
        if not m:
            continue
        state = _OC_STATE.get(m["status"], "unknown")
        detail = m["status"] if state == "unknown" else ""
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if state == "failed" and "\x1b[90m" not in nxt:
            detail = _ANSI.sub("", nxt).strip(" │\t")
        out.append(_item("opencode", m["name"], state, detail))
    return out


HARNESS = {   # команда, разбор; рабочая папка — домашняя (серверы проекта не смешиваем)
    "claude": (["claude", "mcp", "list"], parse_claude),
    "pi": (["pi", "mcp", "list", "--json"], parse_pi),
    "opencode": (["opencode", "mcp", "list"], parse_opencode),
}


def _which(cmd: str) -> bool:
    from shutil import which

    return which(cmd) is not None


def check(harness: str, run=None, which=_which) -> list[dict]:
    """Коннекторы одного harness. Программы нет, не ответила, вывод не разобран — одна строка «*» с причиной."""
    if harness in NOT_CHECKED:
        return [_item(harness, "*", "unknown", "не проверяется: " + NOT_CHECKED[harness])]
    cmd, parse = HARNESS[harness]
    if not which(cmd[0]):
        return [_item(harness, "*", "unknown", f"{cmd[0]} не установлен")]
    try:
        r = (run or RUN)(cmd, capture_output=True, text=True, timeout=TIMEOUT, cwd=str(Path.home()),
                         stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return [_item(harness, "*", "unknown", f"{' '.join(cmd)}: {type(e).__name__}")]
    items = parse(r.stdout or "")
    if not items:
        return [_item(harness, "*", "unknown", f"{' '.join(cmd)}: код {r.returncode}, вывод не разобран")]
    return items


def collect(harnesses=("claude", "pi", "opencode", "hermes"), run=None, which=_which) -> list[dict]:
    """Все harness параллельно (claude mcp list идёт до минуты): [{harness, name, state, detail}]."""
    with ThreadPoolExecutor(max_workers=len(harnesses) or 1) as ex:
        parts = list(ex.map(lambda h: check(h, run, which), harnesses))
    return [x for p in parts for x in p]


# ---------- исключения ----------
def excludes(cfg_dir: Path | None = None) -> list[str]:
    """Шаблоны имён, которые не проверяем: ``DEFAULT_EXCLUDE`` и ``exclude = [...]`` из
    ``<config>/connwatch.toml`` (шаблоны fnmatch; «harness/имя» — только для одного harness)."""
    pats = list(DEFAULT_EXCLUDE)
    p = Path(cfg_dir or config.config_dir()) / "connwatch.toml"
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        raw = {}
    pats += [str(x) for x in raw.get("exclude") or [] if str(x).strip()]
    return pats


def excluded(item: dict, pats) -> bool:
    for p in pats:
        h, sep, n = p.partition("/")
        if sep and h in TITLES:
            if h == item["harness"] and fnmatch.fnmatchcase(item["name"], n):
                return True
        elif fnmatch.fnmatchcase(item["name"], p):
            return True
    return False


# ---------- автовход: точка расширения ----------
@dataclass
class Result:
    done: bool                 # вошёл сам (фазы 2–3); False — нужен человек
    why: str = ""              # почему не сам
    hint: str = ""             # что нажать человеку — одна строка
    outcome: str = ""          # clicked · needs_owner · failed; пусто — автовход не пробовали (без события)
    fp: dict | None = None     # отпечаток страницы согласия (relogin.fingerprint) — запомнить после ручного успеха


def hint(c: dict) -> str:
    """Что сделать человеку, чтобы войти заново: одна строка, без технических слов там, где можно."""
    name, h, down = c["name"], c["harness"], c["state"]
    if down == "failed":
        cmd = {"claude": "в окне Claude Code — /mcp", "pi": "pi mcp list", "opencode": "opencode mcp list"}.get(h)
        return (f"Сервер «{name}» не запускается." + (f" Проверьте: {cmd}." if cmd else "")
                + (f" Ошибка: {c['detail']}" if c.get("detail") else ""))
    if h == "claude" and name.startswith("claude.ai "):
        return f"Откройте claude.ai → Настройки → Коннекторы → «{name[10:]}» → Подключить"
    if h == "claude":
        return f"В окне Claude Code наберите /mcp → «{name}» → Authenticate и нажмите «Разрешить» в браузере"
    if h == "pi":
        return f"В терминале: pi mcp login {name} — и нажмите «Разрешить» в браузере"
    if h == "opencode":
        return f"В терминале: opencode mcp auth {name} — и нажмите «Разрешить» в браузере"
    return f"Войдите в «{name}» заново"


def enabled(cfg_dir: Path | None = None) -> bool:
    """Автовход выключен, пока в ``connwatch.toml`` нет ``relogin = true``: ``claude mcp login`` стирает старые токены
    коннектора, поэтому включается только после живой проверки на сервере (22.11)."""
    try:
        raw = tomllib.loads((Path(cfg_dir or config.config_dir()) / "connwatch.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        raw = {}
    return raw.get("relogin", False) is True


def relogin(c: dict, approved: dict | None = None) -> Result:
    """Войти заново без человека (фаза 2, ``relogin.run``): только needs_auth; «Разрешить» — только при совпавшем
    отпечатке ``approved``. Обход 2FA и капчи, пароли Google и Telegram — никогда."""
    if c.get("state") != "needs_auth" or not enabled():
        return Result(False, "автовход не пробовали: " + ("сервер не запускается" if c.get("state") != "needs_auth"
                                                          else "выключен (включить: relogin = true)"), hint(c))
    from gas_pult import relogin as rl

    return rl.run(c, approved)


# ---------- сравнение с прошлым разом ----------
def key(c: dict) -> str:
    return f"{c['harness']}:{c['name']}"


def cause(c: dict) -> str:
    """Что чинить. Серверы не запускаются — причина обычно одна на всех (лёг общий шлюз, нет сети). Вход — свой у
    каждого сервиса, но один на все оболочки. Подключения с одной причиной ждут в одной задаче: 29.12 одна поломка
    шлюза завела владельцу 12 задач."""
    return "failed" if c["state"] == "failed" else f"auth:{c['name']}"


def shells(cs: list[dict]) -> str:
    return ", ".join(dict.fromkeys(TITLES.get(c["harness"], c["harness"]) for c in cs))


def who(cs: list[dict]) -> str:
    """«browser, mail (Claude Code, Pi); linear (Pi)» — имена с одним набором оболочек вместе."""
    cs, names = sorted(cs, key=key), {}
    for n in dict.fromkeys(c["name"] for c in cs):
        names.setdefault(shells([c for c in cs if c["name"] == n]), []).append(n)
    return "; ".join(f"{', '.join(ns)} ({hs})" for hs, ns in names.items())


def task_title(*cs: dict) -> str:
    head = ("Войти заново" if cs[0]["state"] != "failed" else
            "Не работает подключение" if len({c["name"] for c in cs}) == 1 else "Не работают подключения")
    return f"{head}: {who(list(cs))}"[:200]


def task_next(cs: list[dict]) -> str:
    """Что сделать. Вход — что нажать в каждой оболочке; серверы не запускаются — причина, одинаковая — один раз."""
    if len(cs) == 1 or cs[0]["state"] != "failed":
        return "; ".join(c["hint"] for c in cs)
    why: dict[str, str] = {}
    for c in cs:                                             # оболочки пишут об одном по-разному — берём первую
        why.setdefault(c["name"], (c.get("why") or "неизвестна").rstrip("."))
    same: dict[str, list[str]] = {}
    for n, x in why.items():
        same.setdefault(x, []).append(n)
    text = next(iter(same)) if len(same) == 1 else "; ".join(f"{', '.join(ns)} — {x[:80]}" for x, ns in same.items())
    return f"Причина: {text}. Задача закроется сама, когда всё заработает."


def waiting(conns: dict, tid: str) -> list[str]:
    """Кто ещё ждёт в задаче ``tid``."""
    return [k for k, v in conns.items() if tid and v.get("task") == tid and v.get("state") in DOWN]


class Watch:
    """``<данные>/connwatch_state.json``: {"conns": {harness:имя: {state, task?, hint?, why?, since, at}}, "checked":
    время}; ``at`` — когда подключение проверено в последний раз (нераспознанное в проходе — время не обновляется);
    ``hint``, ``why`` — что нажать и причина, для общей задачи (нет их — запись прежнего вида: задача своя)."""

    def __init__(self, data: Path, clock=time.time, relogin_fn=None):
        # состояние: conns; approved / pending — отпечатки страницы согласия (harness:имя → relogin.fingerprint)
        self.data = Path(data)
        self.path = self.data / "connwatch_state.json"
        self.clock = clock
        self.relogin = relogin_fn or relogin

    def _tasks(self):
        from gas_pult import tasks

        return tasks.Tasks(self.data / "tasks.json")

    def _events(self):
        from gas_pult import chatlog

        return chatlog.Log(self.data / "chat-events.jsonl", clock=self.clock)

    def _conns(self) -> dict:
        return store.load_json(self.path).get("conns") or {}

    @staticmethod
    def _alive(t, tid: str) -> bool:
        return bool(tid and (x := t.get(tid)) and x.get("status") != "done")

    def _task(self, t, tid: str, title: str, text: str) -> str:
        """Открытая задача есть (по id или заголовку) — обновить, нет — завести."""
        if not self._alive(t, tid):
            tid = next((x["id"] for x in t.list() if x.get("title") == title and x.get("status") != "done"), "")
        if tid:
            t.update(tid, {"title": title, "next": text, "status": "waiting"})
            return tid
        return t.add({"title": title, "kind": "other", "status": "waiting", "next": text,
                      "urgent": "yes", "important": "yes"}, by="сторож коннекторов")["id"]

    def _open_task(self, t, c: dict, tid: str, text: str) -> str:
        """Задача одного подключения (``connhealth``: вызовы не проходят). Сторож по нему уже ждёт — второй не будет."""
        seen = self._conns().get(key(c)) or {}
        if seen.get("state") in DOWN and self._alive(t, seen.get("task", "")):
            return seen["task"]
        return self._task(t, tid, task_title(c), text)

    def _close_task(self, t, tid: str, conns: dict | None = None):
        """Закрыть, если в задаче больше никто не ждёт."""
        if not tid or waiting(self._conns() if conns is None else conns, tid):
            return
        try:
            if self._alive(t, tid):
                t.update(tid, {"status": "done"})
        except (LookupError, ValueError):
            pass

    def _why(self, c: dict) -> str:
        """Причина для человека: если подключение идёт через общий шлюз и сломано там — слова шлюза, а не «404»."""
        gw = (store.load_json(self.data / "connhealth.json").get("conns") or {}).get(f"gateway:{c['name']}") or {}
        return _detail(gw.get("last_error")) if gw.get("status") == "failed" and gw.get("last_error") else \
            c.get("detail", "")

    def _sync(self, t, conns: dict, left: set[str]):
        """Задачи после прохода. Новая поломка идёт в открытую задачу своей причины. Из задачи кто-то ушёл (``left``) —
        обновить список, ушли все — закрыть. Человек закрыл задачу сам — не открываем: в новую идут только новые."""
        groups: dict[str, list[tuple[dict, dict]]] = {}
        for k, v in sorted(conns.items()):
            if v.get("state") in DOWN and "hint" in v:
                h, _, name = k.partition(":")
                c = {**v, "harness": h, "name": name}
                groups.setdefault(cause(c), []).append((v, c))
        for rows in groups.values():
            tid = next((v["task"] for v, _ in rows if self._alive(t, v.get("task", ""))), "")
            rows = [(v, c) for v, c in rows if v.get("task", tid) == tid]
            if tid in left or any("task" not in v for v, _ in rows):
                cs = [c for _, c in rows]
                tid = self._task(t, tid, task_title(*cs), task_next(cs))
                for v, _ in rows:
                    v["task"] = tid
        for tid in left:
            self._close_task(t, tid, conns)

    def run(self, items: list[dict], pats=(), dry: bool = False) -> list[str]:
        """Переходы и действия. ``dry`` — только сказать, что было бы: ни состояния, ни событий, ни задач."""
        now = self.clock()
        st = store.load_json(self.path)
        conns = st.setdefault("conns", {})
        checked = {c["harness"] for c in items if c["name"] != "*"}
        seen, out = set(), []
        left: set[str] = set()                                       # задачи, из которых кто-то ушёл
        back: list[tuple[dict, str]] = []                            # кто снова на связи и в какой задаче ждал
        t = ev = None
        if not dry:
            t, ev = self._tasks(), self._events()
        for c in items:
            if c["name"] == "*" or excluded(c, pats):
                continue
            k = key(c)
            seen.add(k)
            prev = conns.get(k) or {}
            was = prev.get("state") in DOWN
            if c["state"] == "unknown":
                continue                                             # не знаем — прошлое состояние не трогаем
            if c["state"] in DOWN and not was:
                if dry:                                              # автовход — это вход по-настоящему
                    out.append(f"{k}: {c['state']} → было бы: автовход; не выйдет — событие connector_down, "
                               f"задача «{task_title(c)}»: {hint(c)}")
                    continue
                if c["state"] == "failed":
                    c = {**c, "detail": self._why(c)}
                r = self.relogin(c, (st.get("approved") or {}).get(k))
                if r.outcome:
                    from gas_pult.relogin import scrub

                    ev.event("connector_relogin", harness=c["harness"], name=c["name"][:80], result=r.outcome,
                             reason=scrub(r.why)[:200])
                if r.fp and r.outcome == "needs_owner":              # запомнить после ручного успеха
                    st.setdefault("pending", {})[k] = r.fp
                if r.done:
                    out.append(f"{k}: {c['state']} → вошёл автоматически")
                    if not dry:
                        conns[k] = {"state": c["state"], "since": now, "at": now}
                    continue
                out.append(f"{k}: {c['state']} → событие connector_down, задача «{task_title(c)}»: {r.hint}")
                if not dry:
                    ev.event("connector_down", harness=c["harness"], name=c["name"][:80], state=c["state"])
                    conns[k] = {"state": c["state"], "since": now, "hint": r.hint, "why": c.get("detail", "")}
            elif c["state"] in DOWN:
                if not dry:
                    conns[k] = {**prev, "state": c["state"]}
                    if "hint" in prev and c["state"] != prev["state"]:   # не запускался, а теперь просит войти — чинить
                        conns[k].update(hint=hint(c), why=c.get("detail", ""))   # другое, задача другая
                        left.add(conns[k].pop("task", ""))
            elif was:
                out.append(f"{k}: снова ok → событие connector_up, задача закрыта, если в ней больше никто не ждёт")
                if not dry:
                    if fp := (st.get("pending") or {}).pop(k, None):     # владелец разрешил сам — запомнить права
                        st.setdefault("approved", {})[k] = {**fp, "at": now}
                    back.append((c, prev.get("task", "")))
                    left.add(prev.get("task", ""))
                    conns[k] = {"state": "ok", "since": now}
            elif not dry and prev.get("state") != "ok":
                conns[k] = {"state": "ok", "since": now}
            if not dry and k in conns:
                conns[k]["at"] = now                             # когда проверено именно это подключение («Обзор»)
        for k in [k for k in conns if k.split(":", 1)[0] in checked and k not in seen]:
            out.append(f"{k}: больше нет в списке — забыл" + (", задача закрыта" if conns[k].get("task") else ""))
            if not dry:
                left.add(conns.pop(k).get("task", ""))
        if not dry:
            self._sync(t, conns, left - {""})
            for c, tid in back:                                      # после задач: квитанция скажет, закрыта ли она
                n = len(waiting(conns, tid))
                ev.event("connector_up", harness=c["harness"], name=c["name"][:80], state="ok",
                         **({"left": n} if n else {}))
            st["checked"] = now
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            store.save_json(self.path, st)
        return out


def forget(data: Path, k: str = "") -> list[str]:
    """Забыть разрешённые отпечатки: ``k`` — «harness:имя», пусто — все. Следующий вход — снова через владельца."""
    path = Path(data) / "connwatch_state.json"
    st = store.load_json(path)
    gone = []
    for part in ("approved", "pending"):
        d = st.get(part) or {}
        for x in [x for x in d if not k or x == k]:
            d.pop(x)
            gone.append(f"{part}: {x}")
    if gone:
        store.save_json(path, st)
    return gone


def receipt(evs: list[dict]) -> str:
    """Квитанция владельцу по событиям ``connector_down`` / ``connector_up`` — одно сообщение на пачку, одна строка на
    причину: двенадцать строк про один упавший шлюз никто не читает."""
    groups: dict[str, list[dict]] = {}
    for e in evs:
        c = {"harness": e.get("harness") or "?", "name": str(e.get("name") or "?")[:80], "state": e.get("state")}
        groups.setdefault(("up", e.get("left") or 0) if e.get("ev") == "connector_up" else (cause(c), 0), []).append(c)
    lines = []
    for (kind, left), cs in groups.items():
        many, one = len({c["name"] for c in cs}) > 1, f"Коннектор «{cs[0]['name']}» ({shells(cs)})"
        if kind == "failed":
            lines.append(f"⚠ Не работают подключения: {who(cs)} — задача в «Ждут вас»." if many else
                         f"⚠ {one} не запускается — задача в «Ждут вас».")
        elif kind != "up":
            lines.append(f"⚠ {one} потерял вход — что нажать, в задаче «Ждут вас».")
        elif left:
            lines.append(f"✓ Снова на связи: {who(cs)}. Ещё ждут в той же задаче: {left}.")
        else:
            lines.append(f"✓ Снова на связи: {who(cs)} — задача закрыта." if many else
                         f"✓ {one} снова на связи — вошёл заново, задача закрыта.")
    return "\n".join(lines)


# ---------- systemd: таймер раз в 30 минут, служба oneshot ----------
def _src_path() -> str:
    """Запуск из исходников (рядом .git) — PYTHONPATH на них: служба видит ту же версию, что бот."""
    src = Path(__file__).resolve().parents[1]
    return str(src) if (src.parent / ".git").exists() else ""


def units(python: str | None = None, path_env: str | None = None, src: str | None = None) -> dict[str, str]:
    """Тексты ``gas-pult-connwatch.service`` и ``.timer``."""
    python = python or sys.executable
    src = _src_path() if src is None else src
    path_env = path_env or os.pathsep.join(dict.fromkeys([str(Path(python).parent), str(Path.home() / ".local/bin"),
                                                          "/usr/local/bin", "/usr/bin", "/bin"]))
    env = f"Environment=PATH={path_env}\n" + (f"Environment=PYTHONPATH={src}\n" if src else "")
    service = f"""[Unit]
Description=gas-pult — проверка входа коннекторов (MCP)
After=network-online.target

[Service]
Type=oneshot
ExecStart={python} -m gas_pult connectors watch
{env}WorkingDirectory=%h
# программа входа ждёт «Разрешить» владельца до часа (relogin.HOLD) — не убивать её вместе со службой
KillMode=process
Nice=10
TimeoutStartSec=900
"""
    timer = f"""[Unit]
Description=gas-pult — проверка входа коннекторов раз в 30 минут

[Timer]
OnBootSec=10min
OnUnitActiveSec=30min
RandomizedDelaySec=2min
Unit={UNIT}.service

[Install]
WantedBy=timers.target
"""
    return {f"{UNIT}.service": service, f"{UNIT}.timer": timer}


def install(remove: bool = False, run=None, home: Path | None = None, dry: bool = False) -> list[str]:
    """Поставить (или убрать) таймер в ``~/.config/systemd/user``. Возвращает записанные файлы; ``dry`` — только
    шаги словами, ничего не пишет и не запускает."""
    run = run or RUN
    d = Path(home or Path.home()) / ".config/systemd/user"
    timer = f"{UNIT}.timer"
    if dry:
        if remove:
            return [f"systemctl --user disable --now {timer}", *(f"удалить {d / n}" for n in units()),
                    "systemctl --user daemon-reload"]
        return [*(f"записать {d / n}" for n in units()), "systemctl --user daemon-reload",
                f"systemctl --user enable --now {timer}"]
    if remove:
        run(["systemctl", "--user", "disable", "--now", timer], capture_output=True)
        for n in units():
            (d / n).unlink(missing_ok=True)
        run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        return []
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for n, text in units().items():
        (d / n).write_text(text, encoding="utf-8")
        out.append(str(d / n))
    run(["systemctl", "--user", "daemon-reload"], check=True)
    run(["systemctl", "--user", "enable", "--now", timer], check=True)
    return out


# ---------- база паролей коннекторов ----------
def vault_paths() -> tuple[Path, Path]:
    """(база, ключ-файл): ``<данные>/connectors.kdbx`` и ``<config>/connectors.key``."""
    return config.data_dir() / "connectors.kdbx", config.config_dir() / "connectors.key"


def vault_init(run=None) -> str:
    """Создать базу с ключ-файлом без мастер-пароля (keepassxc-cli 2.7: ``db-create --set-key-file``, без ``-p``
    пароль не ставится; ключ-файла нет — keepassxc-cli создаёт его сам). База уже есть — ничего не делать."""
    db, kf = vault_paths()
    if db.exists():
        return f"база уже есть: {db} — ничего не менял"
    db.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    kf.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        r = (run or RUN)(["keepassxc-cli", "db-create", "-q", "--set-key-file", str(kf), str(db)],
                         capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise RuntimeError("keepassxc-cli не установлен") from None
    if r.returncode != 0 or not db.exists():
        raise RuntimeError(f"keepassxc-cli db-create: код {r.returncode}")
    for p in (db, kf):
        if p.exists():
            os.chmod(p, 0o600)
    return f"база создана: {db} · ключ-файл: {kf} (0600, без мастер-пароля)"


def vault_get(entry: str, run=None, attr: str = "password") -> str | None:
    """Пароль (или ``attr="username"``) записи ``entry`` (например «claude/notion»). Нет базы, записи или
    keepassxc-cli — None. Значение не логируется и не попадает в события: только возвращается вызывающему."""
    if attr not in ("password", "username"):
        return None
    db, kf = vault_paths()
    if not (db.exists() and kf.exists()) or not entry:
        return None
    try:
        r = (run or RUN)(["keepassxc-cli", "show", "-q", "-s", "-a", attr, "--no-password", "-k", str(kf),
                          str(db), entry], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    val = (r.stdout or "").rstrip("\n")
    return val or None
