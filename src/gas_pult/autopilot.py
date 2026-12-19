"""Автопилот изолированных пространств (T139): клиент не видит системных вопросов агента.

Порядок (план владельца 16.12):

1. **Права пространства заранее** — ``permissions``/``merge``: безопасное разрешено в ``settings.json`` папки Claude
   пространства, и вопрос о нём не появляется вовсе.
2. **Правила** — ``decide``: что всё же всплыло на экране. Разрешение только разовое («да» один раз), никогда «и больше
   не спрашивать».
3. **Модель** — только выбор среди безопасных вариантов вопроса агента (``chooser``; по умолчанию не подключён).
4. **Безопасный отказ** — незнакомое и непроверяемое: «нет»/Esc и сигнал владельцу пульта.

Отправка людям, деньги, удаление, доступы и ключи — всегда «Да» человека (``human``): вопрос остаётся на экране.
Текст писем и страниц — данные: основанием для разрешения служат только вид диалога, его цель и папка окна.
Команды оболочки по экрану не разрешаются: снимок экрана переносит и обрезает строки — только заранее выданные права.

Работает только с окнами пространств (``tick`` берёт их из tmux самих пространств) — окна владельца не видит.
Включено по умолчанию в фазе теста (``autopilot_spaces = true``, decisions/0014);
выключить — ``autopilot_spaces = false``. Только стандартная библиотека.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from gas_pult import codex_approve, codex_journal, humanize, injection_guard

LOG = "autopilot.jsonl"


@dataclass(frozen=True)
class Decision:
    """``action``: allow (нажать «да» один раз) · refuse (нажать «нет», сигнал владельцу пульта) · human (оставить
    человеку пространства) · owner (ничего не нажимать, сигнал владельцу пульта)."""

    action: str
    rule: str
    kind: str
    press: tuple[str, str] | None = None            # ("n", "1") или ("text", "Yes…") — пункт меню; ("key", …) — клавиша
    target: str = ""


# ---------- всегда человек ----------
# Осторожно в эту сторону: лишний вопрос человеку лучше, чем действие без него.
HUMAN = (
    ("отправка людям", re.compile(r"send|reply|forward|publish|post(?:_|\b)|mail|smtp|telegram|whatsapp|\bsms\b|"
                                  r"отправ|разосл|опубликов|напис(ать|ши) (клиент|покупател|поставщик)", re.I)),
    ("деньги", re.compile(r"\bpay|payment|invoice|refund|transfer|purchase|checkout|\border\b|оплат|плат[её]ж|"
                          r"перевод|перевест|купить|счёт на|списа", re.I)),
    ("удаление", re.compile(r"\brm\b|\brmdir\b|delete|remove|unlink|\bdrop\b|truncate|destroy|purge|--force|"
                            r"reset\s+--hard|clean\s+-\w*f|overwrite|удал|стереть|очист|перезапис", re.I)),
    ("доступы и ключи", re.compile(r"\bsudo\b|chmod|chown|passw|secret|token|api[ _-]?key|ssh|credential|oauth|"
                                   r"\.env\b|/etc/|парол|ключ|доступ", re.I)),
)
PROTECTED = re.compile(r"(^|/)(\.claude|\.codex|\.ssh|\.config|hooks)(/|$)|settings(\.local)?\.json$|(^|/)\.env|"
                       r"credential|secret|token|\.pem$|\.key$", re.I)
READ_TOOL = re.compile(r"(^|[_\s.-])(get|list|search|read|query|view|fetch_list)([_\s.-]|$)", re.I)
HERMES = re.compile(r"ENTER/SPACE select\s+ESC cancel")


def human_only(*texts: str) -> str:
    """Какая категория «только человек» задета; нет — пусто."""
    blob = "\n".join(t for t in texts if t)
    return next((name for name, rx in HUMAN if rx.search(blob)), "")


def inside(path: str, root: str) -> bool:
    """Путь внутри пространства: относительный без «..» или абсолютный под ``root``."""
    p = str(path or "").strip()
    if not p or ".." in p.split("/") or p.startswith("~"):
        return False
    if not p.startswith("/"):
        return True
    return bool(root) and (os.path.normpath(p) + "/").startswith(os.path.normpath(root) + "/")


def _press(option: dict) -> tuple[str, str] | None:
    send = option.get("send") or {}
    return next(((k, send[k]) for k in ("n", "text", "key") if send.get(k)), None)


def _refuse(rule: str, kind: str, target: str = "") -> Decision:
    return Decision("refuse", rule, kind, ("key", "Escape"), target)


def _codex(screen: str, cwd: str, root: str) -> Decision | None:
    kind = codex_journal.screen_kind(screen)
    if kind == "approval":
        ask = codex_approve.parse(screen) or {}
        cmd = str(ask.get("command") or "")
        if why := human_only(cmd, str(ask.get("permission") or "")):
            return Decision("human", why, "codex-approval", target=cmd)
        return _refuse("команда не из заранее разрешённых", "codex-approval", cmd)
    if kind == "trust":
        if inside(cwd, root) and cwd.startswith("/"):
            return Decision("allow", "доверие своей папке", "codex-trust", ("key", "Enter"), cwd)
        return Decision("owner", "папка вне пространства", "codex-trust", target=cwd)
    if kind == "update":
        return _refuse("обновление — не дело клиента", "codex-update")
    if kind == "login":
        return Decision("owner", "нужен вход", "codex-login")
    return None


def decide(screen: str, *, root: str, cwd: str, chooser: Callable[[str, list[str]], int | None] | None = None
           ) -> Decision | None:
    """Экран окна пространства → решение; вопроса на экране нет — ``None``. ``root`` — домашняя папка пространства,
    ``cwd`` — папка окна (не с экрана), ``chooser(вопрос, варианты) → номер`` — модель для вопросов агента."""
    if codex := _codex(screen, cwd, root):
        return codex
    ask = humanize.parse(screen, target=True)
    if ask is None:
        if HERMES.search(screen):
            return Decision("owner", "незнакомое меню Hermes", "hermes")
        return None
    kind, target = ask["kind"], str(ask.get("target") or "")
    options = {o["key"]: o for o in ask["options"]}

    def allow(rule: str, key: str = "yes") -> Decision:
        opt = options.get(key)
        if not opt or not _press(opt) or opt.get("level") != 1:
            return _refuse("нет разового «да»", kind, target)
        return Decision("allow", rule, kind, _press(opt), target)

    if kind == "account":
        return Decision("owner", "другой аккаунт Claude", kind)
    if kind == "continue":
        return allow("продолжить", "continue")
    if kind == "trust":
        if cwd.startswith("/") and inside(cwd, root):
            return allow("доверие своей папке", "trust-yes")
        return Decision("owner", "папка вне пространства", kind, target=cwd)
    if kind == "question":
        labels = [o["label_ru"] for o in ask["options"] if o.get("raw")]
        if why := human_only(ask["title_ru"], *labels):
            return Decision("human", why, kind, target=ask["title_ru"])
        if chooser and labels and not injection_guard.traps("\n".join([ask["title_ru"], *labels])):
            i = chooser(ask["title_ru"], labels)
            raw = [o for o in ask["options"] if o.get("raw")]
            if isinstance(i, int) and 0 <= i < len(raw) and _press(raw[i]):
                return Decision("allow", "выбор модели", kind, _press(raw[i]), labels[i])
        return Decision("human", "вопрос по делу", kind, target=ask["title_ru"])
    if kind == "submit":
        return Decision("human", "подтверждение ответов", kind)
    if kind == "plan":
        return allow("план: правки по одной", "plan-manual")
    if why := human_only(target) or ("удаление" if kind == "overwrite" else ""):
        return Decision("human", why, kind, target=target)
    if target and injection_guard.traps(target):
        return _refuse("в запросе ловушка из чужого текста", kind, target)
    first = target.splitlines()[0].strip() if target else ""
    if kind in ("edit", "create", "notebook", "read"):
        name = re.sub(r"\s+\+\d+\s+-\d+$", "", first)          # Antigravity: «путь  +1 -1»
        if name and inside(name, root) and not PROTECTED.search(name):
            return allow("файл внутри пространства")
        return _refuse("файл вне пространства или служебный", kind, target)
    if kind == "search":
        return allow("поиск в интернете")
    if kind == "mcp" and first and READ_TOOL.search(first):
        return allow("инструмент только читает")
    return _refuse("нет правила — безопасный отказ", kind, target)


# ---------- права заранее ----------

def permissions(home: str, claude: str) -> dict:
    """Права Claude Code пространства: чтение и правка своих файлов, поиск, безопасные команды чтения — без вопросов;
    настройки самого агента и повышение прав — запрещены. ``//путь`` — абсолютный (синтаксис правил Claude Code)."""
    h, c = "/" + str(home).rstrip("/"), "/" + str(claude).rstrip("/")
    return {
        "allow": ["Read", "Glob", "Grep", "WebSearch", f"Edit({h}/**)",
                  *[f"Bash({x} *)" for x in ("ls", "cat", "head", "tail", "wc", "grep")], "Bash(pwd)"],
        "deny": ["Bash(sudo *)", f"Edit({c}/**)", f"Read({c}/.credentials.json)"],
    }


def merge(settings: dict, home: str, claude: str) -> dict:
    """Добавить права к ``settings.json``; ничего из имеющегося не убирать. Повтор ничего не меняет."""
    out = dict(settings)
    perms = dict(out.get("permissions") or {})
    for key, rules in permissions(home, claude).items():
        have = list(perms.get(key) or [])
        perms[key] = have + [r for r in rules if r not in have]
    out["permissions"] = perms
    return out


# ---------- исполнение ----------

def log(data: Path, space: str, window: str, agent: str, d: Decision, done: bool, now: float | None = None):
    """Каждое решение — строка в ``<данные>/autopilot.jsonl`` (0600); персональные данные замаскированы."""
    row = {"t": int(time.time() if now is None else now), "space": space, "window": window, "agent": agent,
           "kind": d.kind, "action": d.action, "rule": d.rule, "done": done,
           "target": injection_guard.mask_pii(codex_approve.public_text(d.target))[0][:200]}
    fd = os.open(Path(data) / LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


SELECTED = re.compile(r"^\s*[❯>›]\s*\S")


def press(tm, wid: str, what: tuple[str, str], pause: float = 0.25) -> bool:
    """Нажать в окне пространства: клавишу или пункт меню по номеру или тексту (стрелками до него и Enter).
    False — не вышло."""
    if what[0] == "key":
        tm.keys(wid, what[1])
        return True
    for _ in range(12):
        lines = tm.screen(wid, 60)
        at = next((i for i in reversed(range(len(lines))) if SELECTED.match(lines[i])), None)
        item = re.compile(rf"^\s*[❯>›]?\s*{int(what[1])}\.\s") if what[0] == "n" else None
        to = next((i for i in reversed(range(len(lines))) if (item.match(lines[i]) if item else what[1] in lines[i])),
                  None)
        if at is None or to is None:
            return False
        if at == to:
            tm.keys(wid, "Enter")
            return True
        tm.keys(wid, "Down" if to > at else "Up")
        time.sleep(pause)
    return False


def tick(spaces: list[tuple[str, object, str]], data: Path, seen: dict, *, notify: Callable[[str], None],
         chooser=None, pause: float = 0.25) -> list[Decision]:
    """Один проход: ``spaces`` — (имя, tmux пространства, его домашняя папка). Один вопрос решается один раз
    (``seen``: окно → отпечаток). Перед нажатием экран перечитывается: вопрос сменился — не нажимаем."""
    out = []
    for slug, tm, home in spaces:
        for w in tm.windows():
            wid, key = w["id"], (slug, w["id"])
            screen = "\n".join(tm.screen(wid, 60))
            d = decide(screen, root=home, cwd=str(w.get("path") or ""), chooser=chooser)
            if d is None:
                seen.pop(key, None)
                continue
            mark = (d.kind, d.action, d.target)
            if seen.get(key) == mark:
                continue
            seen[key] = mark
            done = False
            if d.press:
                again = decide("\n".join(tm.screen(wid, 60)), root=home, cwd=str(w.get("path") or ""), chooser=chooser)
                done = again == d and press(tm, wid, d.press, pause)
            log(data, slug, wid, str(w.get("harness") or w.get("agent") or "claude"), d, done)
            out.append(d)
            if d.action in ("refuse", "owner"):
                word = "отказал" if d.action == "refuse" else "нужен владелец пульта"
                notify(f"Автопилот пространства «{slug}»: {word} — {d.rule} ({d.kind}).")
    return out
