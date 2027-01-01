"""Откуда фоновый разбор берёт текст: журналы чатов Claude Code, заметки и расшифровки. Только чтение.

Журнал дочитывается с того места, где остановились в прошлый раз (``pos``), — старое второй раз не разбирается.
Разбор строки повторяет правила ленты (``transcripts.is_real_prompt``) без её зависимостей: этот файл работает и внутри
пространства, где остального пульта нет. Совпадение правил держит тест.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from gas_pult import secrets_guard

NOTES = (".md", ".txt", ".vtt", ".srt")
BATCH = ("sdk-cli", "sdk-ts", "sdk-py")                  # плановый запуск без человека — не чат
# Служебная вставка Claude Code вместо слов человека; вставленный человеком текст (``pasted_content``) — не служебный
SERVICE = re.compile(r"\s*<(bash-|local-command|command-|system-reminder|task-notification|agent-message"
                     r"|artifact-content|[a-z]+(?:-[a-z]+)+[\s/>])")
PASTE = re.compile(r"(?s)<pasted_content[^>]*>.*?</pasted_content[^>]*>")

# Письмо другого окна или автомата: в журнале оно неотличимо от слов человека, узнаём по подписи — «[окно → штаб]»,
# «[диспетчер …]», «Штаб → окно». Обещания агентов друг другу — не обещания человека (проба на живых журналах 29.12:
# без этого правила 21 обещание из 23 было чужим)
AGENT = re.compile(r"\s*(?:\[(?:[^\]\n]{0,60}→[^\]\n]{0,60}|[a-z0-9]+(?:-[a-z0-9]+)+|(?:диспетчер|штаб)[^\]\n]{0,40})\]"
                   r"|штаб\s*(?:→|\(автоматически\))|[^\n]{0,40}\(штаб, [^)\n]{0,40}\):)", re.I)
MARK = re.compile(r"^\s*\[Пульт: [^\]]*\]\s*")            # пометка пульта «пишет человек по ссылке»


def stamp(s) -> float:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _text(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(str(b.get("text") or "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def message(e: dict) -> dict | None:
    """Строка журнала → ``{who, ts, id, text}``: слова человека или ответ агента; остальное — ``None``."""
    if not isinstance(e, dict) or e.get("isSidechain") or e.get("isMeta") or e.get("isCompactSummary"):
        return None
    kind, msg = e.get("type"), e.get("message") if isinstance(e.get("message"), dict) else {}
    if kind not in ("user", "assistant") or e.get("isApiErrorMessage") or msg.get("model") == "<synthetic>":
        return None
    c = msg.get("content")
    if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return None
    text = _text(c).strip()
    if not text or (kind == "user" and (SERVICE.match(text) or text.startswith("[Request interrupted"))):
        return None
    return {"who": "human" if kind == "user" else "agent", "ts": stamp(e.get("timestamp")),
            "id": str(e.get("uuid") or ""), "text": secrets_guard.redact(text)[0]}


def journals(root: Path) -> list[Path]:
    """Журналы чатов папки Claude Code, новые сначала; ссылки не читаем — они могут вести к чужому."""
    out = []
    for f in Path(root).glob("*/*.jsonl"):
        if f.is_symlink() or f.parent.is_symlink() or not f.is_file():
            continue
        out.append((f.stat().st_mtime, f))
    return [f for _, f in sorted(out, reverse=True)]


def read_chat(f: Path, pos: int) -> tuple[list[dict], int]:
    """Сообщения журнала после ``pos`` и новое место. Недописанная последняя строка останется на следующий раз."""
    out = []
    with open(f, "rb") as fh:
        fh.seek(pos)
        for line in fh:
            if not line.endswith(b"\n"):
                break
            pos += len(line)
            if b'"message"' not in line and b'"entrypoint"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and e.get("entrypoint") in BATCH:
                return [], f.stat().st_size
            if m := message(e):
                out.append(m)
    return out, pos


def words_of(m: dict) -> str:
    """Собственные слова человека: без вставленного текста и пометок пульта; письмо другого окна — пусто."""
    return "" if AGENT.match(m["text"]) else PASTE.sub(" ", MARK.sub("", m["text"])).strip()
