"""Сессии демо-пространства по-человечески (задача 32): своя папка, «Закрыть» / «Продолжить» / «Удалить» в корзину.

У каждой сессии пространства — своя папка ``home/projects/<имя>``: там её файлы, а журнал разговора Claude Code — в
``config/claude/projects/<папка>`` (его читает пульт через группу ``pult-ro``).

- **Закрыть** — агент выходит штатно, окно закрывается; папка и журнал остаются. Сессия — в списке «Закрытые».
- **Продолжить** — новое окно в той же папке: ``claude --continue`` (тот же разговор), черновик из поля ввода —
  обратно в поле.
- **Удалить** — папка сессии и её журнал уходят в корзину пространства ``trash/sessions/<время>__<папка>``;
  ``KEEP_DAYS`` дней их можно восстановить, потом — удаляются навсегда.

Пульт работает от своего пользователя и писать в пространство не может: все действия с папками — командой оболочки
от пользователя пространства, внутри его песочницы, через его tmux (``tmux run-shell``; ``sudo`` пускает только tmux).
Имена папок — только из ``folder_name``, в команду — через ``shlex.quote``.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import time
from pathlib import Path

from gas_pult import tenants, transcripts

KEEP_DAYS = 30                            # как корзина чатов владельца (chat_trash.KEEP_DAYS)
NAME_MAX = 60
TRASH = "sessions"                        # trash/sessions/<время>__<папка>
MTIME = ".mtime"                          # рядом с записью корзины проектов: прежнее время папки (для «Вернуть»)
CHAT_TRASH = "chats"                      # trash/chats/<время>__<id чата>: журнал и «.meta» (папка, название)
CHAT_ID = re.compile(r"^\d{8}-\d{6}__[0-9a-f-]{36}$")
JOURNAL = ".journal"                      # журнал разговора внутри записи корзины
TRASH_ID = re.compile(r"^\d{8}-\d{6}__[^/\x00]+$")
RETURNED = re.compile(r"' returned \d+$")
DISK_FULL = "В пространстве закончилось место (лимит диска). Удалите лишние сессии или файлы — или попросите владельца."


def folder_name(name: str) -> str:
    """Имя сессии → имя папки: кириллица и пробелы можно; без «/», управляющих знаков и точки в начале."""
    s = re.sub(r"[\x00-\x1f\x7f/\\]+", " ", str(name or ""))
    s = re.sub(r"\s+", " ", s).strip().lstrip(".-~ ").strip()
    return s[:NAME_MAX].rstrip() or "сессия"


def sh(slug: str, script: str, timeout: int = 30) -> str:
    """Команда оболочки от пользователя пространства (в его песочнице). Ошибка — RuntimeError с понятным текстом."""
    tm = tenants.tmux_of(slug)
    tm.ensure_session()                                 # run-shell нужен работающий сервер tmux пространства
    try:
        r = subprocess.run([*tm.tmux, "run-shell", script + " 2>&1"], capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError("пространство не ответило вовремя — попробуйте ещё раз") from None
    out = r.stdout or ""
    if r.returncode != 0:
        if "No space left" in out or "Disk quota" in out:
            raise RuntimeError(DISK_FULL)
        # последняя строка run-shell — «'<команда>' returned N»: команду с путями сервера человеку не показываем
        lines = [x for x in out.strip().splitlines() if x.strip() and not RETURNED.search(x)]
        raise RuntimeError(" ".join(lines[-2:])[:300] or "не вышло — попробуйте ещё раз")
    return out


def projects(slug: str) -> Path:
    return tenants.paths(slug)["home"] / "projects"


def trash_dir(slug: str) -> Path:
    return tenants.paths(slug)["trash"] / TRASH


def create(slug: str, name: str) -> Path:
    """Новая папка сессии; занято — «имя 2», «имя 3»…"""
    base, root = folder_name(name), projects(slug)
    q = shlex.quote
    out = sh(slug, f"mkdir -p {q(str(root))} && cd {q(str(root))} && n={q(base)}; i=2; "
                   f'while [ -e "$n" ]; do n={q(base)}" $i"; i=$((i+1)); done; mkdir -- "$n" && printf "%s" "$n"')
    got = out.strip().splitlines()[-1] if out.strip() else ""
    if not got or "/" in got:
        raise RuntimeError("не вышло создать папку сессии")
    return root / got


def has_history(slug: str, path: Path | str) -> bool:
    return bool(transcripts.transcripts(str(path), tenants.paths(slug)["claude"]))


def listing(slug: str) -> list[dict]:
    """Папки сессий: [{folder, path, changed}] — самые свежие сверху."""
    root = projects(slug)
    out = sh(slug, f"cd {shlex.quote(str(root))} 2>/dev/null || exit 0; "
                   'for d in */; do [ -d "$d" ] && [ ! -L "${d%/}" ] && '
                   'printf "%s\\t%s\\n" "$(stat -c %Y -- "$d")" "${d%/}"; done; true')
    rows = []
    for line in out.splitlines():
        ts, _, name = line.partition("\t")
        if ts.isdigit() and name and folder_name(name) == name:
            rows.append({"folder": name, "path": str(root / name), "changed": int(ts)})
    return sorted(rows, key=lambda x: -x["changed"])


def open_paths(slug: str) -> set[str]:
    """Папки, где сейчас открыты окна, — во всех сессиях tmux пространства (не только в той, что видит панель:
    владелец мог открыть окно в пространстве сам). Такие папки не «закрытые»: их не продолжать и не удалять."""
    tm = tenants.tmux_of(slug)
    try:
        out = tm.run("list-windows", "-a", "-F", "#{pane_current_path}")
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return set()
    return {line.strip() for line in out.splitlines() if line.strip()}


def is_open(slug: str, path: Path | str) -> bool:
    """В папке (или глубже) работает окно."""
    p = str(path)
    return any(x == p or x.startswith(p + "/") for x in open_paths(slug))


def closed(slug: str, open_paths: set[str]) -> list[dict]:
    """Закрытые сессии: папки без открытого окна. ``history`` — есть ли разговор, который можно продолжить."""
    busy = lambda p: any(x == p or x.startswith(p + "/") for x in open_paths)     # noqa: E731
    return [{**x, "history": has_history(slug, x["path"])} for x in listing(slug) if not busy(x["path"])]


def check_folder(slug: str, folder: str) -> Path:
    """Папка сессии по имени — только прямо в ``projects`` (без «..», «/», точек в начале)."""
    if not folder or folder != folder_name(folder):
        raise ValueError("нет такой сессии")
    return projects(slug) / folder


def trash(slug: str, folder: str, now: float | None = None) -> dict:
    """«Удалить»: папка и журнал — в корзину пространства. Возвращает {id, until}."""
    src = check_folder(slug, folder)
    now = time.time() if now is None else now
    tid = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "__" + folder
    dst, jdir = trash_dir(slug) / tid, transcripts.project_dir(str(src), tenants.paths(slug)["claude"])
    q = shlex.quote
    sh(slug, f"[ -d {q(str(src))} ] && [ ! -L {q(str(src))} ] || {{ echo 'нет такой сессии'; exit 1; }}; "
             f"mkdir -p {q(str(trash_dir(slug)))} && stat -c %Y -- {q(str(src))} > {q(str(dst) + MTIME)} && "
             f"mv -- {q(str(src))} {q(str(dst))} && "
             f"if [ -d {q(str(jdir))} ]; then mv -- {q(str(jdir))} {q(str(dst / JOURNAL))}; fi && "
             f"touch -- {q(str(dst))}")
    return {"id": tid, "until": int(now + KEEP_DAYS * 86400)}


def trash_list(slug: str, now: float | None = None) -> list[dict]:
    """Корзина: [{id, folder, deleted, until}]; записи старше ``KEEP_DAYS`` — удаляются навсегда здесь же."""
    now = time.time() if now is None else now
    d = shlex.quote(str(trash_dir(slug)))
    out = sh(slug, f"cd {d} 2>/dev/null || exit 0; find . -mindepth 1 -maxdepth 1 -type d -mtime +{KEEP_DAYS} "
                   "-exec rm -rf -- {} + ; "
                   f"find . -mindepth 1 -maxdepth 1 -type f -name '*{MTIME}' -mtime +{KEEP_DAYS} -delete; "
                   'for x in */; do [ -d "$x" ] && printf "%s\\t%s\\n" "$(stat -c %Y -- "$x")" "${x%/}"; done; true')
    rows = []
    for line in out.splitlines():
        ts, _, tid = line.partition("\t")
        if ts.isdigit() and TRASH_ID.match(tid):
            rows.append({"id": tid, "folder": tid.split("__", 1)[1], "deleted": int(ts),
                         "until": int(ts) + KEEP_DAYS * 86400})
    return sorted(rows, key=lambda x: -x["deleted"])


def restore(slug: str, tid: str) -> str:
    """Вернуть из корзины: папка — обратно в ``projects`` (имя занято — «имя 2»), журнал — на место."""
    if not TRASH_ID.match(tid or "") or tid.split("__", 1)[1] != folder_name(tid.split("__", 1)[1]):
        raise ValueError("нет такой записи в корзине")
    src, base, root = trash_dir(slug) / tid, tid.split("__", 1)[1], projects(slug)
    q = shlex.quote
    out = sh(slug, f"[ -d {q(str(src))} ] || {{ echo 'нет такой записи в корзине'; exit 1; }}; mkdir -p {q(str(root))} "
                   f"&& cd {q(str(root))} && n={q(base)}; i=2; while [ -e \"$n\" ]; do n={q(base)}\" $i\"; i=$((i+1)); "
                   f"done; mv -- {q(str(src))} \"$n\" && "
                   # время изменения папки — прежнее (до «Удалить»): проект возвращается на своё место в списке, а не
                   # первым («changed» — по mtime папки; корзина метит удаление через touch)
                   f"if [ -f {q(str(src) + MTIME)} ]; then touch -d \"@$(cat -- {q(str(src) + MTIME)})\" -- \"$n\" "
                   f"2>/dev/null; rm -f -- {q(str(src) + MTIME)}; fi; printf '%s' \"$n\"")
    name = out.strip().splitlines()[-1]
    path, home = root / name, tenants.paths(slug)["claude"]
    jsrc, jdst = path / JOURNAL, transcripts.project_dir(str(path), home)
    sh(slug, f"if [ -d {q(str(jsrc))} ]; then mkdir -p {q(str(jdst.parent))} && "
             f"mv -- {q(str(jsrc))} {q(str(jdst))}; fi")
    return name


# ---------- корзина чатов: журнал одного чата уходит в корзину, проект и его файлы остаются ----------
def chat_trash_dir(slug: str) -> Path:
    return tenants.paths(slug)["trash"] / CHAT_TRASH


def trash_chat(slug: str, folder: str, sid: str, title: str = "", now: float | None = None,
               hidden: bool = False) -> dict:
    """«Удалить чат»: журнал разговора (и папка рядом с ним — журналы субагентов) — в корзину чатов пространства.
    Сама папка проекта и её файлы не трогаются. Возвращает {id, until}; журнала нет — LookupError. ``hidden`` —
    страховочная копия (после успешного переноса чата): данные лежат те же 30 дней, но в списке корзины её нет."""
    src = check_folder(slug, folder)
    if not transcripts.valid_sid(sid):
        raise ValueError("нет такого чата")
    now = time.time() if now is None else now
    tid = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "__" + sid
    jdir = transcripts.project_dir(str(src), tenants.paths(slug)["claude"])
    dst, q = chat_trash_dir(slug) / tid, shlex.quote
    meta = f"{folder}\n{' '.join(str(title).split())[:120]}\n"
    try:
        sh(slug, f"[ -f {q(str(jdir / (sid + '.jsonl')))} ] || {{ echo 'журнала чата нет'; exit 1; }}; "
                 f"mkdir -p {q(str(dst))} && mv -- {q(str(jdir / (sid + '.jsonl')))} {q(str(dst))}/ && "
                 f"if [ -d {q(str(jdir / sid))} ]; then mv -- {q(str(jdir / sid))} {q(str(dst))}/; fi && "
                 f"printf '%s' {q(meta)} > {q(str(dst / '.meta'))} && "
                 + (f"touch -- {q(str(dst / '.hidden'))} && " if hidden else "") + f"touch -- {q(str(dst))}")
    except RuntimeError as e:
        if "журнала чата нет" in str(e):
            raise LookupError("журнала чата нет — нечего переносить") from None
        raise
    return {"id": tid, "until": int(now + KEEP_DAYS * 86400)}


def move_journal(slug: str, src_folder: str, dst_folder: str, sid: str) -> None:
    """«Перенести чат в проект»: копия журнала разговора (и папки ``<sid>/`` рядом) из папки Claude Code проекта
    ``src_folder`` в папку проекта ``dst_folder`` — от имени пользователя пространства, во временный файл, сверка
    (``cmp``) и только потом на место. Оригинал не трогается: его убирает ``trash_chat`` после того, как чат открыт на
    новом месте. Там уже есть журнал с этим id — отказ, ничего не меняется."""
    if not transcripts.valid_sid(sid):
        raise ValueError("нет такого чата")
    src, dst = check_folder(slug, src_folder), check_folder(slug, dst_folder)
    claude = tenants.paths(slug)["claude"]
    sdir, ddir = transcripts.project_dir(str(src), claude), transcripts.project_dir(str(dst), claude)
    q, name = shlex.quote, f"{sid}.jsonl"
    sh(slug, f"[ -f {q(str(sdir / name))} ] || {{ echo 'журнала чата нет — переносить нечего'; exit 1; }}; "
             f"[ -d {q(str(dst))} ] || {{ echo 'проекта-назначения нет'; exit 1; }}; "
             f"[ ! -e {q(str(ddir / name))} ] || {{ echo 'в новой папке уже есть журнал этого разговора — ничего не "
             f"изменено'; exit 1; }}; mkdir -p -- {q(str(ddir))}; "
             f"cp -p -- {q(str(sdir / name))} {q(str(ddir / ('.' + name + '.part')))} && "
             f"cmp -s -- {q(str(sdir / name))} {q(str(ddir / ('.' + name + '.part')))} && "
             f"mv -- {q(str(ddir / ('.' + name + '.part')))} {q(str(ddir / name))} || "
             f"{{ rm -f -- {q(str(ddir / ('.' + name + '.part')))}; "
             f"echo 'копия журнала не сошлась — ничего не изменено'; exit 1; }}; "
             f"if [ -d {q(str(sdir / sid))} ] && [ ! -e {q(str(ddir / sid))} ]; then cp -a -- {q(str(sdir / sid))} "
             f"{q(str(ddir))}/ || true; fi; "
             # пульт читает журналы через группу pult-ro: сразу, не дожидаясь таймера pult-share (раз в 30 с) — иначе
             # «Отменить» и лента сразу после переноса не видят файл
             f"chgrp -- {tenants.GROUP_RO} {q(str(ddir))} {q(str(ddir / name))} 2>/dev/null; "
             f"chmod g+rxs -- {q(str(ddir))} 2>/dev/null; chmod g+r -- {q(str(ddir / name))} 2>/dev/null; "
             f"if [ -d {q(str(ddir / sid))} ]; then chgrp -R -- {tenants.GROUP_RO} {q(str(ddir / sid))} 2>/dev/null; "
             f"chmod -R g+rX -- {q(str(ddir / sid))} 2>/dev/null; fi; true", timeout=120)


def has_journal(slug: str, folder: str, sid: str) -> bool:
    """Есть ли журнал разговора ``sid`` в папке проекта — проверка от имени пользователя пространства (пульт может не
    видеть только что созданный файл: группа и права выставляются таймером раз в 30 с)."""
    if not transcripts.valid_sid(sid):
        return False
    jdir = transcripts.project_dir(str(check_folder(slug, folder)), tenants.paths(slug)["claude"])
    return sh(slug, f"[ -f {shlex.quote(str(jdir / (sid + '.jsonl')))} ] && echo yes; true").strip() == "yes"


def drop_journal(slug: str, folder: str, sid: str) -> None:
    """Убрать копию журнала из папки проекта (перенос не удался после копирования): только файл ``<sid>.jsonl`` и
    папку ``<sid>/`` рядом — то, что положил ``move_journal``."""
    if not transcripts.valid_sid(sid):
        return
    jdir = transcripts.project_dir(str(check_folder(slug, folder)), tenants.paths(slug)["claude"])
    q = shlex.quote
    sh(slug, f"rm -f -- {q(str(jdir / (sid + '.jsonl')))}; rm -rf -- {q(str(jdir / sid))}; true")


def trash_agy_chat(slug: str, folder: str, cid: str, title: str = "", now: float | None = None,
                    chain: list[str] | tuple = ()) -> dict:
    """«Удалить» чат Gemini (Antigravity): разговор лежит в истории ``agy`` пространства (``config/agy``) и не
    перекладывается — в корзине чатов запись-метка (папка, название, id разговора, ``agy``). «Вернуть» открывает окно
    ``agy`` с этим разговором. Ничего не стирается: данные agy остаются на месте. Возвращает {id, until}."""
    check_folder(slug, folder)
    if not transcripts.valid_sid(cid):
        raise ValueError("нет такого чата")
    now = time.time() if now is None else now
    tid = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "__" + cid
    dst, q = chat_trash_dir(slug) / tid, shlex.quote
    ids = ",".join(x for x in (transcripts.valid_sid(c) for c in chain) if x)        # сессии прежних агентов чата
    meta = f"{folder}\n{' '.join(str(title).split())[:120]}\nagy\n{ids}\n"
    sh(slug, f"mkdir -p {q(str(dst))} && printf '%s' {q(meta)} > {q(str(dst / '.meta'))} && "
             f"touch -- {q(str(dst / '.agy'))} {q(str(dst))}")
    return {"id": tid, "until": int(now + KEEP_DAYS * 86400)}


def chat_trash_list(slug: str, now: float | None = None) -> list[dict]:
    """Корзина чатов: [{id, sid, folder, title, deleted, until}]; старше ``KEEP_DAYS`` — стираются здесь же."""
    now = time.time() if now is None else now
    d = shlex.quote(str(chat_trash_dir(slug)))
    out = sh(slug, f"cd {d} 2>/dev/null || exit 0; find . -mindepth 1 -maxdepth 1 -type d -mtime +{KEEP_DAYS} "
                   "-exec rm -rf -- {} + ; "
                   'for x in */; do x="${x%/}"; [ -e "$x/.hidden" ] && continue; '
                   '[ -d "$x" ] && printf "%s\\t%s\\t%s\\n" "$(stat -c %Y -- "$x")" "$x" '
                   '"$(head -n 4 -- "$x/.meta" 2>/dev/null | tr \'\\n\' \'\\t\')"; done; true')
    rows = []
    for line in out.splitlines():
        ts, _, rest = line.partition("\t")
        tid, _, meta = rest.partition("\t")
        if ts.isdigit() and CHAT_ID.match(tid):
            folder, _, rest2 = meta.partition("\t")
            title, _, rest3 = rest2.partition("\t")
            flag, _, ids = rest3.partition("\t")
            rows.append({"id": tid, "sid": tid.split("__", 1)[1], "folder": folder.strip(), "title": title.strip(),
                         "deleted": int(ts), "until": int(ts) + KEEP_DAYS * 86400, "agy": flag.strip() == "agy",
                         "chain": [x for x in ids.strip().split(",") if transcripts.valid_sid(x)]})
    return sorted(rows, key=lambda x: -x["deleted"])


def exists(slug: str, path: Path) -> bool:
    return _exists(slug, path)


def _exists(slug: str, path: Path) -> bool:
    return sh(slug, f"[ -d {shlex.quote(str(path))} ] && echo yes; true").strip() == "yes"


def chat_restore(slug: str, tid: str) -> dict:
    """«Вернуть» чат: журнал — на прежнее место. Проект удалён и лежит в корзине — возвращается вместе с чатом. Журнал
    с тем же id на месте — не затираем."""
    if not CHAT_ID.match(tid or ""):
        raise ValueError("нет такой записи в корзине")
    row = next((x for x in chat_trash_list(slug) if x["id"] == tid), None)
    if not row:
        raise ValueError("нет такой записи в корзине")
    folder, with_project = row["folder"], ""
    if not _exists(slug, check_folder(slug, folder)):
        # проект удалён — он в корзине проектов: возвращаем его вместе с чатом, одним действием (имя занято — «имя 2»)
        gone = next((x for x in trash_list(slug) if x["folder"] == folder), None)
        if not gone:
            raise ValueError("проекта уже нет в корзине — вернуть чат некуда")
        folder = with_project = restore(slug, gone["id"])
    path = check_folder(slug, folder)
    sid, src = row["sid"], chat_trash_dir(slug) / tid
    if row.get("agy"):                              # чат Gemini: данные не двигались — метка долой, окно — панель
        sh(slug, f"rm -rf -- {shlex.quote(str(src))}")
        out = {"folder": folder, "title": row["title"], "sid": sid, "agy": True, "chain": row.get("chain") or []}
        return {**out, "project_restored": with_project} if with_project else out
    jdir, q = transcripts.project_dir(str(path), tenants.paths(slug)["claude"]), shlex.quote
    sh(slug, f"[ -d {q(str(path))} ] || {{ echo 'проекта уже нет — сначала верните проект'; exit 1; }}; "
             f"[ ! -e {q(str(jdir / (sid + '.jsonl')))} ] || {{ echo 'такой чат уже на месте'; exit 1; }}; "
             f"mkdir -p {q(str(jdir))} && mv -- {q(str(src / (sid + '.jsonl')))} {q(str(jdir))}/ && "
             f"if [ -d {q(str(src / sid))} ]; then mv -- {q(str(src / sid))} {q(str(jdir))}/; fi && "
             f"rm -rf -- {q(str(src))}")
    out = {"folder": folder, "title": row["title"], "sid": sid}
    return {**out, "project_restored": with_project} if with_project else out
