"""«Инструкции» на трёх уровнях — пространство → проект → чат (владелец 19.12: «описание и файл, который определяет
контекст»). Здесь — хранилище и сборка; доставка агенту — блоки в ``CLAUDE.md`` и ``GEMINI.md`` папки проекта
(``apply_folder``): Claude Code и Antigravity (``agy``) читают их при каждом запуске чата (проверено: ``agy`` берёт
``AGENTS.md`` и ``GEMINI.md`` из рабочей и родительских папок, отчёт 08.12).

Уровень хранит текст (описание) и файлы-контекст (md, txt, pdf, docx…): пульт сам вынимает из файла текст
(``doctext.extract``) и кладёт в ``<данные>/instructions/<уровень>/<хэш ключа>/`` (0600). Исходный файл не храним —
только текст. Размеры ограничены: описание ``TEXT_MAX``, файл ``FILE_RAW`` байт и ``FILE_CHARS`` знаков текста,
``FILES_MAX`` файлов на уровень, вся сборка — ``LIMIT`` знаков (длиннее — обрезается с пометкой).

Блок в ``CLAUDE.md`` / ``GEMINI.md`` стоит между метками ``BEGIN`` и ``END`` (``<!-- lagoda:instructions -->``);
остальной текст файла (инструкции, написанные человеком) не трогаем. Пусто — блок убираем. Только стандартная
библиотека (``doctext`` — наш модуль).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from gas_pult import doctext
from gas_pult.config import write_private

LEVELS = ("space", "project", "chat")
TITLES = {"space": "Пространство", "project": "Проект", "chat": "Чат"}
TEXT_MAX = 8000                                 # знаков описания на уровень
FILE_RAW = 3 * 1024 * 1024                      # байт: загружаемый файл
FILE_CHARS = 60_000                             # знаков текста одного файла
FILES_MAX = 6                                   # файлов на уровень
LIMIT = 40_000                                  # знаков во всей сборке
PLAIN = {".md", ".markdown", ".txt", ".text", ".csv", ".json", ".yaml", ".yml", ".log"}
BEGIN, END = "<!-- lagoda:instructions -->", "<!-- /lagoda:instructions -->"
BLOCK = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", re.S)
BAD_NAME = re.compile(r"[\x00-\x1f\x7f/\\]+")


def root(data: Path) -> Path:
    return Path(data) / "instructions"


def _dir(data: Path, level: str, key: str) -> Path:
    if level not in LEVELS or not str(key or "").strip():
        raise ValueError("неизвестный уровень инструкций")
    return root(data) / level / hashlib.sha1(str(key).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _meta(d: Path) -> dict:
    with contextlib.suppress(OSError, ValueError):
        m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        if isinstance(m, dict):
            return {"text": str(m.get("text") or ""), "files": [x for x in m.get("files") or [] if isinstance(x, dict)]}
    return {"text": "", "files": []}


def get(data: Path, level: str, key: str) -> dict:
    """{text, files:[{id, name, size, chars, at}]} — без текста файлов (он большой)."""
    m = _meta(_dir(data, level, key))
    keys = ("id", "name", "size", "chars", "at")
    return {"text": m["text"], "files": [{k: f.get(k) for k in keys} for f in m["files"]]}


def _save(d: Path, m: dict):
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_private(d / "meta.json", json.dumps(m, ensure_ascii=False))


def set_text(data: Path, level: str, key: str, text) -> dict:
    t = str(text or "").replace("\r\n", "\n").strip()
    if len(t) > TEXT_MAX:
        raise ValueError(f"описание длиннее {TEXT_MAX} знаков — сократите или загрузите файлом")
    d = _dir(data, level, key)
    m = _meta(d)
    m["text"] = t
    if t or m["files"]:
        _save(d, m)
    else:
        shutil.rmtree(d, ignore_errors=True)
    return get(data, level, key)


def _clean_name(name: str) -> str:
    n = BAD_NAME.sub(" ", os.path.basename(str(name or "")) or "файл").strip().lstrip(".") or "файл"
    return n[:100]


def add_file(data: Path, level: str, key: str, name: str, raw: bytes) -> dict:
    """Файл-контекст: текст вынимаем сразу; тип не умеем или текста нет — отказ с понятной причиной."""
    d = _dir(data, level, key)
    m = _meta(d)
    if len(m["files"]) >= FILES_MAX:
        raise ValueError(f"файлов на уровне не больше {FILES_MAX} — уберите ненужный")
    if len(raw) > FILE_RAW:
        raise ValueError(f"файл больше {FILE_RAW // 1048576} МБ — сократите или разбейте")
    name = _clean_name(name)
    ext = Path(name).suffix.lower()
    if ext in PLAIN:
        text = raw.decode("utf-8", "replace")
    elif ext in doctext.OFFICE or ext == ".pdf":
        tmp = root(data) / ".tmp" / f"{uuid.uuid4().hex}{ext}"
        tmp.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            tmp.write_bytes(raw)
            text, _ = doctext.extract(tmp)
        except Exception as e:                      # битый архив или pdf — понятный отказ, а не 500
            raise ValueError(f"не смог прочитать «{name}»: {str(e)[:80] or 'файл повреждён'}") from None
        finally:
            tmp.unlink(missing_ok=True)
    else:
        raise ValueError("подходят файлы md, txt, pdf, docx (и csv, json, xlsx, pptx, odt)")
    text = text.replace("\x00", "").strip()
    if not text:
        raise ValueError(f"в «{name}» нет текста (скан без текста не читаем)")
    cut = len(text) > FILE_CHARS
    text = text[:FILE_CHARS] + ("\n… [файл обрезан]" if cut else "")
    fid = uuid.uuid4().hex[:10]
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_private(d / f"{fid}.txt", text)
    rec = {"id": fid, "name": name, "size": len(raw), "chars": len(text), "at": int(time.time())}
    m["files"].append(rec)
    _save(d, m)
    return rec


def remove_file(data: Path, level: str, key: str, fid: str):
    d = _dir(data, level, key)
    m = _meta(d)
    keep = [f for f in m["files"] if f.get("id") != fid]
    if len(keep) == len(m["files"]):
        raise LookupError("такого файла нет — обновите список")
    (d / f"{re.sub(r'[^0-9a-f]', '', str(fid))}.txt").unlink(missing_ok=True)
    m["files"] = keep
    if m["text"] or keep:
        _save(d, m)
    else:
        shutil.rmtree(d, ignore_errors=True)


def _section(title: str, m: dict, d: Path, text: str | None = None) -> str:
    body = (m["text"] if text is None else text).strip()
    parts = [f"### {title}\n{body}"] if body else []
    for f in m["files"]:
        with contextlib.suppress(OSError):
            t = (d / f"{f['id']}.txt").read_text(encoding="utf-8").strip()
            parts.append(f"### {title}: файл «{f['name']}»\n{t}")
    return "\n\n".join(parts)


def compose(data: Path, levels: list[tuple[str, str]], project_text: str | None = None) -> str:
    """Сборка по порядку (пространство → проект → чат): ``levels`` — [(уровень, ключ)]. ``project_text`` — описание
    проекта, если оно лежит не здесь, а в самом ``CLAUDE.md`` (``GEMINI.md`` его не читает — копируем в сборку)."""
    out = []
    for level, key in levels:
        if not key:
            continue
        d = _dir(data, level, key)
        m = _meta(d)
        s = _section(TITLES[level], m, d, project_text if level == "project" and project_text is not None else None)
        if s:
            out.append(s)
    text = "\n\n".join(out)
    return text[:LIMIT] + ("\n… [инструкции обрезаны по размеру]" if len(text) > LIMIT else "")


def merge_block(existing: str, composed: str) -> str:
    """Файл ``existing`` с блоком ``composed`` между метками: блок есть — обновляем, нет — дописываем в конец,
    ``composed`` пусто — блок убираем. Остальное не трогаем."""
    rest = BLOCK.sub("", existing)
    if not composed.strip():
        return rest.rstrip("\n") + "\n" if rest.strip() else ""
    head = "## Инструкции (задаются в Лагоде: пространство → проект → чат; правьте там, не здесь)"
    block = (f"{BEGIN}\n{head}\n"
             f"{composed.strip()}\n{END}\n")
    if BEGIN in existing:                            # блок на прежнем месте
        return BLOCK.sub(lambda _m: block, existing, count=1)
    return (rest.rstrip("\n") + "\n\n" if rest.strip() else "") + block


def apply_folder(folder: Path, blocks: dict[str, str]) -> list[str]:
    """Блоки ``{имя файла: текст}`` — в ``CLAUDE.md`` и ``GEMINI.md`` папки. Возвращает, какие файлы изменены. Пусто и
    файла нет — ничего не создаём; ``GEMINI.md``, где был один наш блок, после очистки удаляется."""
    done = []
    for n, composed in blocks.items():
        f = Path(folder) / n
        old = ""
        with contextlib.suppress(OSError):
            old = f.read_text(encoding="utf-8")
        new = merge_block(old, composed)
        if new == old:
            continue
        if not new:
            if n != "CLAUDE.md":
                f.unlink(missing_ok=True)
            else:
                f.write_text("", encoding="utf-8")
            done.append(n)
            continue
        tmp = f.with_name(f".{n}.{os.getpid()}.part")
        tmp.write_text(new, encoding="utf-8")
        os.replace(tmp, f)
        done.append(n)
    return done


def split_own(text: str) -> str:
    """Текст файла без нашего блока — то, что написал человек (``CLAUDE.md`` → описание проекта для ``GEMINI.md``)."""
    return BLOCK.sub("", text).strip()


def has(data: Path, level: str, key: str) -> bool:
    """На уровне есть что-то (описание или файл)."""
    m = _meta(_dir(data, level, key))
    return bool(m["text"] or m["files"])


# Команда в пространство: home пространства закрыт для пульта (0700), файлы папки правит только его команда.
# Скрипт самодостаточный (стандартная библиотека Python 3): ставит блок в один файл так же, как ``merge_block``.
# ``{{OWN}}`` в блоке — то, что человек написал сам в ``CLAUDE.md`` папки (описание проекта; нужно для ``GEMINI.md``).
# Текст — zlib+base64: в команду tmux попадают только буквы, цифры, «+», «/», «=».
TENANT_PY = r"""
import base64, os, re, sys, zlib
path, name, blob = sys.argv[1], sys.argv[2], sys.argv[3]
comp = zlib.decompress(base64.b64decode(blob)).decode("utf-8").strip()
B, E = "<!-- lagoda:instructions -->", "<!-- /lagoda:instructions -->"
rx = re.compile(re.escape(B) + r".*?" + re.escape(E) + r"\n?", re.S)
def read(n):
    f = os.path.join(path, n)
    return open(f, encoding="utf-8").read() if os.path.exists(f) else ""
own = rx.sub("", read("CLAUDE.md")).strip()
comp = comp.replace("### Проект\n{{OWN}}", ("### Проект\n" + own) if own else "").replace("{{OWN}}", own).strip()
old = read(name)
rest = rx.sub("", old)
if not comp:
    new = (rest.rstrip("\n") + "\n") if rest.strip() else ""
else:
    head = "## Инструкции (задаются в Лагоде: пространство → проект → чат; правьте там, не здесь)"
    blk = B + "\n" + head + "\n" + comp + "\n" + E + "\n"
    pre = (rest.rstrip("\n") + "\n\n") if rest.strip() else ""
    new = rx.sub(lambda m: blk, old, count=1) if B in old else pre + blk
if new != old:
    f = os.path.join(path, name)
    if not new and name != "CLAUDE.md":
        os.path.exists(f) and os.remove(f)
    else:
        tmp = f + ".part"
        open(tmp, "w", encoding="utf-8").write(new)
        os.replace(tmp, f)
"""


def tenant_script(path: str, name: str, composed: str) -> str:
    """Команда оболочки пространства: блок ``composed`` — в файл ``name`` папки ``path`` (пусто — блок убрать)."""
    import base64
    import shlex
    import zlib
    code = base64.b64encode(TENANT_PY.encode("utf-8")).decode()
    blob = base64.b64encode(zlib.compress(composed.encode("utf-8"), 9)).decode()
    return f'python3 -c "$(printf %s {code} | base64 -d)" {shlex.quote(path)} {shlex.quote(name)} {blob}'
