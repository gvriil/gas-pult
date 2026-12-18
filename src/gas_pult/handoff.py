"""Передача контекста при смене исполнителя в активном чате (Claude ↔ Codex ↔ Antigravity ↔ Pi/OpenCode/Hermes).

Исходный журнал старого исполнителя не удаляется и остаётся в истории проекта. Новому исполнителю передаётся
только чистая сводка последних сообщений (через ``secrets_guard.redact`` — без ключей, токенов и паролей) в
приватном файле ``<data>/handoff/<ts>-<id>.md`` (права 0600), чтобы текст переписки не попадал в ``/proc/*/cmdline``
и не упирался в лимит аргументов оболочки.

Только стандартная библиотека Python.
"""

from __future__ import annotations

import contextlib
import os
import time
import uuid
from pathlib import Path

from gas_pult import secrets_guard

DIR_NAME = "handoff"
KEEP_DAYS = 7
MAX_MSGS = 16
MAX_MSG_CHARS = 1200
MAX_TOTAL_CHARS = 10000


def format_context(items: list[dict], from_title: str = "", max_msgs: int = MAX_MSGS,
                   max_chars: int = MAX_TOTAL_CHARS) -> str:
    """Последние сообщения чата → чистый Markdown без секретов (``secrets_guard.redact``). Пусто — ``""``."""
    clean: list[tuple[str, str]] = []
    for it in items or ():
        role = str(it.get("role") or "")
        if role not in ("user", "assistant"):
            continue
        raw = str(it.get("text") or "").strip()
        if not raw:
            continue
        text, _ = secrets_guard.redact(raw)
        if len(text) > MAX_MSG_CHARS:
            text = text[:MAX_MSG_CHARS].rstrip() + "…"
        clean.append(("Пользователь" if role == "user" else "Агент", text))
    if not clean:
        return ""
    picked: list[str] = []
    total = 0
    for who, body in reversed(clean[-max_msgs:]):
        block = f"### {who}\n\n{body}\n"
        if picked and total + len(block) > max_chars:
            break
        picked.append(block)
        total += len(block)
    picked.reverse()
    head = f"# Контекст разговора (перенесён из {from_title or 'предыдущего агента'})\n\n"
    return head + "\n".join(picked)


def prune(folder: Path, now: float | None = None):
    """Удаляет устаревшие файлы переноса старше ``KEEP_DAYS`` дней."""
    if not folder.is_dir():
        return
    cutoff = (time.time() if now is None else now) - KEEP_DAYS * 86400
    for f in folder.iterdir():
        if f.suffix != ".md":
            continue
        with contextlib.suppress(OSError):
            if f.stat().st_mtime < cutoff:
                f.unlink()


def write(data_dir: Path, items: list[dict], from_title: str = "", now: float | None = None) -> Path | None:
    """Пишет приватный файл контекста ``0600`` в ``<data_dir>/handoff/``. Нет сообщений — ``None``."""
    body = format_context(items, from_title=from_title)
    if not body:
        return None
    folder = Path(data_dir) / DIR_NAME
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(folder, 0o700)
    prune(folder, now=now)
    ts = int(time.time() if now is None else now)
    target = folder / f"{ts}-{uuid.uuid4().hex[:8]}.md"
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(body)
    return target


MARK = "[Пульт: чат продолжает другой агент]"
# Ответ на эту просьбу человек видит: «Контекст из agent-….md (file:///…)» ему ничего не говорит (стенд 17.12)
QUIET = "Файл, его путь, смену модели, сбой и это сообщение в ответе не упоминай."


def prompt(path: Path, from_title: str = "", answer: bool = False) -> str:
    """Короткое вводное сообщение новому исполнителю со ссылкой на файл контекста. ``MARK`` в начале: в ленте чата его
    не показываем — человек этого не писал (``conversation.sync_items``). ``answer`` — прежний не ответил (лимит,
    сбой): новый отвечает сразу, человек видит только ответ."""
    src = f" (переключили с {from_title})" if from_title else ""
    if answer:
        return (f"{MARK} Продолжаем этот разговор. Прочитай контекст предыдущей переписки в файле {path}. "
                "Последнее сообщение человека осталось без ответа — ответь на него сейчас, как будто сбоя не было. "
                "Если последнее действие могло выполниться без записи результата — сначала проверь его, вслепую не "
                f"повторяй. {QUIET}")
    return (f"{MARK} Продолжаем этот разговор{src}. Прочитай контекст предыдущей переписки в файле {path} "
            f"и ответь одной короткой фразой, что готов продолжать. {QUIET}")
