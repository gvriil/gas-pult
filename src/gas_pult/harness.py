"""Провайдер сессий: пульт ведёт окна любого агента (harness), не только Claude Code (R13, аудит 15.11).

Решение владельца 15.11: «да, Pi основной» — пульт должен видеть и вести сессии Pi и OpenCode так же, как Claude Code.
Всё, что зависит от программы агента, — за этим интерфейсом:

- ``matches(argv)`` — процесс этого агента в окне tmux;
- ``live_sid(pid)`` — какую сессию ведёт работающий процесс;
- ``journal(path, sid)`` — файл журнала сессии; ``history`` / ``preview`` / ``last_model`` / ``last_answer`` /
  ``revision`` — лента и строка о сессии из журнала;
- ``new_args(sid)`` / ``resume_args(sid)`` — аргументы запуска: новая сессия со своим id и «Продолжить».

Адаптер ``claude`` — текущее поведение без изменений: он только вызывает ``transcripts`` и ``tmux``. Окно агента
получает поле ``harness`` (имя адаптера; ``""`` — агента нет). Адаптеры Pi и OpenCode — следующими шагами.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import tomllib
from pathlib import Path

from gas_pult import (
    agent_dbs,
    agent_memory,
    agy_journal,
    codex_journal,
    deliveries,
    guest_agents,
    humanize,
    pi_journal,
    transcripts,
)


class Harness:
    """Агент в окне tmux. Методы по умолчанию — «ничего не знаю»: окно видно, ленты нет."""

    name = ""
    title = ""

    def matches(self, argv: list[str]) -> bool:
        return False

    def live_sid(self, pid) -> str:
        return ""

    def journal(self, path: str, home: Path | None = None, sid: str = "") -> Path | None:
        """Журнал разговора ``sid``. Без ``sid`` у агентов, кроме Claude Code, — None: у нового окна разговора ещё нет,
        а «самый свежий в папке» — чужой чат (дубли чатов, жучок 2026-12-14-211623-c1343c)."""
        return None

    def latest(self, path: str, home: Path | None = None):
        """Журнал самого свежего разговора папки — только там, где это осознанный выбор, а не «журнал окна»."""
        return None

    def sid_of(self, f) -> str:
        """id разговора по его журналу."""
        return getattr(f, "sid", "") or f.stem

    def started(self, path: str, since: float, home: Path | None = None) -> list[tuple[str, float]]:
        """Разговоры папки, начатые не раньше ``since``: [(sid, когда)] — для ``bind`` там, где процесс свой разговор
        не называет (OpenCode, Hermes; Antigravity в пространстве — чужой пользователь, ``/proc`` его не открывает).
        ``home`` — папка Claude того, чьё окно (журнал Antigravity лежит рядом)."""
        return []

    def first_user(self, path: str, sid: str, home: Path | None = None) -> str:
        """Первое сообщение человека в разговоре — по нему ``bind`` узнаёт, чьё это окно."""
        items = self.history(path, 10**6, home=home, sid=sid)[0]
        return next((m["text"] for m in items if m.get("role") == "user"), "")

    def history(self, path: str, limit: int = 30, before: int | None = None, home: Path | None = None,
                sid: str = "", file: Path | None = None) -> tuple[list[dict], bool]:
        return [], False

    def preview(self, path: str, home: Path | None = None, sid: str = "") -> str:
        return ""

    def last_model(self, path: str, home: Path | None = None, sid: str = "") -> str:
        return ""

    def last_answer(self, path: str, home: Path | None = None, sid: str = "") -> str:
        return ""

    def revision(self, path: str, home: Path | None = None, sid: str = "") -> str:
        return ""

    # Окна без экрана Claude Code (Pi, OpenCode, Hermes): статус хода, расход и ответы — из своего журнала
    def status(self, f) -> dict:
        return {"phase": "idle"}

    def usage(self, f) -> dict:
        return {"provider": "", "model": "", "used": None}

    def answers_at(self, f) -> list:
        return []

    def new_args(self, sid: str) -> str:
        return ""

    def resume_args(self, sid: str) -> str:
        return ""

    ASKS = False                                      # бывают вопросы на экране, которые «съедят» вставку пульта
    BOX_SURE = False                                  # поле ввода читаем целиком: по нему видно, ушёл ли текст
    READY_WAIT = 45                                   # с: сколько ждать поле ввода после запуска программы

    def input_box(self, lines: list[str]) -> str | None:
        """Что сейчас в поле ввода на экране (``lines`` — без пустых строк): "" — поле пустое; None — поля нет
        (программа ещё запускается, на экране вопрос или меню). Вставлять текст можно только в поле."""
        return None

    def is_ready(self, lines: list[str]) -> bool:
        return self.input_box(lines) is not None

    def dismiss(self, lines: list[str]) -> list[str]:
        """Клавиши, чтобы закрыть известный вопрос программы: он занял поле ввода и ничего не решает. Нет — пусто."""
        return []

    def blocked(self, screen: str) -> str:
        """На экране вопрос агента, который «съест» вставку пульта, — причина для человека; иначе ""."""
        return ""

    def waiting(self, screen: str) -> bool:
        """Ждут человека: на экране вопрос, меню или просьба разрешить. По нему — «ждёт ответа» в списке чатов, в строке
        статуса и уведомление; «можно ли вставить текст» решают ``input_box`` и ``blocked``."""
        return bool(humanize.DIALOG.search(screen))


class ClaudeCode(Harness):
    """Claude Code: журналы ``~/.claude/projects/<папка>/<id>.jsonl``, сессия процесса — ``sessions/<pid>.json``."""

    name = "claude"
    title = "Claude Code"
    PROMPT = re.compile(r"^\s*❯(?!\s*\d\.)", re.M)      # строка ввода; «❯ 1. …» — пункт вопроса

    def input_box(self, lines):
        from gas_pult.tmux import prompt_draft
        return prompt_draft(lines) if self.PROMPT.search("\n".join(lines)) else None

    def matches(self, argv):
        from gas_pult.tmux import is_claude
        return is_claude(argv)

    def live_sid(self, pid):
        from gas_pult.tmux import live_sid
        return live_sid(pid)

    def journal(self, path, home=None, sid=""):
        return transcripts.current(path, home, sid)

    def history(self, path, limit=30, before=None, home=None, sid="", file=None):
        return transcripts.history(path, limit, before, home=home, sid=sid, file=file)

    def preview(self, path, home=None, sid=""):
        return transcripts.preview(path, home=home, sid=sid)

    def last_model(self, path, home=None, sid=""):
        return transcripts.last_model(path, home=home, sid=sid)

    def last_answer(self, path, home=None, sid=""):
        return transcripts.last_answer(path, home, sid)

    def revision(self, path, home=None, sid=""):
        return transcripts.revision(path, home, sid)

    def new_args(self, sid):
        sid = transcripts.valid_sid(sid)
        return f" --session-id {sid}" if sid else ""

    def resume_args(self, sid):
        return transcripts.resume_args(sid)


class Pi(Harness):
    """Pi (основной запасной агент): процесс ``pi`` (node …/pi-coding-agent/…/cli.js), журналы
    ``~/.pi/agent/sessions/--<путь>--/*_<id>.jsonl``. Пульт запускает Pi с ``--session-id <id>``: Pi открывает эту
    сессию или создаёт её — один и тот же аргумент для нового окна и для «Продолжить»."""

    name = "pi"
    title = "Pi"
    # поле — между двумя чертами, под ним папка и строка «0.0%/1.0M (auto) (поставщик) модель» (проверено на 1.9)
    BOX = re.compile(r"^─{20,}\n((?:(?!─{20})[^\n]*\n)*?)─{20,}\n(?:[^\n]*\n){0,2}?[^\n]*(?:\d|\?)%/", re.M)

    def input_box(self, lines):
        found = self.BOX.findall("\n".join(lines) + "\n")
        return found[-1].strip() if found else None

    def __init__(self, root: Path | None = None):
        self.root = root

    def matches(self, argv):
        return any(os.path.basename(a) == "pi" or "/pi-coding-agent/" in a for a in argv[:2])

    # Модель окна Pi по умолчанию — DeepSeek V4 Pro (решение владельца 15.11: «Pi основной»); ключи — в ~/.pi (штаб)
    MODEL = os.environ.get("GAS_PULT_PI_MODEL", "deepseek/deepseek-v4-pro")
    COUNTRY_AS = "deepseek"                       # правила стран — как у поставщика модели (models.allowed)

    def binary(self) -> str:
        for p in (os.environ.get("GAS_PULT_PI", ""), shutil.which("pi") or "",
                  str(Path.home() / ".local/share/pi/node_modules/.bin/pi")):
            if p and os.access(p, os.X_OK):
                return p
        return ""

    def launch(self, sid: str, resume: bool = False, path: str = "") -> str:
        """Команда окна: id сессии — в окружении (Pi меняет имя процесса — аргументов в /proc не видно) и в
        ``--session-id`` (Pi открывает эту сессию или создаёт её: новое окно и «Продолжить» — одной командой).
        ``path`` — папка окна: к добавке правил — автопамять её проекта (``agent_memory``)."""
        b = self.binary()
        if not b:
            raise ValueError("Pi на сервере не установлен")
        sid = pi_journal.valid_sid(sid)
        provider, _, model = self.MODEL.partition("/")
        cmd = f"env GAS_PULT_SID={sid} {shlex.quote(b)}" if sid else shlex.quote(b)
        cmd += f" --provider {shlex.quote(provider)} --model {shlex.quote(model)}" if model else ""
        ov = self.overlay()
        base = ov.read_text(encoding="utf-8") if ov.is_file() else ""
        mem = agent_memory.overlay(path, base) if path else None      # правила + память проекта — одним файлом
        if mem or ov.is_file():                       # оверлей правил к системному промпту (gas-pult pi overlay)
            cmd += f" --append-system-prompt {shlex.quote(str(mem or ov))}"
        return cmd + (self.resume_args(sid) if resume else self.new_args(sid))

    @staticmethod
    def overlay() -> Path:
        """Добавка к системному промпту окон Pi: свод главных правил и оверлей модели (собирает ``gas-pult pi
        overlay``). Владелец 15.11 о Pi: «решает за меня, долгие циклы инструментов» — правила короче и строже."""
        from gas_pult.config import config_dir
        return config_dir() / "pi" / "append.md"

    def live_sid(self, pid):
        """Сессия процесса Pi: ``GAS_PULT_SID`` из окружения (окна пульта), иначе ``--session-id`` в аргументах."""
        try:
            env = Path(f"/proc/{int(pid)}/environ").read_bytes().decode(errors="replace").split("\0")
            sid = next((x.split("=", 1)[1] for x in env if x.startswith("GAS_PULT_SID=")), "")
            if sid := pi_journal.valid_sid(sid):
                return sid
            argv = Path(f"/proc/{int(pid)}/cmdline").read_bytes().decode(errors="replace").split("\0")
        except (OSError, ValueError):
            return ""
        return pi_journal.session_arg(argv)

    def journal(self, path, home=None, sid=""):
        if not pi_journal.valid_sid(sid):
            return None
        return pi_journal.current(path, self.root, sid)        # ``home`` — папка Claude Code, у Pi своя

    def latest(self, path, home=None):
        return pi_journal.current(path, self.root)

    def sid_of(self, f):
        return f.stem.split("_", 1)[-1]                       # <время>_<id>.jsonl

    def history(self, path, limit=30, before=None, home=None, sid="", file=None):
        return pi_journal.history(file or self.journal(path, home, sid), limit, before)

    def preview(self, path, home=None, sid=""):
        f = self.journal(path, home, sid)
        items = pi_journal.parse(f)[0] if f else []
        return transcripts._line(transcripts.shown(items[-1]["text"])) if items else ""

    def last_model(self, path, home=None, sid=""):
        f = self.journal(path, home, sid)
        return pi_journal.parse(f)[1] if f else ""

    def last_answer(self, path, home=None, sid=""):
        f = self.journal(path, home, sid)
        items = pi_journal.parse(f)[0] if f else []
        return next((x["text"] for x in reversed(items) if x["role"] == "assistant"), "")

    def revision(self, path, home=None, sid=""):
        f = self.journal(path, home, sid)
        if not f:
            return ""
        st = f.stat()
        return f"{f.stem[-8:]}-{st.st_size}-{st.st_mtime_ns}"

    def status(self, f):
        return pi_journal.status(f)

    def usage(self, f):
        return pi_journal.usage(f)

    def answers_at(self, f):
        return pi_journal.answers_at(f) if f else []

    def new_args(self, sid):
        sid = pi_journal.valid_sid(sid)
        return f" --session-id {sid}" if sid else ""

    def resume_args(self, sid):
        sid = pi_journal.valid_sid(sid)
        return f" --session-id {sid}" if sid else ""          # без id не «--continue»: это был бы чужой разговор


class _DbAgent(Harness):
    """Агент с журналом в SQLite (OpenCode, Hermes): id сессии программа создаёт сама — журнал окна — сессия с этим
    id; id окну даёт ``bind`` (разговор, начатый после запуска окна и не занятый другим). Модель и ключи — из настроек
    самой программы (``~/.config/opencode``, ``~/.hermes``), пульт их не меняет."""

    BIN = ""
    store: agent_dbs.OpenCodeDB | agent_dbs.HermesDB

    def binary(self) -> str:
        for p in (os.environ.get(f"GAS_PULT_{self.name.upper()}", ""), shutil.which(self.BIN) or "",
                  str(Path.home() / ".local/bin" / self.BIN)):
            if p and os.access(p, os.X_OK):
                return p
        return ""

    def matches(self, argv):
        return any(os.path.basename(a) == self.BIN for a in argv[:2])

    def journal(self, path, home=None, sid=""):
        return self.store.ref(path, sid) if agent_dbs.valid_sid(sid) else None

    def latest(self, path, home=None):
        return self.store.ref(path)

    def started(self, path, since, home=None):
        return self.store.started(path, since)

    def _rows(self, path, sid="", ref=None):
        ref = ref or self.journal(path, sid=sid)
        return self.store.rows(ref) if ref else []

    def history(self, path, limit=30, before=None, home=None, sid="", file=None):
        items = agent_dbs.items(self._rows(path, sid, file))
        end = len(items) if before is None else max(0, min(before, len(items)))
        start = max(0, end - limit)
        return [{**it, "i": n} for n, it in enumerate(items[start:end], start)], start > 0

    def preview(self, path, home=None, sid=""):
        items = agent_dbs.items(self._rows(path, sid))
        return transcripts._line(transcripts.shown(items[-1]["text"])) if items else ""

    def last_model(self, path, home=None, sid=""):
        return agent_dbs.last_model(self._rows(path, sid))

    def last_answer(self, path, home=None, sid=""):
        items = agent_dbs.items(self._rows(path, sid))
        return next((x["text"] for x in reversed(items) if x["role"] == "assistant"), "")

    def revision(self, path, home=None, sid=""):
        ref = self.journal(path, sid=sid)
        return self.store.revision(ref) if ref else ""

    def status(self, f):
        return agent_dbs.status(self.store.rows(f)) if f else {"phase": "idle"}

    def usage(self, f):
        model = agent_dbs.last_model(self.store.rows(f)) if f else ""
        provider, _, name = model.partition("/")
        return {"provider": provider if name else "", "model": name or provider, "used": None}

    def answers_at(self, f):
        return agent_dbs.answers_at(self.store.rows(f)) if f else []

    def live_sid(self, pid):
        return ""                                     # id видно только в журнале — по папке окна

    def memory_env(self, f: Path) -> str:
        return ""

    def launch(self, sid: str, resume: bool = False, path: str = "") -> str:
        b = self.binary()
        if not b:
            raise ValueError(f"{self.title} на сервере не установлен")
        mem = agent_memory.overlay(path) if path else None             # автопамять проекта папки окна
        env = self.memory_env(mem) if mem else ""
        args = self.resume_args(sid) if resume else self.new_args(sid)
        return (f"env {env} " if env else "") + shlex.quote(b) + args

    def new_args(self, sid):
        return ""


class OpenCode(_DbAgent):
    """OpenCode: ``opencode`` в папке окна; «Продолжить» — ``-s <id>`` (нет id — новый разговор)."""
    name, title, BIN = "opencode", "OpenCode", "opencode"
    COUNTRY_AS = "openrouter"
    DIALOG = re.compile(r"Permission required|enter\s+confirm|esc\s+dismiss", re.I)

    def input_box(self, lines):
        """Поле — строки «┃ …» над нижней кромкой «╹▀▀▀» (проверено на 1.19)."""
        end = next((i for i in range(len(lines) - 1, -1, -1) if "╹▀▀▀" in lines[i]), None)
        if end is None or self.DIALOG.search("\n".join(lines[-15:])):
            return None
        text = []
        for line in reversed(lines[:end]):
            body = line.strip()
            if not body.startswith("┃"):
                break
            body = body[1:].strip()
            if body and not body.startswith(("Build", "Plan", "Ask anything")):
                text.append(body)
        return "\n".join(reversed(text))

    def __init__(self, db: Path | None = None):
        self.store = agent_dbs.OpenCodeDB(db)

    # Свод правил для моделей слабее Opus — harness/profiles/_core-short.md (штаб); идёт после памяти
    PROFILE = Path.home() / "projects/portfolio-hq/harness/profiles/_core-short.md"

    def memory_env(self, f):
        import json
        ins = [str(f)] + ([str(self.PROFILE)] if self.PROFILE.is_file() else [])
        return "OPENCODE_CONFIG_CONTENT=" + shlex.quote(json.dumps({"instructions": ins}))

    def resume_args(self, sid):
        sid = agent_dbs.valid_sid(sid)
        return f" -s {shlex.quote(sid)}" if sid else ""


class Hermes(_DbAgent):
    """Hermes: ``hermes`` в папке окна (постоянный дом ``~/.hermes``: правила, скиллы, MCP — штаб, mcp-install.sh);
    «Продолжить» — ``--resume <id>`` (нет id — новый разговор)."""
    name, title, BIN = "hermes", "Hermes", "hermes"
    COUNTRY_AS = "openrouter"
    PROMPT = re.compile(r"^\s*(?:\S{1,3}\s)?❯(?!\s*\d\.)\s?(.*)$")
    DIALOG = re.compile(r"ENTER/SPACE select|↑↓ navigate|ESC cancel", re.I)    # вопрос первого запуска и меню

    def input_box(self, lines):
        if self.DIALOG.search("\n".join(lines[-15:])):
            return None
        return next((m.group(1).strip() for line in reversed(lines[-8:]) if (m := self.PROMPT.match(line))), None)

    def __init__(self, db: Path | None = None):
        self.store = agent_dbs.HermesDB(db)

    def memory_env(self, f):
        return "GAS_PULT_MEMORY_FILE=" + shlex.quote(str(f))     # обёртка hermes (штаб) дописывает к оверлею

    def resume_args(self, sid):
        sid = agent_dbs.valid_sid(sid)
        return f" --resume {shlex.quote(sid)}" if sid else ""


class Codex(Harness):
    """Codex (OpenAI, codex-cli; владелец 30.11 — участник работы пульта): ``codex`` в папке окна, вход — по подписке
    ChatGPT самого владельца (пульт файл входа не читает). Журнал — ``~/.codex/sessions/…/rollout-*.jsonl``
    (``codex_journal``); id сессии программа создаёт сама — журнал окна: открытый процессом (``live_sid``) или по метке
    окна. «Продолжить» — ``codex resume <id>``. Только владельцу: подписка личная (``OWNER_ONLY``)."""

    name, title, BIN = "codex", "Codex", "codex"
    COUNTRY_AS = "openai"
    OWNER_ONLY = True

    def __init__(self, base: Path | None = None):
        self.base = base

    def binary(self) -> str:
        for p in (os.environ.get("GAS_PULT_CODEX", ""), shutil.which(self.BIN) or "",
                  str(Path.home() / ".local/bin" / self.BIN)):
            if p and os.access(p, os.X_OK):
                return p
        return ""

    def matches(self, argv):
        return any(os.path.basename(a) == self.BIN for a in argv[:2])

    def _base(self, home=None):
        """Где журналы: свой ``base`` (тесты), иначе CODEX_HOME пространства рядом с ``config/claude`` (``home`` окна
        пространства — его ``config/claude``), иначе ``~/.codex`` владельца."""
        if self.base:
            return self.base
        if home and (b := Path(home).parent / "codex" / "sessions").is_dir() and Path(home).name == "claude":
            return b
        return None

    def journal(self, path, home=None, sid=""):
        return codex_journal.current(path, self._base(home), sid) if codex_journal.valid_sid(sid) else None

    def latest(self, path, home=None):
        return codex_journal.current(path, self._base(home))

    def sid_of(self, f):
        return codex_journal.meta(f).get("id", "")

    def history(self, path, limit=30, before=None, home=None, sid="", file=None):
        return codex_journal.history(file or self.journal(path, home, sid), limit, before)

    def _items(self, path, sid="", home=None):
        f = self.journal(path, home, sid)
        return codex_journal.parse(f) if f else ([], "")

    def preview(self, path, home=None, sid=""):
        items = self._items(path, sid, home)[0]
        return transcripts._line(transcripts.shown(items[-1]["text"])) if items else ""

    def last_model(self, path, home=None, sid=""):
        return self._items(path, sid, home)[1]

    def last_answer(self, path, home=None, sid=""):
        return next((x["text"] for x in reversed(self._items(path, sid, home)[0]) if x["role"] == "assistant"), "")

    def revision(self, path, home=None, sid=""):
        f = self.journal(path, home, sid)
        if not f:
            return ""
        st = f.stat()
        return f"{f.stem[-8:]}-{st.st_size}-{st.st_mtime_ns}"

    def status(self, f):
        return codex_journal.status(f)

    def usage(self, f):
        model = codex_journal.parse(f)[1] if f else ""
        return {"provider": "openai" if model else "", "model": model, "used": None}

    def answers_at(self, f):
        return codex_journal.answers_at(f)

    def live_sid(self, pid):
        return codex_journal.live_sid(pid)            # журнал, открытый процессом (GAS-79): не «свежий в папке»

    ASKS = True

    def blocked(self, screen):
        return codex_journal.blocked(screen)

    def waiting(self, screen):
        return codex_journal.screen_kind(screen) in ("approval", "update", "trust") or super().waiting(screen)

    BOX_SURE = True
    COMPOSER = re.compile(r"^›(?!\s*\d{1,2}\.)\s?(.*)$")          # «› 1. Yes…» — пункт вопроса, не поле
    FOOTER = re.compile(r"^\s+\S.* · [~/]|\? for shortcuts|f2 to view|/status$")        # модель · папка; подсказки
    BOX_MAX = 40                                                  # строк экрана: длинный текст поля — целиком
    DIALOG = re.compile(r"to confirm|enter continue|esc to go back", re.I)

    def input_box(self, lines):
        """Текст поля — целиком. Раньше брали первую строку: в сообщении по ссылке её занимает пометка агенту, и пульт
        не видел, что Enter потерялся, а от черновика в несколько строк при смене модели оставалась одна (17.12)."""
        if self.blocked("\n".join(lines[-30:])) or self.DIALOG.search("\n".join(lines[-6:])):
            return None
        for i in range(len(lines) - 1, max(-1, len(lines) - self.BOX_MAX), -1):
            if not (m := self.COMPOSER.match(lines[i])):
                continue
            body, more = m.group(1).strip(), lines[i + 1:]
            if body == "Ask Codex to do anything":
                return ""
            if body.startswith("/"):                     # под командой — список подсказок, а не её текст
                return body
            for _ in range(2):                           # под полем — одна-две строки состояния
                if more and self.FOOTER.search(more[-1]):
                    more = more[:-1]
            if all(x.startswith("  ") for x in more):
                return "\n".join([body, *(x.strip() for x in more)])
            return None                                  # прошлое сообщение: под ним — ответ агента, поля не видно
        return None

    # Без вопроса «Update available» при запуске: Enter вставки пульта в нём запускал npm install -g и выход Codex
    # (воспроизведено 08.12, GAS-79). Обновляет Codex владелец, а не сообщение в чат.
    NO_UPDATE_ASK = " -c check_for_update_on_startup=false"
    # Без вопроса «Approaching rate limits — Switch to …?»: он закрывает поле ввода, и сообщение не доходит, а «1» молча
    # сменила бы модель (стенд 17.12, 0.167). Настройка самого Codex; остаток лимита он по-прежнему пишет строкой.
    NO_NUDGE = " -c notice.hide_rate_limit_model_nudge=true"
    NUDGE = re.compile(r"Approaching rate limits\s.*Keep current model.*esc back\s*$", re.S)

    def dismiss(self, lines):
        """Тот же вопрос в окне, открытом раньше: Esc закрывает его, модель остаётся прежней."""
        tail = [x for x in lines if x.strip()][-12:]
        return ["Escape"] if self.NUDGE.search("\n".join(tail)) else []

    MEMORY = ("Память проекта — решения и привычки человека, с которым ты работаешь, — в файле {f}. Прочитай её перед "
              "первым ответом в этом чате и учитывай. Не спрашивай о том, что там уже есть.")

    def knowledge(self, path: str, guest_home: Path | None = None) -> str:
        """Знания проекта — ключами запуска (17.12). Codex читает ``AGENTS.md``, а правила проектов лежат чаще в
        ``CLAUDE.md``; автопамять проекта он не видит вовсе — называем файл (``agent_memory``): в команде только путь,
        текста памяти в списке процессов нет. Своё из ``config.toml`` не перебиваем. Гостю — правила, но не память."""
        try:
            home = guest_home or os.environ.get("CODEX_HOME") or Path.home() / ".codex"       # откуда он и запустится
            own = tomllib.loads((Path(home) / "config.toml").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            own = {}
        keys = [] if "project_doc_fallback_filenames" in own else ['project_doc_fallback_filenames=["CLAUDE.md"]']
        if path and not guest_home and "developer_instructions" not in own and (mem := agent_memory.overlay(path)):
            keys.append("developer_instructions=" + json.dumps(self.MEMORY.format(f=mem), ensure_ascii=False))
        return "".join(f" -c {shlex.quote(k)}" for k in keys)

    # Запросы «разрешить?» проверяет сам Codex (``approvals_reviewer``, то же, что ключ ``--approve-for-me``):
    # безопасное выполняет, опасному отказывает с причиной, и агент идёт дальше или спрашивает человека словами в чате.
    # Проверено 17.12 на 0.167: сеть — разрешил; скрипт из сети с отправкой файла — отказал; вопроса в окне нет.
    AUTO = " -c " + shlex.quote('approvals_reviewer="auto_review"')
    # Сжатие разговора на 250 тыс. токенов (владелец 28.12) — ключом: так порог есть и у гостей, и в пространствах
    COMPACT = " -c model_auto_compact_token_limit=250000"

    def launch(self, sid: str, resume: bool = False, path: str = "", guest_home: Path | None = None,
               auto: str = "", model: str = "", effort: str = "", binary: str = "") -> str:
        """``auto`` — окно владельца (``guest_agents.kw``): запросы проверяет сам Codex; без него решает человек.
        Модель и усилие — всегда явно (``-m``, ``model_reasoning_effort``): выбор человека или первая из каталога.
        ``binary`` — общая копия программы для пространств (``space_codex``): папки владельца пространство не видит."""
        b = binary or self.binary()
        if not b:
            raise ValueError("Codex на сервере не установлен")
        flags = self.NO_UPDATE_ASK + " -a on-request -s workspace-write" + self.NO_NUDGE + self.COMPACT
        flags += self.knowledge(path, guest_home)
        flags += self.AUTO if auto else ""
        home = guest_home if guest_home and (Path(guest_home) / "models_cache.json").is_file() else None
        m, e = codex_journal.choose(model, effort, home)
        if m:
            flags += f" -m {shlex.quote(m)}" + (" -c " + shlex.quote(f'model_reasoning_effort="{e}"') if e else "")
        env = ""
        if guest_home:                                  # окно гостя (guest_agents.py)
            env = f"env CODEX_HOME={shlex.quote(str(guest_home))} "
            flags += "".join(f" -c features.{x}=false" for x in guest_agents.CODEX_OFF)
        return env + shlex.quote(b) + flags + (self.resume_args(sid) if resume else self.new_args(sid))

    def new_args(self, sid):
        return ""

    def resume_args(self, sid):
        sid = codex_journal.valid_sid(sid)
        return f" resume {sid}" if sid else ""                # без id не «--last»: это был бы чужой разговор


class Antigravity(Harness):
    """Google Antigravity CLI (``agy``): исполнитель задач в окне tmux (не поставщик API моделей). У каждого
    пользователя пульта — свой вход: владелец — ``~/.gemini``, участник — ``<data>/people/<uid>/agy`` через ``HOME``.
    По правилу владельца «Данные Google — только моделям, которые на них не учатся» агенту — только открытые данные
    (PUBLIC): MCP Диска, почты и календаря не переносятся (``agy_journal.mcp_plan``); исключение — переключатель
    владельца «полный доступ» (``agy_full``, только его окна). Журнал —
    ``conversation_summaries.db`` + ``brain/<id>/.system_generated/logs/transcript.jsonl``. «Продолжить» — ``agy
    --conversation <id>``; id — у самого процесса (``live_sid``) или из метки окна (``--continue`` не годится: возьмёт
    последний разговор вообще, а не этого окна).
    Людям по фокус-ссылке не даём (``NO_GUEST``): у них нет своего входа, окно пошло бы под аккаунтом владельца."""

    name, title, BIN = "antigravity", agy_journal.TITLE, "agy"
    COUNTRY_AS = "openrouter"
    PER_USER = True                  # свой вход и своя папка HOME у каждого человека
    NO_GUEST = True                  # фокус-ссылка — аккаунт владельца: Antigravity по ссылке не открываем
    NOTE = "только открытые данные (PUBLIC) · свой вход Google"
    READY_WAIT = 60                  # вход и keyring при запуске: 5–10 с, на занятом сервере дольше
    BOX_SURE = True
    # поле — «> …» между двумя чертами; пока идёт вход («Signing in…») и в диалогах разрешения его нет
    DIALOG = re.compile(r"↑/↓ Navigate|Waiting for authentication", re.I)

    def waiting(self, screen):
        return humanize.agy_waits(screen) or super().waiting(screen)

    def input_box(self, lines):
        if (mine := humanize.agy_typing(lines)) is not None:         # «Your answer:» — свой ответ на вопрос агента
            return mine
        if self.DIALOG.search("\n".join(lines[-15:])):
            return None
        # Нижнюю черту поля только смотрим: над прошлым сообщением человека такая же черта с «> …», и если её «съесть»,
        # полем оказывался кусок переписки от этого сообщения до настоящего поля (17.12).
        found = re.findall(r"^─{10,}[^\n]*\n>[ ]?((?:(?!─{10})[^\n]*\n)*?)(?=─{10,})", "\n".join(lines) + "\n",
                           re.M)
        if not found:
            return None
        body = found[-1].strip()
        return "" if "shift+tab to cycle" in body else body          # подсказка в пустом поле

    def __init__(self, base: Path | None = None):
        self.base = base

    def binary(self) -> str:
        return agy_journal.find_binary()

    def matches(self, argv):
        return any(os.path.basename(a) == self.BIN for a in argv[:2])

    def journal(self, path, home=None, sid=""):
        return agy_journal.current(path, home or self.base, sid) if agy_journal.valid_sid(sid) else None

    def latest(self, path, home=None):
        return agy_journal.current(path, home or self.base)

    def sid_of(self, f):
        return agy_journal.conversation_id(f)

    def history(self, path, limit=30, before=None, home=None, sid="", file=None):
        return agy_journal.history(file or self.journal(path, home, sid), limit, before)

    def _items(self, path, home=None, sid=""):
        f = self.journal(path, home, sid)
        return agy_journal.parse(f) if f else ([], "")

    def preview(self, path, home=None, sid=""):
        items = self._items(path, home, sid)[0]
        return transcripts._line(transcripts.shown(items[-1]["text"])) if items else ""

    def last_model(self, path, home=None, sid=""):
        return self._items(path, home, sid)[1]

    def last_answer(self, path, home=None, sid=""):
        return next((x["text"] for x in reversed(self._items(path, home, sid)[0]) if x["role"] == "assistant"), "")

    def revision(self, path, home=None, sid=""):
        f = self.journal(path, home, sid)
        if not f:
            return ""
        st = f.stat()
        return f"{agy_journal.conversation_id(f)[:8] or f.stem[-8:]}-{st.st_size}-{st.st_mtime_ns}"

    def status(self, f):
        return agy_journal.status(f)

    def usage(self, f):
        model = agy_journal.parse(f)[1] if f else ""
        return {"provider": "google" if model else "", "model": model, "used": None}

    def answers_at(self, f):
        return agy_journal.answers_at(f) if f else []

    def live_sid(self, pid):
        return agy_journal.live_sid(pid)                     # замок разговора, открытый процессом, иначе аргументы

    def started(self, path, since, home=None):
        return agy_journal.started(path, since, home)        # окно пространства: ``/proc`` чужого пользователя закрыт

    def launch(self, sid: str = "", resume: bool = False, path: str = "", home: Path | None = None,
               model: str = "", effort: str = "", mcp: bool = False, full: bool = False,
               guest_home: Path | None = None, auto: str = "") -> str:
        """Команда окна. ``home`` — папка Claude участника (вход ``agy`` — рядом, ``HOME``); ``model`` / ``effort`` —
        выбор человека (``agy_journal.prefs``); ``mcp`` — перенести проверенные MCP без Google (по умолчанию нет);
        ``full`` — «полный доступ» владельца (все его MCP, включая Google, без секретов; можно функцией «включён ли
        сейчас», её спросят под замком файла настроек): только для окна владельца, у участника (``home`` задан)
        игнорируется. Доверие к папке — ``--settings`` на этот запуск, ``settings.json``
        человека не меняем. ``auto`` — окном управляет владелец: переменные хука пульта (``approve_hook``), безопасное —
        без вопроса."""
        b = self.binary()
        if not b:
            raise ValueError("Antigravity на сервере не установлен")
        if guest_home:          # окно гостя: своя HOME с входом владельца и гостевыми подключениями (guest_agents.py)
            ah = guest_home
        else:
            ah = agy_journal.agy_home(home, create=True) if home else None
            agy_journal.sync_mcp(home, ah, path, enabled=mcp, full=False if home else full)
        if auto:
            with contextlib.suppress(OSError):                  # не записался — программа спрашивает, как раньше
                agy_journal.sync_hook()
        env = " ".join(x for x in (f"HOME={shlex.quote(str(ah))}" if ah else "", auto) if x)
        cmd = (f"env {env} " if env else "") + shlex.quote(b)
        if m := agy_journal.valid_model(model):
            cmd += f" --model {shlex.quote(m)}"
        if e := agy_journal.valid_effort(effort):
            cmd += f" --effort {e}"
        if path:
            cmd += f" --settings {shlex.quote(agy_journal.trust_settings(path))}"
        return cmd + (self.resume_args(sid) if resume else self.new_args(sid))   # без id — новый разговор

    def new_args(self, sid):
        return ""

    def resume_args(self, sid):
        sid = agy_journal.valid_sid(sid)
        return f" --conversation {sid}" if sid else ""


HARNESSES: dict[str, Harness] = {
    h.name: h for h in (ClaudeCode(), Pi(), OpenCode(), Hermes(), Codex(), Antigravity())
}
JOURNAL_ONLY = ("pi", "opencode", "hermes", "codex", "antigravity")  # статус и ответы — из журнала агента
DEFAULT = "claude"


BORN_SLACK = 2.0             # с: время запуска процесса из /proc известно с точностью до секунды


def bind(w: dict, wins: list[dict], sends=None) -> str:
    """id разговора для окна без метки, чей процесс разговор не называет (OpenCode, Hermes). Чужой не берём никогда:
    только разговор папки, начатый после запуска окна (``born``) и не занятый другим окном. ``sends`` — недавние
    доставки пульта (``deliveries.Log.recent``): первое сообщение разговора совпало с отправленным в окно — это оно.
    Без совпадения, если рядом есть другое пустое окно, открытое раньше разговора, — не угадываем. Нет — ""."""
    h = of(w)
    born = float(w.get("born") or 0)
    if not born or not w.get("path"):
        return ""
    taken = {str(x.get("sid") or "") for x in wins if x.get("id") != w.get("id")}
    from gas_pult import people
    home = people.home_of(w)
    cands = sorted((c for c in h.started(w["path"], born - BORN_SLACK, home) if c[0] not in taken), key=lambda c: c[1])
    if not cands:
        return ""
    real = os.path.realpath(w["path"])
    rivals = [float(x.get("born") or 0) for x in wins if x.get("id") != w.get("id") and x.get("harness") == h.name
              and not x.get("sid") and os.path.realpath(x.get("path") or "") == real]
    heads = {r["head"]: r.get("w") for r in (sends() if sends else []) if r.get("head") and r.get("res")}
    free = []
    for sid, at in cands:
        owner = heads.get(deliveries.head(h.first_user(w["path"], sid, home))) if heads else None
        if owner == w.get("id"):
            return sid
        if owner is None:
            free.append((sid, at))
    return next((sid for sid, at in free if not any(r <= at + BORN_SLACK for r in rivals)), "")


def is_agent(w: dict | None) -> bool:
    """В окне работает агент (любой harness). Окна без поля ``harness`` — по прежнему признаку ``cmd == "claude"``."""
    return bool(w) and bool(w.get("harness") or w.get("cmd") == "claude")


def detect(argv: list[str]) -> Harness | None:
    """Какой агент запущен этим процессом (argv); не агент — None."""
    return next((h for h in HARNESSES.values() if h.matches(argv)), None)


def available() -> list[dict]:
    """Агенты для нового окна (кроме Claude Code — он есть всегда): установлены на сервере."""
    out = []
    for name in JOURNAL_ONLY:
        h = HARNESSES[name]
        if h.binary():
            out.append({"id": name, "title": h.title, "model": getattr(h, "MODEL", ""),
                        **({"owner_only": True} if getattr(h, "OWNER_ONLY", False) else {}),
                        **({"no_guest": True} if getattr(h, "NO_GUEST", False) else {}),   # по фокус-ссылке — нет
                        **({"per_user": True} if getattr(h, "PER_USER", False) else {}),   # участникам — по «да»
                        **({"note": h.NOTE} if getattr(h, "NOTE", "") else {})})
    return out


UNKNOWN = Harness()           # агент, которого этот пульт не знает: окно видно, ленты нет, чужой журнал не берём
UNKNOWN.title = "Агент"


def of(w: dict | None) -> Harness:
    """Адаптер окна. Кто работает — говорит процесс (``harness``); процесса не видно — метка окна (``mark``): агент ещё
    запускается, обновляет себя или вышел, но чат по-прежнему его. Раньше метке верили только у остановленного окна, а
    остальные считали окном Claude Code: у нового чата Codex номера разговора ещё нет, и пульт брал самый свежий журнал
    Claude этой папки — чужой чат (прогон «OpenAI исчез» и проверка 17.12). Метка — подсказка, чью ленту читать; клавиши
    по ней не нажимаем: для этого у окна должен быть процесс (``is_agent``).

    Метки поставщиков (``openrouter``, ``zai``…) и окна без полей (старые ответы, тесты) — Claude Code. Имя агента не
    из списка — ``UNKNOWN``, а не Claude Code."""
    w = w or {}
    if name := w.get("harness"):
        return HARNESSES.get(name, UNKNOWN)
    return HARNESSES.get(str(w.get("mark") or "")) or HARNESSES[DEFAULT]
