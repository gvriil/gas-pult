"""Разбор запросов Codex и список действий, которые пульт может разрешить сам."""

from __future__ import annotations

import hashlib
import re
import shlex
import unicodedata
from itertools import pairwise
from pathlib import Path
from urllib.parse import unquote, urlsplit

from gas_pult import secrets_guard

TITLE = re.compile(r"Would you like to (run the following command|make the following edits|"
                   r"send input to (?:the existing terminal|terminal [^?]+))\?")
OPTION = re.compile(r"([›❯>]\s*)?([1-9]\d*)\.\s+")
FOOTER = "Press enter to confirm or esc to cancel"
CHOICES = {"y": "Yes, proceed", "p": "Yes, and don't ask again", "esc": "No,"}


def _width(line: str) -> int:
    return sum(0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1
               for ch in line)


def _unwrap(lines: list[str]) -> str:
    out = lines[0].strip()
    for prev, line in pairwise(lines):
        # В снимке tmux края строк обрезаны. На 80 колонках слово могло продолжиться на следующей строке.
        sep = "" if _width(prev) >= 80 and not prev[-1:].isspace() else " "
        out += sep + line.strip()
    return out


def parse(screen: str) -> dict | None:
    """Берёт последний полный вопрос. Неоднозначные переносы годятся только для карточки."""
    lines = screen.strip("\n").splitlines()
    titles = [(i, m) for i, line in enumerate(lines) if (m := TITLE.fullmatch(line.strip()))]
    if not titles:
        return None
    start, title = titles[-1]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith(FOOTER)), None)
    if end is None or any(line.strip() for line in lines[end + 1:]):
        return None
    body = [line for line in lines[start + 1:end] if line.strip()]
    menu = next((i for i, line in enumerate(body) if OPTION.match(line.lstrip())), len(body))
    options: list[str] = []
    for line in body[menu:]:
        if m := OPTION.match(line.lstrip()):
            if m[2] != str(len(options) + 1):
                return None
            options.append(line.lstrip()[m.end():].rstrip())
        else:
            options[-1] += " " + line.strip()
    answers = {key for key, prefix in CHOICES.items()
               if any(line.startswith(prefix) and line.endswith(f"({key})") for line in options)}
    if not {"y", "esc"} <= answers:
        return None

    action = title[1]
    kind = {"run the following command": "command", "make the following edits": "edits"}.get(action, "input")
    fields: dict[str, list[list[str]]] = {}
    chunks: list[str] = []
    for i, line in enumerate(body[:menu]):
        clean = line.lstrip()
        if clean.startswith("$ "):
            name = "$"
        elif match := re.match(r"[A-Za-z][A-Za-z ]*:", clean):
            name = match[0][:-1]
        elif not chunks or not line[0].isspace():
            return None
        else:
            chunks.append(line)
            continue
        chunks = [line]
        fields.setdefault(name, []).append(chunks)
        if name == "$":  # Остальные строки до меню могут быть частью команды.
            chunks.extend(body[i + 1:menu])
            break

    def values(name: str, prefix: str = "") -> list[str]:
        return [_unwrap(chunk).removeprefix(prefix).strip() for chunk in fields.get(name, [])]

    paths = values("Destination", "Destination:")
    command = next(iter(values("$", "$")), "")
    if kind == "command" and not command:
        return None
    if kind == "edits":
        command = ", ".join(paths) if paths else "Внести правки в файлы, пути не указаны"
    if kind == "input":
        command = "Передать ввод в терминал"

    known = {"$", "Reason", "Description", "Destination", "Environment", "Thread", "Input"}
    extra = (fields.keys() - known or values("Environment", "Environment:") not in ([], ["local"])
             or values("Thread") or len(fields.get("Reason", [])) > 1)
    multiline = any(len(chunk) != 1 for key in ("$", "Destination") for chunk in fields.get(key, []))
    # Курсор в меню и строки над запросом не меняют его отпечаток.
    block = [action, *(line.rstrip() for line in body[:menu]), *options]
    signature = hashlib.sha256("\n".join(block).encode()).hexdigest()[:16]
    reason = values("Reason", "Reason:") or values("Description", "Description:")
    return {"kind": kind, "command": command, "reason": " ".join(reason), "answers": answers, "paths": paths,
            "permission": " ".join(values("Permission rule", "Permission rule:")),
            "uncertain": bool(extra or multiline), "signature": signature}


# Разбираем только простые команды. Кавычки сохраняем до отделения операторов.
TOKEN = re.compile(r"""[ \t]*(\|\||&&|>>|[|;<>]|(?:'[^'\r\n]*'|"[^"`$\\\r\n]*"|\\[^\r\n]|[\w./:@%+=,~-])+)""")
SEPARATORS = {"|", "&&", "||", ";"}
READ = {"ls", "cat", "head", "tail", "wc", "grep", "stat", "du", "df", "ps", "pgrep", "which", "echo", "printf",
        "pwd", "cut", "diff", "realpath", "basename", "dirname", "hq-find"}
PRIVATE_DIR = re.compile(r"(?i)(?:^|/)(?:\.ssh|\.config|\.codex|\.aws|\.gnupg|\.git)(?:$|/)")
SECRET_PATH = re.compile(r"(?i)(?:^|[/=])(?:\.env[^/]*|[^/]*(?:key|token|secret|credential|password)[^/]*|"
                         r"[^/]*\.(?:kdbx|pem)|id_rsa)(?:$|/)")
LINK_AUTH = re.compile(r"(https?://)[^/\s@]+@", re.I)


def public_text(value: str) -> str:
    return secrets_guard.redact(LINK_AUTH.sub(r"\1[скрыто]@", value))[0]


def _resolve(path: str, root: Path) -> Path:
    return (root / Path(path).expanduser()).resolve()


def _secret(path: str, root: Path) -> bool:
    # Учитываем --file=путь, -fпуть и ссылки на закрытые файлы.
    if not path:
        return False
    raw = path
    path = path.partition("=")[2] if path.startswith("-") and "=" in path else path
    path = path.removeprefix("@")
    if path.startswith("-") and (match := re.match(r"-[a-zA-Z]+([./~].+)", path)):
        path = match[1]
    real = _resolve(path, root)
    if any(PRIVATE_DIR.search(p) for p in (raw, str(real))):
        return True
    for p in (Path(raw), Path(path), real):
        relative = p.relative_to(root) if p.is_relative_to(root) else p
        if SECRET_PATH.search(str(relative)):
            return True
    return bool(re.match(r"^/proc/(?:[^/]+/)*(?:environ|mem)$", str(real)))


NULL = "/dev/null"                              # «корзина»: запись туда ничего не меняет (штаб 08.12)


def _inside(path: str, root: Path) -> bool:
    if not path or path in {"-", "unavailable"} or "…" in path or _secret(path, root):
        return False
    dest = _resolve(path, root)
    return dest.is_relative_to(root) and dest != root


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


def _download(cmd: str, args: list[str], root: Path) -> bool:
    if cmd == "curl":
        flags = "-s -S -f -I -i -L -G -O -v --silent --show-error --fail --head --include --location --get " \
                "--remote-name --verbose"
        valued = "-X --request -o --output -w --write-out --max-time --connect-timeout --retry --url"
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
        if name in outputs and value not in ("-", NULL) and not _inside(value, root):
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
    return all(Path(p).name == p and _inside(p, root) for p in (name, unquote(name)))


def _git(args: list[str]) -> bool:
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
    if sub == "fetch":
        return all(a in {"--all", "--tags", "--no-tags", "--dry-run", "-q", "--quiet", "-v", "--verbose"}
                   or re.fullmatch(r"[\w][\w./-]*", a) for a in args)
    if sub in {"status", "log", "diff", "show", "rev-parse", "ls-files", "blame"}:
        unsafe = ("--output", "--ext-diff", "--textconv", "--open-files-in-pager", "--recurse-submodules")
        flags = [a.split("=", 1)[0] for a in args if a.startswith("--") and a != "--"]
        return not any(opt.startswith(flag) for flag in flags for opt in unsafe)
    return False


GH_READ = {"pr": {"view", "list", "checks", "diff"}, "run": {"view", "list"}, "issue": {"view", "list"}}


def _dev(cmd: str, args: list[str], root: Path) -> bool:
    if (cmd == "python" and args[:2] == ["-m", "pytest"]) or (cmd == "uv" and args[:2] == ["run", "pytest"]):
        cmd, args = "pytest", args[2:]
    if cmd in {"pytest", "ruff", "mypy"}:
        if cmd == "ruff" and args and args[0] not in {"check", "--version"}:
            return False
        if cmd == "ruff" and args[:1] == ["check"]:
            args = args[1:]
        opts = _options(args, "-q -v -x -s -B --version --collect-only --no-cache --strict",
                        "-k -m --maxfail --select --ignore")
        return opts is not None and all(name or value == "." or _inside(value.split("::")[0], root)
                                        for name, value in opts)
    if cmd == "node":
        return args == ["--version"]
    if cmd == "npm":
        if args in (["test"], ["run", "test"], ["run", "lint"], ["run", "build"], ["ci"]):
            return True
        # Только зависимости из файлов проекта. Новый пакет по имени — решение владельца: разрешённая команда идёт
        # без песочницы Codex, а скрипты установки чужого пакета выполняются сразу (штаб 08.12).
        return args[:1] == ["install"] and all(a == "--ignore-scripts" for a in args[1:])
    if cmd == "pip":
        return (len(args) == 3 and args[0] == "install" and
                ((args[1] == "-r" and _inside(args[2], root))
                 or (args[1] == "-e" and (args[2] == "." or _inside(args[2], root)))))
    return cmd == "uv" and args == ["sync"]


def _simple(argv: list[str], root: Path) -> bool:
    if not argv:
        return False
    cmd, *args = argv
    if any(_secret(a, root) for a in args):
        return False
    if cmd in READ:
        return True
    if cmd == "date":
        opts = _options(args, "-u --utc --universal --iso-8601 -I -R --rfc-email",
                        "-d --date -r --reference --rfc-3339")
        return opts is not None and all(name or value.startswith("+") for name, value in opts)
    if cmd == "uniq":
        opts = _options(args, "-c -d -u -i -z --count --repeated --unique --ignore-case", "-f -s -w")
        return opts is not None and sum(not n for n, _ in opts) <= 1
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
        return opts is not None and not any(re.search(r"\b(?:env|include|import)\b", v, re.I) for n, v in opts if not n)
    if cmd in {"sort", "tree", "file"}:
        flags, values, outputs = {
            "sort": ("-r -n -h -u -f -V -b -s -c -M -g -z", "-k -t -o --output", {"-o", "--output"}),
            "tree": ("-a -d -f -i -s -h -J -D --dirsfirst --noreport", "-L -o -I -P", {"-o"}),
            "file": ("-b -i -h -L -z --mime --mime-type --mime-encoding", "-F", set()),
        }[cmd]
        opts = _options(args, flags, values)
        return opts is not None and all(n not in outputs or _inside(v, root) for n, v in opts)
    if cmd == "git":
        return _git(args)
    if cmd == "gh":
        return len(args) >= 2 and args[1] in GH_READ.get(args[0], ()) and _options(
            args[2:], "--comments --watch --patch --name-only --log --log-failed --exit-status --required",
            "-R -L -s -S -B -H --repo --limit --state --search --base --head --json --workflow --branch") is not None
    if cmd in {"curl", "wget"}:
        return _download(cmd, args, root)
    return _dev(cmd, args, root)


def _chain(command: str, root: Path) -> bool:
    argv: list[str] = []
    redir = False
    end = 0
    while end < len(command):
        if not (match := TOKEN.match(command, end)):
            return False
        token, end = match[1], match.end()
        if token in SEPARATORS:
            if redir or not _simple(argv, root):
                return False
            argv = []
        elif token in (">", ">>"):
            if redir or not argv:
                return False
            redir = True
        elif token == "<":
            return False
        elif redir:
            target = shlex.split(token)[0]
            if target != NULL and not _inside(target, root):
                return False
            redir = False
        else:
            argv.append(shlex.split(token)[0])
    return not redir and _simple(argv, root)


def classify(ask: dict, project_path: str | Path) -> str:
    """Любая неизвестная часть команды или неполный путь требуют решения владельца."""
    if not project_path or ask.get("uncertain"):
        return "ask"
    try:
        root = Path(project_path).resolve()
        if ask["kind"] == "edits":
            paths = ask.get("paths") or []
            return "auto" if paths and all(_inside(p, root) for p in paths) else "ask"
        if ask["kind"] == "command":
            command = ask["command"].strip()
            if public_text(command) == command and _chain(command, root):
                return "auto"
    except (OSError, ValueError, RuntimeError):
        pass
    return "ask"
