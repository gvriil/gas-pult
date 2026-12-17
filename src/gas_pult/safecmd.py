"""Что агент делает без вопроса: один список безопасных команд для всех исполнителей (владелец 17.12: «единый механизм
обработки подтверждений»).

Решают три слоя, каждый — штатное средство программы, а не нажатие по снимку экрана:

- Claude Code — свой авторежим;
- Codex — своя автопроверка (``harness.Codex.launch``);
- Antigravity — свой режим ``auto``, а где его нет (нужна песочница) — хук ``approve_hook``, который спрашивает этот
  модуль.

``safe`` отвечает «да» только на то, что целиком разобрал: чтение, поиск, статусы, проверки и тесты в папке агента,
запись — внутри неё. Подстановки (``$(…)``, ``$VAR``, обратные кавычки), чужие программы, ``sudo``, отправка, удаление,
секреты — «нет»: спросит сама программа. Ошибиться в сторону вопроса можно, в сторону «да» — нельзя.

``only`` — окно тестового профиля владельца (``lab.py``): и читать без вопроса — только свою папку, состояние сервера и
поиск по записям владельца — вопросом.

Список общий с разбором запросов Codex на экране (``codex_approve``): он остаётся для случая, когда автопроверка
Codex сама отдала решение человеку.
"""

from __future__ import annotations

import fnmatch
import glob
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import unquote, urlsplit

from gas_pult import secrets_guard

READ = {"ls", "cat", "head", "tail", "wc", "grep", "stat", "du", "df", "pgrep", "which", "echo", "printf", "pwd",
        "cut", "diff", "realpath", "readlink", "basename", "dirname", "hq-find", "nl", "tac", "rev", "cmp", "comm",
        "paste", "column", "fold", "expand", "seq", "sha256sum", "sha1sum", "md5sum", "cksum", "true", "false", ":",
        "test", "[", "whoami", "id", "uname", "uptime", "free", "nproc", "type"}
PRIVATE_DIR = re.compile(r"(?i)(?:^|/)(?:\.ssh|\.config|\.codex|\.aws|\.gnupg|\.git)(?:$|/)")
SECRET_PATH = re.compile(r"(?i)(?:^|[/=:])(?:\.env[^/]*|[^/]*(?:key|token|secret|credential|password)[^/]*|"
                         r"[^/]*\.(?:kdbx|pem)|id_rsa)(?:$|/)")
LINK_AUTH = re.compile(r"(https?://)[^/\s@]+@", re.I)
# Поиск по папке (``grep -r``, ``rg``) открывает файлы сам: закрытые ищем обходом. «token» в имени исходника — не ключ
SOURCE = {".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".md", ".rst", ".html", ".css", ".scss", ".go", ".rs", ".java",
          ".kt", ".c", ".h", ".cpp", ".hpp", ".rb", ".php", ".sh", ".sql", ".svg", ".png", ".jpg", ".webp", ".woff2"}
WALK_SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".ruff_cache", ".pytest_cache"}
WALK_MAX = 20000                                # больше файлов — не обходим, спросит программа
OWNER_SEES = {"ps", "pgrep", "systemctl", "journalctl", "tmux", "gh", "hq-find"}       # состояние сервера владельца
NULL = "/dev/null"                              # «корзина»: запись туда ничего не меняет (штаб 08.12)
GLOB_MAX = 2000                                 # больше совпадений у шаблона — не проверяем, спросит программа
# переменные перед командой, которые не меняют, что запустится
ENV_OK = {"PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "PYTHONUNBUFFERED", "NO_COLOR", "FORCE_COLOR", "COLUMNS", "TZ",
          "LANG", "LC_ALL", "CI", "GAS_PULT_TEST_LOCK"}


def public_text(value: str) -> str:
    return secrets_guard.redact(LINK_AUTH.sub(r"\1[скрыто]@", value))[0]


# ---------- разбор строки оболочки ----------
@dataclass(frozen=True)
class Word:
    text: str
    glob: bool = False                          # есть ``*``, ``?`` или ``[…]`` без кавычек


OPS = ("&&", "||", "|", ";", ">>", ">", "<")
SEPARATORS = {"|", "&&", "||", ";"}


def split(command: str) -> list[Word | str] | None:
    """Слова и операторы команды; None — встретилось то, что без оболочки не вычислить. Перевод строки — как ``;``."""
    out: list[Word | str] = []
    i, n = 0, len(command)
    buf: list[str] = []
    started = globbed = False

    def flush():
        nonlocal started, globbed
        if started:
            out.append(Word("".join(buf), globbed))
        buf.clear()
        started = globbed = False

    while i < n:
        c = command[i]
        if c in " \t":
            flush()
        elif c in "\r\n":
            flush()
            if out and out[-1] not in SEPARATORS:               # после ``&&`` и ``|`` команда продолжается
                out.append(";")
        elif c == "#" and not started:
            while i < n and command[i] != "\n":
                i += 1
            continue
        elif c == "\\":
            if i + 1 >= n:
                return None
            if command[i + 1] == "\n":                          # перенос строки — не знак команды
                i += 2
                continue
            buf.append(command[i + 1])
            started = True
            i += 1
        elif c == "'":
            if (end := command.find("'", i + 1)) < 0:
                return None
            buf.append(command[i + 1:end])
            started, i = True, end
        elif c == '"':
            started = True
            i += 1
            while i < n and command[i] != '"':
                d = command[i]
                if d == "`" or (d == "$" and re.match(r"\$[\w({?!@*#$-]", command[i:i + 2])):
                    return None                                 # подстановка: что получится, заранее не видно
                if d == "\\" and command[i + 1:i + 2] in ("\\", '"', "$", "`", "\n"):
                    i += 1
                    d = "" if command[i] == "\n" else command[i]
                buf.append(d)
                i += 1
            if i >= n:
                return None
        elif (m := re.match(r"(?:&>>?|\d?>&)(?=\s*(\S*))", command[i:])) and (c in "&>" or not started):
            flush()
            if m[0].endswith(">&"):                             # ``2>&1``: поток — в поток, файла нет
                if not re.match(r"[12](?![\w./-])", m[1]):
                    return None
                i += m.end() + 1
                continue
            out.append(">")                                     # ``&> файл``
            i += m.end()
            continue
        elif (m := re.match(r"[12](>>?)", command[i:])) and not started:     # ``2> файл``: обычная запись
            out.append(m[1])
            i += m.end()
            continue
        elif op := next((x for x in OPS if command.startswith(x, i)), ""):
            flush()
            if op == "<" and command[i + 1:i + 2] in ("<", "("):
                return None                                     # ``<<EOF`` и ``<(…)`` — чужой текст как команда
            out.append(op)
            i += len(op)
            continue
        elif c in "&`(){}!" or (c == "$" and command[i + 1:i + 2] not in ("", " ", "\t", "\n")):
            return None
        else:
            buf.append(c)
            started = True
            globbed = globbed or c in "*?["
        i += 1
    flush()
    while out and out[-1] == ";":
        out.pop()
    return out


# ---------- пути ----------
@dataclass(frozen=True)
class Place:
    """Где идёт команда: ``root`` — папка агента (запись только в ней), ``cwd`` — куда зашли ``cd``, ``roots`` — корни
    проектов владельца: смотреть историю git и запускать проверки можно и в соседнем проекте. ``only`` — и читать
    только ``root``."""
    root: Path
    cwd: Path
    roots: tuple[Path, ...] = field(default=())
    only: bool = False

    def at(self, path: str) -> Path:
        return (self.cwd / Path(path).expanduser()).resolve()

    def project(self) -> Path | None:
        """Папка, где можно запускать проверки: своя или проект внутри ``roots`` (сам корень проектов — нет)."""
        if self.cwd.is_relative_to(self.root):
            return self.root
        return next((self.cwd for r in self.roots if self.cwd.is_relative_to(r) and self.cwd != r), None)


def _path_of(word: str) -> str:
    """Путь внутри слова: ``--file=путь``, ``-fпуть``, ``@путь``."""
    path = word.partition("=")[2] if word.startswith("-") and "=" in word else word
    path = path.removeprefix("@")
    if path.startswith("-") and (match := re.match(r"-[a-zA-Z]+([./~].+)", path)):
        path = match[1]
    return path


def _away(word: str, p: Place) -> bool:
    """Слово ведёт за пределы папки агента (``only``): путь, ссылка или ``..``."""
    path = _path_of(word)
    if not path or (path.startswith("-") and path != "-"):
        return False
    return path not in ("-", NULL) and not p.at(path).is_relative_to(p.root) and (
        "/" in path or path.startswith(("~", "..")) or (p.cwd / path).exists())


def _deep_secret(start: Path, hidden: bool, names: list[str]) -> bool:
    """Поиск по папке прочтёт закрытый файл (или папка слишком велика, чтобы это проверить). ``hidden`` — читает и
    скрытые, ``names`` — только такие имена."""
    if start.is_file():
        return False                                            # сам файл проверен как слово команды
    seen = 0
    for _, dirs, files in os.walk(start):
        dirs[:] = [d for d in dirs if d not in WALK_SKIP and (hidden or not d.startswith("."))]
        seen += len(files) + len(dirs)
        if seen > WALK_MAX:
            return True
        if any(PRIVATE_DIR.search("/" + d) for d in dirs):
            return True
        for f in files:
            shown = (hidden or not f.startswith(".")) and (not names or any(fnmatch.fnmatch(f, n) for n in names))
            if shown and SECRET_PATH.search(f) and Path(f).suffix.lower() not in SOURCE:
                return True
    return False


def _search(cmd: str, words: list[str], said: set[int], p: Place) -> bool:
    """``grep`` и ``rg`` по папке: закрытых файлов среди того, что они откроют, нет."""
    flags = [w for i, w in enumerate(words) if i not in said and w.startswith("-") and w != "-"]
    short = "".join(w[1:] for w in flags if not w.startswith("--"))
    if cmd == "grep" and not (set(short) & set("rR") or {"--recursive", "--dereference-recursive"} & set(flags)):
        return True
    hidden = cmd == "grep" or "--hidden" in flags or "." in short or short.count("u") > 1
    names, paths, skip = [], [], ""
    for i, w in enumerate(words):
        if skip or w.startswith(("--include=", "--glob=")):
            name, value = (skip, w) if skip else w.split("=", 1)
            if name in ("-g", "--glob", "--include") and not value.startswith("!"):
                names.append(value.rsplit("/", 1)[-1])
            skip = ""
        elif i in said:
            continue
        elif w.startswith("-") and w != "-":
            last = w if w.startswith("--") else "-" + w[-1]
            skip = last if last in GREP_VALUED else ""
        else:
            paths.append(w)
    return not any(_deep_secret(p.at(x), hidden, names) for x in paths or ["."])


def _secret(path: str, p: Place) -> bool:
    if not path:
        return False
    raw, path = path, _path_of(path)
    real = p.at(path)
    if any(PRIVATE_DIR.search(x) for x in (raw, str(real))):
        return True
    for x in (Path(raw), Path(path), real):
        relative = x.relative_to(p.root) if x.is_relative_to(p.root) else x
        if SECRET_PATH.search(str(relative)):
            return True
    return bool(re.match(r"^/proc/(?:[^/]+/)*(?:environ|mem)$", str(real)))


def _inside(path: str, p: Place, base: Path | None = None) -> bool:
    base = base or p.root
    if not path or path in {"-", "unavailable"} or "…" in path or _secret(path, p):
        return False
    dest = p.at(path)
    return dest.is_relative_to(base) and dest != base


def _expand(w: Word, p: Place) -> list[str] | None:
    """Имена, которые оболочка подставит вместо шаблона: среди них может быть секрет. Слишком много — None."""
    if not w.glob:
        return [w.text]
    pattern = str(Path(w.text).expanduser())
    found = []
    for x in glob.iglob(pattern, root_dir=p.cwd):
        found.append(x)
        if len(found) > GLOB_MAX:
            return None
    return found or None                        # совпадений нет: что сделает команда, не видно


# ---------- команды ----------
def _options(args: list[str], flags: str = "", valued: str = "") -> list[tuple[str, str]] | None:
    """Проверяет длинные и склеенные короткие флаги, отделяет значения."""
    allowed, takes = set(flags.split()), set(valued.split())
    pairs: list[tuple[str, str]] = []
    remaining = iter(args)
    for arg in remaining:
        if arg == "--":
            pairs.extend(("", a) for a in remaining)
            break
        if not arg.startswith("-") or arg == "-":
            pairs.append(("", arg))
            continue
        name, eq, value = arg.partition("=")
        if arg.startswith("--"):
            if name in takes and (value := value if eq else next(remaining, "")):
                pairs.append((name, value))
            elif name in allowed and not eq:
                pairs.append((name, ""))
            else:
                return None
            continue
        for i, char in enumerate(arg[1:], 2):
            name = "-" + char
            if name in takes:
                value = arg[i:] or next(remaining, "")
                if not value:
                    return None
                pairs.append((name, value))
                break
            if name not in allowed:
                return None
            pairs.append((name, ""))
    return pairs


def _download(cmd: str, args: list[str], p: Place) -> bool:
    if cmd == "curl":
        flags = "-s -S -f -I -i -L -G -O -v --silent --show-error --fail --head --include --location --get " \
                "--remote-name --verbose"
        valued = "-X --request -o --output -w --write-out -m --max-time --connect-timeout --retry --url"
    else:
        flags = "-q -v -S --quiet --no-verbose --verbose --server-response --spider"
        valued = "-O --output-document -o --output-file -T --timeout --tries"
    opts = _options(["--no-verbose" if a == "-nv" else a for a in args] if cmd == "wget" else args, flags, valued)
    if not opts:
        return False
    urls = [value for name, value in opts if name in ("", "--url")]
    if len(urls) != 1:
        return False
    if cmd == "curl" and any(ch in urls[0] for ch in "{}[]"):
        return False                            # Curl раскрывает шаблоны URL и подставляет их в имя файла.
    url = urlsplit(urls[0])
    if url.scheme not in ("https", "http") or not url.hostname or url.username is not None:
        return False
    outputs = {"-o", "--output", "--output-document", "--output-file"}
    if cmd == "wget":
        outputs.add("-O")
    for name, value in opts:
        if name in outputs and value not in ("-", NULL) and not _inside(value, p):
            return False
        if name in ("-X", "--request") and value not in ("GET", "HEAD"):
            return False
        if name in ("-w", "--write-out") and (value.startswith("@") or "%output{" in value):
            return False
    names = {name for name, _ in opts}
    implicit_output = (bool(names & {"-O", "--remote-name"}) if cmd == "curl" else
                       not names & {"-O", "--output-document", "--spider"})
    if not implicit_output:
        return True
    name = url.path.rsplit("/", 1)[-1] or "index.html"
    return all(Path(x).name == x and _inside(x, p) for x in (name, unquote(name)))


GIT_READ = {"status", "log", "diff", "show", "rev-parse", "ls-files", "ls-tree", "blame", "describe", "merge-base",
            "rev-list", "shortlog", "grep", "cherry", "name-rev"}


def _git(args: list[str], p: Place) -> bool:
    while args[:1] == ["-C"]:                                   # ``git -C <папка> …`` — то же, что зайти в неё
        if len(args) < 3 or _secret(args[1], p):
            return False
        p, args = replace(p, cwd=p.at(args[1])), args[2:]
    if args[:1] in (["--no-pager"], ["-P"]):
        args = args[1:]
    if not args:
        return False
    sub, *args = args
    if sub == "branch":
        if args[:1] == ["--list"]:
            return all(not a.startswith("-") for a in args[1:])
        return all(a in {"-a", "-r", "-v", "-vv", "--all", "--remotes", "--verbose", "--show-current"} for a in args)
    if sub == "remote":
        return args in ([], ["-v"], ["--verbose"]) or (len(args) == 2 and args[0] in ("show", "get-url") and bool(
            re.fullmatch(r"[\w.-]+", args[1]) and not args[1].startswith("-")))
    if sub in ("worktree", "stash"):
        return args[:1] == ["list"] and all(a == "--porcelain" for a in args[1:])
    if sub == "fetch":
        return all(a in {"--all", "--tags", "--no-tags", "--dry-run", "-q", "--quiet", "-v", "--verbose"}
                   or re.fullmatch(r"[\w][\w./-]*", a) for a in args)
    if sub in GIT_READ:
        unsafe = ("--output", "--ext-diff", "--textconv", "--open-files-in-pager", "--recurse-submodules")
        flags = [a.split("=", 1)[0] for a in args if a.startswith("--") and a != "--"]
        if sub == "grep" and any(a.startswith("-O") for a in args):
            return False                                        # открывает найденное чужой программой
        return not any(opt.startswith(flag) for flag in flags for opt in unsafe)
    return False


GH_READ = {"pr": {"view", "list", "checks", "diff", "status"}, "run": {"view", "list", "watch"},
           "issue": {"view", "list", "status"}}


def _gh(args: list[str]) -> bool:
    lead: list[str] = []
    while args[:1] in (["-R"], ["--repo"]) and len(args) > 2:       # ``gh -R владелец/репо pr list``
        lead, args = [*lead, *args[:2]], args[2:]
    if len(args) < 2 or args[1] not in GH_READ.get(args[0], ()):
        return False
    opts = _options([*lead, *args[2:]], "--comments --watch --patch --name-only --log --log-failed --exit-status "
                    "--required --fail-fast --verbose -v",
                    "-R -L -s -S -B -H -q -i -b -j --repo --limit --state --search --base --head --json --jq "
                    "--workflow --branch --interval --job --event --status --author --label --commit --attempt")
    return opts is not None and not any(re.search(r"\b(?:env|include|import|input|debug)\b|\$ENV", v, re.I)
                                        for k, v in opts if k in ("-q", "--jq"))


DEV = {"pytest", "ruff", "mypy"}


def _mine(path: str, p: Place, base: Path) -> bool:
    """Файл проверки — в этой папке или в другом проекте владельца (``roots``)."""
    return _inside(path, p, base) or any(_inside(path, p, r) and p.at(path).parent != r for r in p.roots)


def _dev(cmd: str, args: list[str], p: Place) -> bool:
    base = p.project()
    if base is None:
        return False
    if cmd == "python" and args[:1] == ["-m"] and args[1:2] and args[1] in DEV:
        cmd, args = args[1], args[2:]
    elif cmd == "uv" and args[:2] == ["run", "pytest"]:
        cmd, args = "pytest", args[2:]
    if cmd in DEV:
        if cmd == "ruff" and args and args[0] not in {"check", "--version"}:
            return False
        if cmd == "ruff" and args[:1] == ["check"]:
            args = args[1:]
        opts = _options(args, "-q -v -x -s -B -l --version --collect-only --no-cache --strict --lf --ff --no-header "
                        "--quiet --verbose",
                        "-k -m -n -r -p --maxfail --select --ignore --tb --durations --timeout --output-format")
        return opts is not None and all(
            (name == "-p" and value.startswith("no:")) or (name and name != "-p")
            or (not name and (value == "." or _mine(value.split("::")[0], p, base))) for name, value in opts)
    if cmd == "node":
        return args == ["--version"] or (args[:1] == ["--check"] and len(args) == 2 and _inside(args[1], p, base))
    if cmd == "npm":
        if args in (["test"], ["run", "test"], ["run", "lint"], ["run", "build"], ["ci"]):
            return True
        # Только зависимости из файлов проекта. Новый пакет по имени — решение владельца: разрешённая команда идёт
        # без песочницы Codex, а скрипты установки чужого пакета выполняются сразу (штаб 08.12).
        return args[:1] == ["install"] and all(a == "--ignore-scripts" for a in args[1:])
    if cmd == "pip":
        return (len(args) == 3 and args[0] == "install" and
                ((args[1] == "-r" and _inside(args[2], p, base))
                 or (args[1] == "-e" and (args[2] == "." or _inside(args[2], p, base)))))
    return cmd == "uv" and args == ["sync"]


SYSTEMCTL = {"status", "is-active", "is-enabled", "is-failed", "list-units", "list-timers", "list-unit-files"}


def _system(cmd: str, args: list[str]) -> bool:
    """Состояние служб. ``show`` и ``cat`` — нет: в настройках службы бывают ключи."""
    if cmd == "systemctl":
        opts = _options(args, "--user --system --no-pager --all -a -l --full --failed --plain --no-legend --quiet -q",
                        "-n --lines -t --type --state -o --output")
        words = [v for k, v in opts if not k] if opts is not None else []
        return opts is not None and (not words or words[0] in SYSTEMCTL)
    if cmd == "journalctl":
        opts = _options(args, "--user --system --no-pager -b -r -x -e -k -q --quiet --reverse --utc --no-hostname",
                        "-u --unit --user-unit -n --lines -S --since -U --until -p --priority -g --grep -o --output -t "
                        "--identifier")
        return opts is not None and not any(not k for k, _ in opts)
    if cmd != "tmux" or args[:1] not in (["ls"], ["list-sessions"], ["list-windows"], ["list-panes"]):
        return False
    opts = _options(args[1:], "-a -s", "-t -F -f")               # ``#(…)`` в формате — команда оболочки
    return opts is not None and not any("#(" in v or not k for k, v in opts)


GREP_VALUED = {"-A", "-B", "-C", "-m", "-e", "-f", "-d", "-D", "--regexp", "--file", "--include", "--exclude",
               "--exclude-dir", "--max-count", "--context", "--glob", "--type", "--type-not", "-g", "-t", "-T"}


FIND_PATTERN = {"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex"}


def _texts(cmd: str, words: list[Word]) -> set[int]:
    """Номера слов, которые команда не открывает как файлы: что напечатать, что искать. «token» в них — просто слово."""
    if cmd in ("echo", "printf"):
        return set(range(len(words)))
    if cmd == "find":                                            # ``-not -path './.git/*'`` — шаблон, а не папка
        return {i for i, w in enumerate(words) if i and words[i - 1].text in FIND_PATTERN and not w.glob}
    if cmd not in ("grep", "rg"):
        return set()
    out, skip, found = set(), "", False
    for i, w in enumerate(words):
        t = w.text
        if skip:
            if skip in ("-e", "--regexp"):
                out.add(i)
            skip = ""
        elif t.startswith("-") and t != "-":
            name = t if t.startswith("--") else "-" + t[-1]      # ``-rnC 3``: значение — у последнего флага
            found = found or name.split("=")[0] in ("-e", "-f", "--regexp", "--file")
            skip = name if name in GREP_VALUED else ""
        elif not found:
            out.add(i)                                          # первое слово не из флагов — шаблон
            found = True
    return out


def _simple(words: list[Word], p: Place) -> Place | None:
    """Одна команда: куда перешли (``cd`` меняет место) или None — без вопроса нельзя."""
    while words and not words[0].glob and (m := re.fullmatch(r"([A-Za-z_]\w*)=(.*)", words[0].text, re.S)):
        if m[1] not in ENV_OK:
            return None
        words = words[1:]
    if not words or words[0].glob:
        return None
    argv: list[str] = [words[0].text]
    said = _texts(words[0].text, words[1:])
    for i, w in enumerate(words[1:]):
        names = [w.text] if i in said else _expand(w, p)
        if names is None or (i not in said and any(_secret(x, p) or (p.only and _away(x, p)) for x in names)):
            return None
        argv.extend(names if len(names) <= 50 else [w.text])
    cmd, *args = argv
    if p.only and cmd in OWNER_SEES:
        return None
    if cmd in ("grep", "rg") and not _search(cmd, [w.text for w in words[1:]], said, p):
        return None
    if "/" in cmd:                                              # программа по пути — только проверки из окружения venv
        path = p.at(cmd).parent.parent / "pyvenv.cfg"
        if Path(cmd).parent.name != "bin" or Path(cmd).name not in DEV or not path.is_file():
            return None
        cmd = Path(cmd).name
    if cmd == "python3":
        cmd = "python"
    if cmd == "cd":
        return replace(p, cwd=p.at(args[0])) if len(args) == 1 and not args[0].startswith("-") else None
    if cmd == "command":
        return p if args[:1] in (["-v"], ["-V"]) else None
    return p if _known(cmd, args, p) else None


def _known(cmd: str, args: list[str], p: Place) -> bool:
    if cmd in READ:
        return True
    if cmd == "ps":                                             # «e» без дефиса печатает окружение процессов, там ключи
        return all((a.startswith("-") and not a.startswith("--")) or (a.isalnum() and "e" not in a.lower())
                   or "=" in a or "," in a for a in args)
    if cmd == "sleep":
        return len(args) == 1 and bool(re.fullmatch(r"\d{1,3}(?:\.\d+)?s?", args[0]))
    if cmd == "date":
        opts = _options(args, "-u --utc --universal --iso-8601 -I -R --rfc-email",
                        "-d --date -r --reference --rfc-3339")
        return opts is not None and all(name or value.startswith("+") for name, value in opts)
    if cmd == "uniq":
        opts = _options(args, "-c -d -u -i -z --count --repeated --unique --ignore-case", "-f -s -w")
        return opts is not None and sum(not n for n, _ in opts) <= 1
    if cmd == "tr":
        return _options(args, "-d -s -c -C -t") is not None
    if cmd == "find":
        return not set(args) & {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf",
                                "-fls", "-L", "-follow", "-files0-from"}
    if cmd == "rg":
        return _options(args, "-i -n -l -S -s -F -w -v -c -q -N -H -h -U -a -u -o --files --hidden "
                        "--no-ignore --line-number --fixed-strings --ignore-case --smart-case --count --stats",
                        "-g -t -T -m -A -B -C -e --glob --type --type-not --max-count --regexp") is not None
    if cmd == "sed":
        if args[:1] != ["-n"]:
            return False
        args = args[2:] if args[1:2] == ["-e"] else args[1:]
        return (bool(args) and bool(re.fullmatch(r"(?:[\d$,~! ]+|/[^/\\\n]*/)?p(?:;\s*(?:[\d$,~! ]+)?p)*", args[0]))
                and all(a == "-" or not a.startswith("-") for a in args[1:]))
    if cmd == "awk":
        opts = _options(args, valued="-F")
        words = [v for k, v in opts if not k] if opts is not None else []
        return (bool(words) and "{" in words[0]
                and not re.search(r"[>|@]|\b(?:system|getline|ENVIRON|ARGV|ARGC)\b", words[0]))
    if cmd == "jq":
        opts = _options(args, "-r -c -e -s -n -R -S --raw-output --compact-output --exit-status --slurp "
                        "--null-input --sort-keys")
        return opts is not None and not any(re.search(r"\b(?:env|include|import)\b|\$ENV", v, re.I)
                                            for n, v in opts if not n)
    if cmd in {"sort", "tree", "file"}:
        flags, values, outputs = {
            "sort": ("-r -n -h -u -f -V -b -s -c -M -g -z", "-k -t -o --output", {"-o", "--output"}),
            "tree": ("-a -d -f -i -s -h -J -D --dirsfirst --noreport", "-L -o -I -P", {"-o"}),
            "file": ("-b -i -h -L -z --mime --mime-type --mime-encoding", "-F", set()),
        }[cmd]
        opts = _options(args, flags, values)
        return opts is not None and all(n not in outputs or _inside(v, p) for n, v in opts)
    if cmd == "tee":
        opts = _options(args, "-a --append")
        return bool(opts) and all(n or v == NULL or _inside(v, p) for n, v in opts)
    if cmd in {"mkdir", "touch"}:
        opts = _options(args, "-p -v --parents" if cmd == "mkdir" else "-c")
        paths = [v for n, v in opts if not n] if opts is not None else []
        return bool(paths) and all(_inside(x, p) for x in paths)
    if cmd == "git":
        return _git(args, p)
    if cmd == "gh":
        return _gh(args)
    if cmd in {"curl", "wget"}:
        return _download(cmd, args, p)
    if cmd in {"systemctl", "journalctl", "tmux"}:
        return bool(_system(cmd, args))
    return _dev(cmd, args, p)


def chain(command: str, p: Place) -> bool:
    """Вся строка: каждая команда безопасна, запись — только внутрь папки агента."""
    parts = split(command)
    if not parts:
        return False
    words: list[Word] = []
    redir = ""
    # Где может идти команда: ``cd`` мог не выполниться (``false && cd x; …``, папки нет). После ``&&`` место известно,
    # после ``;`` и ``||`` — любое из пройденных: команда должна быть безопасна в каждом.
    now, been = {p}, {p}
    for x in [*parts, ";"]:
        if isinstance(x, Word):
            if redir:
                if any(_expand(x, q) != [x.text] or (x.text != NULL and (redir == "<" or not _inside(x.text, q)))
                       for q in now):
                    return False
                redir = ""
            else:
                words.append(x)
        elif x in SEPARATORS:
            at = {_simple(words, q) for q in now}
            if redir or None in at:
                return False
            if x != "|":                                        # ``cd`` в ветке конвейера место не меняет
                been |= at
                now = at if x == "&&" else set(been)
            if len(been) > 8:
                return False
            words = []
        elif redir or not words:
            return False
        else:
            redir = x
    return True


def safe(command: str, root: str | Path, roots: Iterable[str | Path] = (), only: bool = False) -> bool:
    """Можно ли выполнить команду без вопроса. ``root`` — папка агента, ``roots`` — корни проектов владельца, ``only`` —
    и читать только свою папку. Секрет в самой команде, непонятное место или сбой разбора — нет."""
    command = str(command or "").strip()
    if not command or not root or len(command) > 20000:
        return False
    try:
        base = Path(root).expanduser().resolve()
        p = Place(base, base, tuple(Path(r).expanduser().resolve() for r in roots), only)
        return public_text(command) == command and chain(command, p)
    except (OSError, ValueError, RuntimeError):
        return False


def inside(path: str, root: str | Path) -> bool:
    """Файл правки лежит в папке агента и не похож на секрет."""
    base = Path(root).resolve()
    return _inside(path, Place(base, base))
