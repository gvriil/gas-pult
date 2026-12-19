"""Транскрипты Claude Code (``~/.claude/projects/<папка>/*.jsonl``): ответы, границы ходов, очистка для озвучки.

``home`` — папка Claude Code человека (``CLAUDE_CONFIG_DIR``, ``people.home_of``): его журналы — в ``<home>/projects``.
Без неё — ``~/.claude``, как раньше."""

from __future__ import annotations

import contextlib
import itertools
import json
import mmap
import os
import re
import shlex
import threading
import uuid
from collections import OrderedDict
from pathlib import Path

from gas_pult import secrets_guard, speech
from gas_pult.focus import guest_unmark
from gas_pult.uploads import shown as file_shown


def shown(text: str) -> str:
    """Текст для ленты: без пометок пульта агенту — «кто пишет» (focus.py) и «файл без подписи» (uploads.py)."""
    return file_shown(guest_unmark(text))

CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u25A0-\u25FF"
                   "\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


# Служебные вставки Claude Code в начале «сообщения человека»: вывод ! команды и /команды, напоминания, уведомления
# фоновых агентов и задач, письма другой сессии (``<agent-message>``), пометки к сводке после /compact. И вообще любой
# тег через дефис в самом начале (``<что-то-служебное>``) — человек так сообщения не начинает; ``<pasted_content>``
# (вставка текста) — не служебная.
SERVICE = re.compile(r"\s*<(bash-|local-command|command-|system-reminder|task-notification|agent-message"
                     r"|artifact-content|[a-z]+(?:-[a-z]+)+[\s/>])")


def is_service(text: str) -> bool:
    """Текст — служебная вставка Claude Code, а не слова человека."""
    return bool(SERVICE.match(str(text or "")))


# Записка пульта агенту (``<pult-note>…``): модель её читает, а лента — нет (тег через дефис — ``is_service``).
# Так пульт сам продолжает чат после сбоя, и человек видит только ответ.
NOTE = "pult-note"


def note(text: str) -> str:
    return f"<{NOTE}>{text}</{NOTE}>"


def is_note(text: str) -> bool:
    return str(text or "").lstrip().startswith(f"<{NOTE}>")


def is_filler(e: dict) -> bool:
    """«No response requested.» — это пишет сам Claude Code, когда поднимает чат с оборванным ответом (``--resume``), а
    не модель. Ответа здесь нет: в ленте его не показываем и ход законченным не считаем."""
    msg = e.get("message") or {}
    return (e.get("type") == "assistant" and msg.get("model") == "<synthetic>"
            and text_of(msg.get("content")).strip() == "No response requested.")


def is_real_prompt(entry: dict) -> bool:
    """Настоящий запрос пользователя, а не tool_result, ! команда, служебная вставка или сводка после /compact."""
    c = entry.get("message", {}).get("content")
    if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return False
    t = text_of(c).strip()
    if not t or entry.get("isMeta") or entry.get("isCompactSummary"):
        return False
    return not is_service(t)


def project_dir(path: str, home: Path | None = None) -> Path:
    """Так Claude Code называет каталог транскриптов папки проекта."""
    return (home / "projects" if home else CLAUDE_PROJECTS) / re.sub(r"[^A-Za-z0-9]", "-", path)


_cwds: dict[tuple, tuple[str, str]] = {}                    # (файл, mtime, размер) → (cwd первой записи, cwd последней)
CWD_SAMPLE = 32768                                          # сколько байт с начала и с конца журнала читаем


def _cwd_in(chunk: str, last: bool) -> str:
    found = ""
    for line in chunk.splitlines():
        if '"cwd"' not in line:
            continue
        with contextlib.suppress(ValueError, AttributeError):
            c = json.loads(line).get("cwd")
            if isinstance(c, str) and c:
                found = c
                if not last:
                    return found
    return found


def cwds_of(f: Path) -> tuple[str, str]:
    """``cwd`` первой и последней записи журнала (поле Claude Code): откуда начат разговор и где идёт сейчас. Читаем
    только начало и конец файла; результат помним по (файл, mtime, размер). Нет поля или файл не прочесть — ""."""
    try:
        st = f.stat()
    except OSError:
        return "", ""
    key = (str(f), st.st_mtime_ns, st.st_size)
    if key in _cwds:
        return _cwds[key]
    first = last = ""
    try:
        with open(f, "rb") as fh:
            head = fh.read(CWD_SAMPLE).decode("utf-8", "replace")
            first = _cwd_in(head, False)
            if st.st_size > CWD_SAMPLE:
                fh.seek(max(0, st.st_size - CWD_SAMPLE))
                tail = fh.read().decode("utf-8", "replace")
                last = _cwd_in(tail.split("\n", 1)[-1], True) or first
            else:
                last = _cwd_in(head, True) or first
    except OSError:
        return "", ""
    if len(_cwds) > 20000:
        _cwds.clear()
    _cwds[key] = (first, last)
    return first, last


def owns(f: Path, path: str) -> bool:
    """Журнал ``f`` — разговор папки ``path``. Claude Code называет каталог журналов, заменяя всё, кроме латиницы и
    цифр, на «-» (``project_dir``): «Корзина А» и «Корзина Б» — один каталог, и журналы смешались бы. Каждая запись
    несёт ``cwd``: разговор папки, если идёт в ней сейчас (последняя запись), а если ушёл в другое место —
    начат в ней (первая; ``cd`` в разговоре, перенос в соседнюю папку с тем же каталогом — не считается «ушёл»).
    Папка внутри ``path`` — тоже его. Нет поля — по каталогу, как раньше."""
    want = os.path.normpath(path)

    def hit(c: str) -> bool:
        n = os.path.normpath(c)
        return n == want or n.startswith(want + os.sep)
    first, last = cwds_of(f)
    if last and hit(last):
        return True
    if last and re.sub(r"[^A-Za-z0-9]", "-", os.path.normpath(last)) == re.sub(r"[^A-Za-z0-9]", "-", want):
        return False                                        # чат теперь в соседней папке с тем же каталогом журналов
    if first and hit(first):
        return True
    return not (first or last)


def transcripts(path: str, home: Path | None = None) -> list[Path]:
    return [f for f in sorted(project_dir(path, home).glob("*.jsonl")) if owns(f, path)]


SID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def valid_sid(sid) -> str:
    """id сессии Claude Code (uuid, метка окна ``@gas_pult_sid``) — только такой вид; иначе ""."""
    sid = str(sid or "").strip().lower()
    return sid if SID.match(sid) else ""


def resume_args(sid) -> str:
    """Продолжить разговор окна: свой журнал — ``--resume <id>`` (тот же id: без ``--fork-session`` Claude Code его
    не меняет); без метки — как раньше, ``--continue`` (последний разговор папки)."""
    sid = valid_sid(sid)
    return f" --resume {sid}" if sid else " --continue"


CLAUDE_ALIAS = re.compile(r"^(?:opus|sonnet|haiku|fable|opusplan|default)(?:\[1m\])?$")


def is_claude_model(model: str) -> bool:
    """Имя, которое понимает подписка: алиас («sonnet») или id «claude-…». «anthropic/claude-…» (OpenRouter) — нет."""
    return bool(CLAUDE_ALIAS.match(model)) or ("claude-" in model and "/" not in model)


def foreign_model(path: str, sid: str = "", home: Path | None = None, tail: int = 2 << 20) -> str:
    """Чужая модель (DeepSeek, GLM, OpenRouter…), которую Claude Code взял бы при продолжении разговора; "" — нет.

    Claude Code при ``--resume`` берёт модель из самого разговора — не только из последнего ответа, но и из записей о
    запросе и о смене модели: хватает одной неудачной попытки у другого поставщика. Смотрим последнюю запись каждого
    вида."""
    f = current(path, home, sid)
    if not f:
        return ""
    with open(f, "rb") as fh:
        start = max(0, fh.seek(0, 2) - tail)
        fh.seek(start)
        lines = fh.read().decode("utf-8", "replace").splitlines()[1 if start else 0:]
    seen: dict[str, str] = {}
    for line in reversed(lines):
        if '"model' not in line:                      # и "model", и "modelId"
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("isSidechain"):
            continue
        kind = e.get("type")
        if kind == "assistant":
            box = e.get("message")
            m = box.get("model") if isinstance(box, dict) else ""
        elif kind == "api-request":
            box = e.get("params")
            m = box.get("model") if isinstance(box, dict) else ""
        elif kind == "attachment":
            box = (e.get("attachment") or {}).get("identity")
            m = box.get("modelId") if isinstance(box, dict) else ""
        else:
            continue
        if isinstance(m, str) and m and not m.startswith("<"):
            seen.setdefault(kind, m)
        if len(seen) == 3:
            break
    return next((m for m in seen.values() if not is_claude_model(m)), "")


def default_claude_model(home: Path | None = None) -> str:
    """Модель Claude по умолчанию из ``settings.json`` этой учётки; нет или чужая — «sonnet»."""
    base = home or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        m = str(json.loads((base / "settings.json").read_text()).get("model") or "")
    except (OSError, ValueError, AttributeError):
        m = ""
    return m if is_claude_model(m) else "sonnet"


def subscription_flag(profile: str, path: str, sid: str = "", home: Path | None = None) -> str:
    """`` --model <модель>`` для продолжения по подписке разговора, который шёл у другого поставщика.

    Без него подписка получает чужое имя и отвечает «There's an issue with the selected model» (12.12). У других
    поставщиков не нужно: их ``ANTHROPIC_MODEL`` из настроек профиля сильнее. Разговор на Claude — "" (модель чата
    не трогаем)."""
    if profile not in ("", "claude") or not foreign_model(path, sid, home):
        return ""
    return f" --model {shlex.quote(default_claude_model(home))}"


GATEWAY_DROP = {"tool_addition", "tool_removal"}     # служебные блоки Claude Code (отложенные инструменты, ToolSearch)
TOOL_ID = re.compile(r"^[A-Za-z0-9_-]+$")             # id вызова инструмента, который примет Anthropic (и шлюзы)


def is_anthropic(target: str) -> bool:
    """Поставщик говорит на родном формате Anthropic (подписка или ключ Claude), а не через шлюз."""
    return target in ("", "claude")


def safe_tool_id(raw) -> str:
    """id вызова инструмента чужой модели → вид, который принимают все: Kimi пишет «functions.Read:0», Anthropic
    отвечает 400 («tool_use.id: String should match pattern», 14.12). Одинаковый вход — одинаковый выход: пара
    tool_use / tool_result остаётся связанной."""
    raw = str(raw)
    if TOOL_ID.match(raw):
        return raw
    import hashlib
    return "toolu_" + re.sub(r"[^A-Za-z0-9_-]", "_", raw)[:40] + "_" + hashlib.sha1(raw.encode()).hexdigest()[:8]


def _handoff_content(content, target: str = "gateway"):
    """Содержимое сообщения в формате, который примет ``target``. Всем: id вызовов инструментов — только
    ``[A-Za-z0-9_-]``. Не Anthropic: без блоков Claude Code, которых нет в общем формате Messages API
    (``tool_addition`` / ``tool_removal`` — убрать, ``tool_reference`` внутри ``tool_result`` — текстом).
    Вернёт (содержимое, менялось ли)."""
    if not isinstance(content, list):
        return content, False
    gateway = not is_anthropic(target)
    out, changed = [], False
    for b in content:
        if not isinstance(b, dict):
            out.append(b)
            continue
        if gateway and b.get("type") in GATEWAY_DROP:
            changed = True
            continue
        key = "id" if b.get("type") == "tool_use" else "tool_use_id" if b.get("type") == "tool_result" else ""
        if key and key in b and (fixed := safe_tool_id(b[key])) != b[key]:
            b, changed = {**b, key: fixed}, True
        if gateway and b.get("type") == "tool_result" and isinstance(b.get("content"), list):
            inner = []
            for x in b["content"]:
                if isinstance(x, dict) and x.get("type") == "tool_reference":
                    inner.append({"type": "text", "text": f"[инструмент: {x.get('tool_name') or x.get('name') or ''}]"})
                    changed = True
                else:
                    inner.append(x)
            b = {**b, "content": inner}
        out.append(b)
    return out, changed


def _gateway_content(content):
    """Совместимость: формат для шлюза не Anthropic (``_handoff_content``)."""
    return _handoff_content(content, "gateway")


def handoff_build(path: str, sid: str, home: Path | None = None, target: str = "gateway",
                  new_sid: str = "") -> tuple[str, str, Path] | None:
    """Журнал окна в формате, который примет ``target``, — без записи: (новый id, текст, куда класть) или ``None``,
    если менять нечего. Нужен, когда писать в папку журналов пульт не может (пространство клиента: писать может
    только его пользователь). Остальное — ``handoff_copy``."""
    sid = valid_sid(sid)
    src = current(path, home, sid) if sid else None
    if not src or not src.exists():
        return None
    target_sid = valid_sid(new_sid) or str(uuid.uuid4())
    dst, lines, any_changed = src.with_name(f"{target_sid}.jsonl"), [], False
    for raw in src.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if isinstance(e, dict):
            m = e.get("message")
            if isinstance(m, dict) and "content" in m:
                c, changed = _handoff_content(m["content"], target)
                if changed:
                    any_changed = True
                if changed and not c and m.get("role") == "system":
                    continue                    # служебная запись только из таких блоков — без неё
                if changed:
                    e = {**e, "message": {**m, "content": c}}
            if e.get("sessionId"):
                e["sessionId"] = target_sid
        lines.append(json.dumps(e, ensure_ascii=False))
    if not any_changed and not valid_sid(new_sid):
        return None
    return target_sid, "\n".join(lines) + "\n", dst


def handoff_copy(path: str, sid: str, home: Path | None = None, target: str = "gateway", new_sid: str = "") -> str:
    """Одно правило для любой смены поставщика (панель, бот, запасной, пробуждение): журнал окна — в формате, который
    примет ``target``. Чужие шлюзы не знают служебных блоков Claude Code (422 «unknown variant tool_definition»,
    07.12); Anthropic не принимает id инструментов чужих моделей (400, Kimi, 14.12). Менять нечего — "" (продолжаем
    тот же журнал, без дублей). Иначе рядом — ``<new_sid>.jsonl`` с исправленными записями, оригинал не трогаем.
    Вернёт новый id или ""."""
    built = handoff_build(path, sid, home, target, new_sid)
    if not built:
        return ""
    target_sid, text, dst = built
    tmp = dst.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, dst)
    return target_sid


def gateway_copy(path: str, sid: str, home: Path | None = None, new_sid: str = "") -> str:
    """Копия журнала для шлюза не Anthropic (OpenRouter, Z.ai, DeepSeek…) — ``handoff_copy`` с ``target="gateway"``."""
    return handoff_copy(path, sid, home, "gateway", new_sid)


def inside(f: Path, home: Path | None) -> bool:
    """Журнал лежит в своей папке Claude по realpath. Пространство или участник (``home``) мог положить ссылку на
    чужой файл (журнал владельца, ключи) — такой «журнал» пульт не читает (GAS-38, изоляция)."""
    if home is None:
        return True
    try:
        return f.resolve().is_relative_to(Path(home).resolve() / "projects")
    except OSError:
        return False


def readable(f: Path) -> bool:
    """Пульт может прочитать журнал. Журнал пространства без группы пульта (служба ``pult-share`` ещё не открыла его
    или права сбились) — не читаем, а не роняем панель ошибкой «Permission denied» (18.12)."""
    return os.access(f, os.R_OK)


def current(path: str, home: Path | None = None, sid: str = "") -> Path | None:
    """Журнал сессии. С ``sid`` (окно запущено с ``--session-id``) — ровно ``<sid>.jsonl`` в папке журналов (или в
    любой папке журналов этой папки Claude: окно могло сменить каталог); его ещё нет — None, а не чужой журнал.
    Без ``sid`` (старые окна) — как раньше, последний журнал папки. Ссылка наружу из своей папки Claude — None.
    Журнал, который пульту не прочесть (``readable``), — как будто его нет."""
    if sid := valid_sid(sid):
        f = project_dir(path, home) / f"{sid}.jsonl"
        if f.exists():
            return f if inside(f, home) and readable(f) else None
        base = home / "projects" if home else CLAUDE_PROJECTS
        f = next(iter(base.glob(f"*/{sid}.jsonl")), None)
        return f if f is not None and inside(f, home) and readable(f) else None
    files = [f for f in transcripts(path, home)                     # ``claude -p`` — не окно
             if inside(f, home) and readable(f) and not is_batch(f)]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


_batch: dict[str, bool] = {}                          # файл → запуск ``claude -p`` (точка входа не меняется)
BATCH = ("sdk-cli", "sdk-py", "sdk-ts")


def is_batch(f: Path, head: int = 65536) -> bool:
    """Журнал запуска ``claude -p`` / SDK (плановое задание без человека): ``entrypoint`` первой записи, где он есть.
    Журнал без такой записи (ещё пустой) — не запуск: решим, когда появится."""
    key = str(f)
    if key in _batch:
        return _batch[key]
    try:
        with open(f, "rb") as fh:
            chunk = fh.read(head).decode("utf-8", "replace")
    except OSError:
        return False
    for line in chunk.splitlines():
        if '"entrypoint"' not in line:
            continue
        try:
            ep = json.loads(line).get("entrypoint")
        except ValueError:
            continue
        if ep:
            if len(_batch) > 5000:
                _batch.clear()
            _batch[key] = ep in BATCH
            return _batch[key]
    return False


def follow(path: str, home: Path | None, sid: str, taken: set[str]) -> str:
    """``/clear`` в Claude Code начинает новый журнал с новым id. Окно с меткой ``sid`` — единственное в этой папке
    (``taken`` — метки других окон папки; есть окно без метки — не вызывать): более новый журнал папки, ничей, —
    продолжение этого окна. Возвращает id, на который перенести метку, иначе ""."""
    sid = valid_sid(sid)
    if not sid:
        return ""
    own = project_dir(path, home) / f"{sid}.jsonl"
    try:
        mine = own.stat().st_mtime
    except OSError:
        return ""                                   # своего журнала ещё нет (новая сессия до первого сообщения)
    newer = [f for f in transcripts(path, home)                 # плановый ``claude -p`` в той же папке — не /clear
             if f.stem != sid and f.stem not in taken and valid_sid(f.stem) and f.stat().st_mtime > mine
             and not is_batch(f)]
    return max(newer, key=lambda p: p.stat().st_mtime).stem if newer else ""


def owner(f: Path, first: bool = False) -> str:
    """Чей это разговор для Claude Code: id аккаунта из последней (``first`` — первой) записи ``session-owner``.
    Вход по ключу — одно и то же слово для любого ключа. Записи нет (старый журнал) — ""."""
    mark = b'"session-owner"'
    try:
        with open(f, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as m:
            at = m.find(mark) if first else m.rfind(mark)
            while at >= 0:
                a, z = m.rfind(b"\n", 0, at) + 1, m.find(b"\n", at)
                with contextlib.suppress(ValueError, AttributeError):
                    r = json.loads(m[a:z if z >= 0 else len(m)])
                    if r.get("type") == "session-owner" and r.get("accountUuid"):
                        return str(r["accountUuid"])
                at = m.find(mark, at + 1) if first else m.rfind(mark, 0, a)
    except (OSError, ValueError):                       # пустой файл mmap не открывает
        pass
    return ""


def account_copy(path: str, old: str, new: str, home: Path | None = None) -> bool:
    """Журнал ``new`` — копия ``old``, которую Claude Code сделал для другого аккаунта («Copy to … and continue»):
    записи помнят прежний разговор (``forkedFrom``), а владелец — другой. У ветки (``/branch``) владелец тот же, у
    нового разговора (``/clear``) нет ``forkedFrom`` — это другие чаты."""
    old, new = valid_sid(old), valid_sid(new)
    if not old or not new or old == new:
        return False
    src, dst = current(path, home, old), current(path, home, new)
    if not src or not dst:
        return False
    try:
        with open(dst, encoding="utf-8", errors="replace") as fh:
            head = next((x for x in itertools.islice(fh, 400) if '"forkedFrom"' in x), "")
        came = str((json.loads(head).get("forkedFrom") or {}).get("sessionId") or "") if head else ""
    except (OSError, ValueError, AttributeError):
        return False
    was, now = owner(src), owner(dst, first=True)
    return came == old and bool(was and now) and was != now


def clean(md: str) -> str:
    """Markdown → текст для синтеза речи: код и разделители таблиц не читаются, ссылки — подписью или «ссылка»."""
    md = re.sub(r"```.*?```", " Блок кода пропущен. ", md, flags=re.S)
    md = re.sub(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", "", md, flags=re.M)
    md = md.replace("|", ", ")
    md = speech.links(md)                       # ссылки — «ссылка», пути — по имени файла
    md = re.sub(r"[`*_#>\\]", "", md)
    md = EMOJI.sub("", md)                      # эмодзи и стрелки синтез читает словами («треугольник вправо»)
    md = re.sub(r"[ \t]+", " ", md)
    return re.sub(r"\n{2,}", "\n", md).strip()


class Turns:
    """Собирает текст ответа Claude из записей транскрипта и отдаёт его целиком на end_turn."""

    def __init__(self):
        self.buf: list[str] = []

    def feed(self, e: dict) -> str | None:
        if e.get("isSidechain") or is_filler(e):            # субагенты — не ответ пользователю
            return None
        if e.get("type") == "user" and (is_real_prompt(e) or is_note(text_of((e.get("message") or {}).get("content")))):
            self.buf = []                   # записка пульта после сбоя — тоже новый ход: ошибку с ответом не шлём
        elif e.get("type") == "assistant":
            msg = e.get("message") or {}
            if t := text_of(msg.get("content")).strip():
                self.buf.append(t)
            if msg.get("stop_reason") == "end_turn":
                text, self.buf = "\n\n".join(self.buf), []
                return text if re.search(r"\w", text) else None   # «.» и пустые ходы — не шлём
        return None


class Tail:
    """Дочитывает новые целые строки jsonl; недописанную строку дочитает в следующий раз.

    Старое не пересылаем. Файлы, которые уже лежали в папке, когда её увидели впервые, читаем с конца; с начала —
    только файл, появившийся позже (новая сессия), или маленький свежий — сессия, открытая вместе с окном. Время
    изменения (ctime) старого журнала ничего не значит: его меняет любая запись или chmod — по нему 31.10 бот принял
    журналы на 11–18 МБ за новые и переслал всю переписку (>170 сообщений, 429). Файл подменили или укоротили —
    тоже с конца."""

    FRESH = 64 * 1024                                       # «свежая сессия» при первом взгляде на папку — до 64 КБ

    def __init__(self, started: float = 0.0):
        self.offsets: dict[Path, int] = {}
        self.inodes: dict[Path, int] = {}
        self.folders: set[str] = set()
        self.started = started

    def track(self, f: Path, from_start: bool):
        if f not in self.offsets:
            st = f.stat()
            self.offsets[f], self.inodes[f] = (0 if from_start else st.st_size), st.st_ino

    def watch(self, folder: str, files: list[Path]):
        """Файлы папки: первый взгляд на папку — всё с конца (кроме маленьких свежих), потом новые — с начала."""
        first = folder not in self.folders
        self.folders.add(folder)
        for f in files:
            if f not in self.offsets:
                st = f.stat()
                self.track(f, not first or (st.st_size < self.FRESH and st.st_mtime > self.started))

    def read(self, f: Path):
        st = f.stat()
        if st.st_ino != self.inodes.get(f, st.st_ino) or st.st_size < self.offsets[f]:   # подменили / укоротили
            self.offsets[f], self.inodes[f] = st.st_size, st.st_ino
            return
        with open(f, "rb") as fh:
            fh.seek(self.offsets[f])
            chunk = fh.read()
        cut = chunk.rfind(b"\n") + 1
        self.offsets[f] += cut
        for line in chunk[:cut].decode("utf-8", "replace").splitlines():
            try:
                yield json.loads(line)
            except ValueError:
                pass


PASTED = re.compile(r"</?pasted_content[^>]*>")
BLOCKED = "UserPromptSubmit operation blocked by hook"


def revision(path: str, home: Path | None = None, sid: str = "") -> str:
    """Отпечаток журнала сессии (файл, размер, время) — изменился ли журнал с прошлого раза; ``sid`` — ``current``."""
    f = current(path, home, sid)
    if not f:
        return ""
    st = f.stat()
    return f"{f.stem[:8]}-{st.st_size}-{st.st_mtime_ns}"


class _Feed:
    """Разбор журнала для ``history`` по строкам: состояние между запросами — чтобы дочитывать только хвост файла.

    ``offset`` — до какого байта файл уже разобран (только полные строки), ``ino`` и ``tail`` (последние байты до
    ``offset``) — тот ли это файл: подменили, укоротили или переписали — разбор заново."""

    TAIL = 64

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.items: list[dict] = []
        self.queue: list[tuple[str, dict | None]] = []   # очередь Claude Code: (текст как в журнале, пузырь или None)
        self.seen: set[int] = set()                      # пузыри очереди, к которым уже пришёл ``queued_command``
        self.cut = False                                 # была служебная вставка — следующий ответ Claude отдельно
        self.ino, self.offset, self.tail = 0, 0, b""

    def line(self, data: bytes):
        try:
            e = json.loads(data.decode("utf-8", "replace"))
        except ValueError:
            return
        if not isinstance(e, dict):
            return
        if e.get("isSidechain"):
            return
        ts = e.get("timestamp", "")[:16].replace("T", " ")
        kind = e.get("type")
        if kind == "queue-operation":
            op, raw = e.get("operation"), str(e.get("content") or "")
            if op == "enqueue":
                it = None
                if raw.strip() and not is_service(raw):
                    text = shown(secrets_guard.redact(PASTED.sub("", raw).strip())[0])  # ключ — не показываем
                    it = {"role": "user", "text": text, "ts": ts, "queued": "wait"}
                    self.items.append(it)
                self.queue.append((raw, it))
            elif op == "dequeue" and self.queue:
                # взят следующим ходом: дальше будет обычная запись ``user`` (или /команда, или блок хука)
                _, it = self.queue.pop(0)
                if it is not None and it.get("queued") == "wait" and it in self.items:
                    self.items.remove(it)
                self.cut = self.cut or it is None
            elif op == "remove":
                k = next((n for n, (r, _) in enumerate(self.queue) if r == raw), None)
                if k is not None:
                    _, it = self.queue.pop(k)
                    if it is not None and it.get("queued") == "wait":
                        it["queued"] = "read"   # отдан по ходу работы (absorbed_mid_turn)
        elif kind == "system" and BLOCKED in str(e.get("content", "")):
            # хук скрытия секретов остановил сообщение (secrets_guard): в чате — его пояснение, а не «в очереди»
            why = str(e["content"]).split(BLOCKED, 1)[1].lstrip(" :\n")
            w = next((x for x in reversed(self.items) if x.get("queued") == "wait"), None)
            if w:
                self.items.remove(w)
            self.items.append({"role": "assistant", "text": why, "ts": ts, "note": "blocked"})
        elif kind == "attachment" and (e.get("attachment") or {}).get("type") == "queued_command":
            a = e["attachment"]
            raw = str(a.get("prompt", ""))
            if a.get("commandMode", "prompt") != "prompt" or is_service(raw):
                self.cut = True                      # уведомление агента или задачи — не сообщение человека
                return
            text = shown(PASTED.sub("", raw).strip())
            q = next((x for x in reversed(self.items) if x.get("queued") in ("wait", "read") and id(x) not in self.seen
                      and x["text"] == text), None)
            if q:
                q["queued"] = "read"
                self.seen.add(id(q))
            elif text:
                self.items.append({"role": "user", "text": text, "ts": ts, "queued": "read"})
                self.seen.add(id(self.items[-1]))
        elif kind == "user" and is_real_prompt(e):
            text = shown(PASTED.sub("", text_of(e["message"]["content"])).strip())   # пометка пульта — не слова
            # очередь, которую Claude взял обычным ходом, — не дублируем
            self.items = [x for x in self.items if not (x.get("queued") == "wait" and x["text"] == text)]
            self.items.append({"role": "user", "text": text, "ts": ts})
        elif kind == "user" and not e.get("isMeta") and (e.get("isCompactSummary") or is_service(
                text_of((e.get("message") or {}).get("content")).strip())):
            self.cut = True                          # ответ на уведомление агента — не продолжение прежнего ответа
        elif e.get("type") == "assistant" and not is_filler(e) and (
                t := text_of((e.get("message") or {}).get("content")).strip()):
            err = bool(e.get("isApiErrorMessage"))     # ошибка Claude Code — отдельной репликой с пометкой
            if self.items and self.items[-1]["role"] == "assistant" and not self.cut and not err:
                self.items[-1]["text"] += "\n\n" + t
            else:
                self.items.append({"role": "assistant", "text": t, "ts": ts, **({"error": 1} if err else {})})
            self.cut = err

    BLOCK = 4 << 20       # читаем кусками: журнал в 170 МБ целиком занимал ~360 МБ памяти на разбор (штаб 23.11, OOM)

    def update(self, f: Path):
        """Дочитать файл с ``offset``: только полные строки; последняя без перевода строки — если это уже целый JSON.
        Файл читается кусками по ``BLOCK``: память на разбор не растёт с размером журнала."""
        with open(f, "rb") as fh:
            st = os.fstat(fh.fileno())
            if self.offset:
                fh.seek(max(0, self.offset - len(self.tail)))
                same = st.st_ino == self.ino and st.st_size >= self.offset and fh.read(len(self.tail)) == self.tail
                if not same:                               # подменили / укоротили / переписали — заново
                    self.reset()
            fh.seek(self.offset)
            self.ino = st.st_ino
            carry = b""
            while True:
                block = fh.read(self.BLOCK)
                if not block:
                    break
                buf = carry + block
                cut = buf.rfind(b"\n") + 1
                self._take(buf[:cut])
                carry = buf[cut:]
        if carry.strip():
            try:
                json.loads(carry.decode("utf-8", "replace"))
                self._take(carry)                          # целая запись без перевода строки — разбираем сразу
            except ValueError:
                pass                                       # запись ещё пишется — дочитаем в следующий раз

    def _take(self, data: bytes):
        """Разобрать полные строки ``data`` и сдвинуть ``offset`` и ``tail``."""
        if not data:
            return
        for raw in data.split(b"\n"):
            self.line(raw)
        self.offset += len(data)
        self.tail = (self.tail + data[-self.TAIL:])[-self.TAIL:]


_FEEDS: OrderedDict[str, _Feed] = OrderedDict()           # разобранные журналы: путь → состояние (последние FEEDS)
_FEEDS_LOCK = threading.Lock()
FEEDS = 16


def _feed(f: Path) -> _Feed:
    key = str(f)
    with _FEEDS_LOCK:
        fd = _FEEDS.pop(key, None) or _Feed()
        _FEEDS[key] = fd
        while len(_FEEDS) > FEEDS:
            _FEEDS.popitem(last=False)
    return fd


def history(path: str, limit: int = 30, before: int | None = None,
            home: Path | None = None, sid: str = "", file: Path | None = None) -> tuple[list[dict], bool]:
    """Переписка сессии из последнего транскрипта папки: [{i, role, text, ts, queued?}], есть ли раньше.

    Ответ Claude — весь текст хода до следующего запроса человека (как в чате), субагенты пропускаются.
    Сообщение, отправленное, пока Claude занят, Claude Code ставит в очередь (``queue-operation``: ``enqueue``) и
    либо отдаёт по ходу работы (``remove`` + ``attachment: queued_command``) — показываем с пометкой ``queued`` =
    "read" (прочитано по ходу работы), — либо берёт следующим ходом (``dequeue``, затем обычная запись ``user``) —
    тогда это обычное сообщение. Пока ни того ни другого — ``queued`` = "wait" (ещё в очереди). Очередь — по порядку:
    ``dequeue`` без текста берёт самое старое. Уведомления фоновых агентов и задач, письма других сессий и прочие
    служебные вставки (``is_service``) идут той же очередью, но сообщениями человека не показываются.
    """
    f = file or current(path, home, sid)          # ``file`` — журнал завершённой сессии без окна («Проекты»)
    if not f:
        return [], False
    fd = _feed(f)
    with fd.lock:                                   # журнал дочитывается с прошлого места, а не разбирается заново
        fd.update(f)
        items = fd.items
        end = len(items) if before is None else max(0, min(before, len(items)))
        start = max(0, end - limit)
        return [{**it, "i": n} for n, it in enumerate(items[start:end], start)], start > 0


TOOLS = {"Bash": "команда", "Read": "читает", "Edit": "правит", "MultiEdit": "правит", "Write": "пишет",
         "Grep": "ищет", "Glob": "ищет файлы", "WebFetch": "открывает", "WebSearch": "ищет в сети",
         "Task": "поручил агенту", "Agent": "поручил агенту", "TodoWrite": "план"}


def preview(path: str, tail: int = 262144, home: Path | None = None, sid: str = "") -> str:
    """Одна строка о том, что сейчас в сессии: последний ответ Claude, его действие или ваш запрос.

    Читается только хвост журнала (``tail`` байт) — дёшево даже при опросе раз в 3 секунды.
    """
    f = current(path, home, sid)
    if not f:
        return ""
    with open(f, "rb") as fh:
        start = max(0, fh.seek(0, 2) - tail)
        fh.seek(start)
        lines = fh.read().decode("utf-8", "replace").splitlines()[1 if start else 0:]   # первая строка хвоста — обрывок
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("isSidechain") or is_filler(e):
            continue
        content, found = (e.get("message") or {}).get("content"), ""
        if e.get("type") == "assistant":
            found = _line(text_of(content))
            use = next((b for b in content or [] if isinstance(b, dict) and b.get("type") == "tool_use"), None)
            if not found and use:
                arg = use.get("input") or {}
                what = (arg.get("description") or arg.get("command") or arg.get("file_path") or arg.get("pattern")
                        or arg.get("url") or arg.get("query") or "")
                verb = TOOLS.get(use.get("name", ""), use.get("name", "").split("__")[-1])
                found = _line(f"{verb[:1].upper()}{verb[1:]}: {what}" if what else verb)
        elif e.get("type") == "user" and is_real_prompt(e) and not text_of(content).startswith("[Request interrupted"):
            found = _line("Вы: " + shown(PASTED.sub("", text_of(content)).strip()))
        if found:
            return found
    return preview(path, 16 * tail, home, sid) if start and tail < FAR else ""


FAR = 4 << 20              # байт: ответа нет в обычном хвосте — смотрим до этого предела (служебные записи 2.1.350)


def last_model(path: str, tail: int = 262144, home: Path | None = None, sid: str = "") -> str:
    """На какой модели ответил Claude в последний раз — поле ``message.model`` в журнале (хвост ``tail`` байт).

    Запасной источник, когда в строке статуса Claude Code нет «🤖 …»: id как есть (claude-opus-5-5, glm-5.3…),
    подпись для людей — ``model_title``.
    """
    f = current(path, home, sid)
    if not f:
        return ""
    with open(f, "rb") as fh:
        start = max(0, fh.seek(0, 2) - tail)
        fh.seek(start)
        lines = fh.read().decode("utf-8", "replace").splitlines()[1 if start else 0:]
    for line in reversed(lines):
        if '"model"' not in line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        m = (e.get("message") or {}).get("model") if e.get("type") == "assistant" and not e.get("isSidechain") else ""
        if m and not m.startswith("<"):              # «<synthetic>» — служебные ответы Claude Code, не модель
            return m
    return last_model(path, 16 * tail, home, sid) if start and tail < FAR else ""


def model_title(model_id: str) -> str:
    """claude-opus-5-5 → «Opus 5.5», claude-sonnet-4-5-20250929 → «Sonnet 4.5»; чужие id — как есть."""
    m = re.match(r"claude-(opus|sonnet|haiku|fable)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$", model_id)
    if not m:
        return model_id
    return f"{m.group(1).capitalize()} {m.group(2)}" + (f".{m.group(3)}" if m.group(3) else "")


def _line(text: str, limit: int = 140) -> str:
    """Первая содержательная строка без разметки Markdown и эмодзи."""
    for raw in text.splitlines():
        t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)                 # ссылка → подпись
        t = re.sub(r"^\s*(#+|>|[-+*](?=\s))\s*", "", t)               # заголовок, цитата, пункт списка
        t = EMOJI.sub("", re.sub(r"[`*]", "", t).replace("|", " "))     # «#» и «_» в адресах не трогаем
        t = re.sub(r"\s+", " ", t).strip(" :-")
        if re.search(r"\w", t):                        # строки из одних знаков («·», «---») пропускаем
            return t[:limit]
    return ""


def last_answer(path: str, home: Path | None = None, sid: str = "") -> str:
    """Последний полный ответ Claude в сессии (для «💬 Последний ответ»); без ``sid`` — в последнем журнале папки."""
    f = current(path, home, sid)
    if not f:
        return ""
    entries = []
    with open(f, encoding="utf-8") as fh:
        for line in fh:
            try:
                entries.append(json.loads(line))
            except ValueError:
                pass
    parts = []
    for e in reversed(entries):
        if e.get("isSidechain") or is_filler(e):
            continue
        if e.get("type") == "assistant":
            if t := text_of(e.get("message", {}).get("content")).strip():
                parts.append(t)
        elif e.get("type") == "user" and is_real_prompt(e) and parts:
            break
    return "\n\n".join(reversed(parts))
