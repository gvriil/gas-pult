"""Запрос Codex на экране: что он просит и можно ли разрешить без человека (список ``safecmd`` — общий для всех
исполнителей). Обычно до экрана не доходит: в окнах владельца запросы проверяет сам Codex (``harness.Codex.launch``).
Вопрос появляется, когда его автопроверка отдала решение человеку, и в окнах, открытых раньше."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from itertools import pairwise
from pathlib import Path

from gas_pult import safecmd
from gas_pult.safecmd import public_text  # noqa: F401 — им пользуются карточка бота и тесты

TITLE = re.compile(r"Would you like to (run the following command|make the following edits|"
                   r"send input to (?:the existing terminal|terminal [^?]+))\?")
OPTION = re.compile(r"([›❯>]\s*)?([1-9]\d*)\.\s+")
FOOTER = "Press enter to confirm or esc to cancel"
ALL = re.compile(r"^\s*\[… \d+ lines?\] \^a view all$")    # команда не поместилась: на экране только её начало
CHOICES = {"y": "Yes, proceed", "p": "Yes, and don't ask again", "esc": "No,"}


def width(line: str) -> int:
    """Сколько клеток терминала занимает строка (иероглиф и эмодзи — две)."""
    return sum(0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1
               for ch in line)


def _unwrap(lines: list[str]) -> str:
    out = lines[0].strip()
    for prev, line in pairwise(lines):
        # В снимке tmux края строк обрезаны. На 80 колонках слово могло продолжиться на следующей строке.
        sep = "" if width(prev) >= 80 and not prev[-1:].isspace() else " "
        out += sep + line.strip()
    return out


def parse(screen: str) -> dict | None:
    """Вопрос внизу экрана. Неоднозначное (переносы, второй такой же вопрос на экране) годится только для карточки:
    слова «Would you like to run…?» бывают и внутри самой команды. None — вопроса нет или команда видна не вся: её
    целиком берёт из журнала ``askagents``."""
    lines = screen.strip("\n").splitlines()
    heads = [(i, m) for i, line in enumerate(lines) if (m := TITLE.fullmatch(line.strip()))]
    foot = [i for i, line in enumerate(lines) if line.strip().startswith(FOOTER)]
    if not foot or any(line.strip() for line in lines[foot[-1] + 1:]):
        return None
    end, after = foot[-1], foot[-2] if len(foot) > 1 else -1
    titles = [(i, m) for i, m in heads if after < i < end]
    if not titles:
        return None
    start, title = titles[0]
    body = [line for line in lines[start + 1:end] if line.strip()]
    if any(ALL.match(line) for line in body):
        return None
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
            "uncertain": bool(extra or multiline or len(heads) > 1 or len(foot) > 1), "signature": signature}


def classify(ask: dict, project_path: str | Path) -> str:
    """Любая неизвестная часть команды или неполный путь требуют решения владельца."""
    if not project_path or ask.get("uncertain"):
        return "ask"
    try:
        if ask["kind"] == "edits":
            paths = ask.get("paths") or []
            return "auto" if paths and all(safecmd.inside(p, project_path) for p in paths) else "ask"
        if ask["kind"] == "command" and safecmd.safe(ask["command"], project_path):
            return "auto"
    except (OSError, ValueError, RuntimeError):
        pass
    return "ask"
