"""Черновики действий коннекторов в «Ждут вашего Да» (штаб 21.11): МойСклад, Битрикс24, WB, Ozon, почта, календарь.

Коннектор (``connectors/_core.propose``) ничего не пишет в сервис: он кладёт черновик в папку подтверждений
``~/.local/state/gas-pult/confirm/<svc>/<id>.json`` того, от чьего имени работает (владелец или пользователь
пространства). Выполнить черновик коннектор может, только когда рядом лежит ``<id>.ok`` с отпечатком ровно этого
черновика. «Да» — только в памяти службы панели (``approvals.py``, штаб 22.11): кнопка «Да» кладёт его туда,
коннектор спрашивает панель перед выполнением (``_core.take_confirmed``); отметки ``.ok`` на диске больше не в счёт.

Изоляция: владелец видит и подтверждает только свои черновики (своя домашняя папка), человек пространства — только
свои: пульт в пространство не пишет, всё — одной программой от пользователя пространства (``space_sessions.sh``,
как ``space_mcp``). Пространство берётся из входа (``Handler.space``), а не из запроса. id и имя сервиса — по
шаблону, в команду — через ``shlex.quote``.

«Нет» — черновик переименовывается в ``<id>.rejected``: выполнить его уже нельзя, след остаётся.

Итог после «Да» (пилот, Н2–Н4): ``<id>.run`` — агент выполняет, ``<id>.done`` — сервис принял, ``<id>.failed`` —
сервис отказал (в файле — краткая причина, без ключей; ``_core.settle``). Панель показывает их сутки
(``listing`` → ``recent``); «Повторить» (``retry``) возвращает ``.failed`` в ``.json`` — снова ждёт «Да».
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys

from gas_pult import space_sessions, tenants
from gas_pult.connectors import tgself_mcp

TAG = "GPDRAFT:"
SVC = re.compile(r"^[a-z0-9_-]{1,24}$")
ID = re.compile(r"^[0-9a-f]{12}$")
LIMIT = 50
RECENT = 20                     # итогов после «Да» в панели — не больше

# Выполняется от того, чьи черновики (python3, только стандартная библиотека). Аргументы: op [svc id].
SCRIPT = r"""
import json, os, re, sys
from pathlib import Path
a = sys.argv[1:] + ["", "", ""]
op, svc, pid = a[0], a[1], a[2]
root = Path(os.environ.get("GAS_CONFIRM_DIR") or Path.home() / ".local/state/gas-pult/confirm").expanduser()
SVC, ID = re.compile(r"^[a-z0-9_-]{1,24}$"), re.compile(r"^[0-9a-f]{12}$")
def out(x):
    print("GPDRAFT:" + json.dumps(x, ensure_ascii=False)); sys.exit(0)
FULL = 20000                                    # весь текст, что уйдёт (почта — до 20 000, MAX_BODY)
def flat(s):
    return " ".join(str(s or "").split())
def tail_at(s, b):
    # откуда в подписи ДО КОНЦА идёт текст (он сам или его обрезанное начало): начало текста бывает и раньше — название
    # заметки часто равно её первой строке; нет такого места — -1
    k = s.find(b[:40]) if b else -1
    while k >= 0 and not b.startswith(s[k:].rstrip(" …»\"")):
        k = s.find(b[:40], k + 1)
    return k
def split_head(summ, body):
    # «шапка» — summary без хвоста с текстом: действие, имя адресата, тема, ящик остаются; текст — отдельным полем
    s, b = flat(summ), flat(body)
    k = tail_at(s, b)
    k = k if k >= 0 or not b else s.find(b[:40])
    return s[:k].rstrip(" :«\"") if k > 0 else summ
def parts(r):
    prm = r.get("params") if isinstance(r.get("params"), dict) else {}
    body = str(prm.get("text") or prm.get("body") or prm.get("message") or prm.get("description") or "").strip()
    summ = str(r.get("summary", ""))
    if not body and isinstance(prm.get("args"), dict):     # компьютер человека (bridge.py): заметка, код, ввод —
        for key in ("body", "notes", "function", "code", "text"):  # в args; только то, что мост назвал (пароль — нет)
            v = str(prm["args"].get(key) or "").strip()
            if v and tail_at(flat(summ), flat(v)) > 0:
                body = v
                break
    head = split_head(summ, body)
    tid = prm.get("to") or prm.get("chat") or prm.get("chat_id") or prm.get("recipient") or prm.get("page_id") or ""
    tid = ", ".join(str(x) for x in tid) if isinstance(tid, (list, tuple)) else str(tid)
    rto = str(prm.get("reply_to_uid") or prm.get("reply_to") or prm.get("in_reply_to") or "")
    return summ, body, head, tid, rto
def fp(svc, r, head, body, tid, rto):
    # отпечаток «того же» черновика (для сверки итога «Да» между устройствами): сам текст наружу не идёт
    import hashlib
    k = "|".join([svc, head[:FULL], body[:FULL], tid[:200], str(r.get("pane", ""))[:12], rto[:200]])
    return hashlib.sha1(k.encode("utf-8")).hexdigest()[:16]
if op == "list":
    items = []
    for f in sorted(root.glob("*/*.json"), key=lambda p: p.stat().st_mtime):
        d = f.parent.name
        if not SVC.match(d) or not ID.match(f.stem):
            continue
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        summ, body, head, tid, rto = parts(r)
        items.append({"id": f.stem, "svc": d, "action": str(r.get("action", ""))[:80],
                      # summary — короткая подпись; head и text — то, что подтверждают: целиком (длиннее FULL —
                      # text_cut: «Да» и правка закрыты)
                      "summary": summ[:600], "head": head[:FULL], "created": str(r.get("created", ""))[:40],
                      "pane": str(r.get("pane", ""))[:12],
                      "text": body[:FULL], "text_cut": max(len(body), len(head)) > FULL, "to_id": tid[:200],
                      "reply_to": rto[:200], "fp": fp(d, r, head, body, tid, rto)})
    import time
    now, recent = time.time(), []
    for suf, st in ((".run", "running"), (".done", "done"), (".failed", "failed")):
        for f in root.glob("*/*" + suf):
            d = f.parent.name
            try:
                age = now - f.stat().st_mtime
            except OSError:
                continue
            if not SVC.match(d) or not ID.match(f.stem) or f.is_symlink() or age > 86400:
                continue
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            _s, _b, _h, _t, _r = parts(r)
            x = {"id": f.stem, "svc": d, "state": st,
                 "fp": fp(d, r, _h, _b, _t, _r), "action": str(r.get("action", ""))[:80],
                 "summary": str(r.get("summary", ""))[:600], "at": str(r.get("finished") or r.get("created", ""))[:40],
                 "age": int(age), "pane": str(r.get("pane", ""))[:12]}
            if st == "failed":
                x["error"] = str(r.get("error", ""))[:300]
                x["unknown"] = bool(r.get("unknown"))
            elif st == "done" and r.get("result"):
                x["result"] = str(r["result"])[:1200]
                if isinstance(r.get("delivery"), dict):
                    x["delivery"] = {k: str(v)[:120] for k, v in r["delivery"].items()}
            recent.append(x)
    recent.sort(key=lambda x: x["age"])
    out({"drafts": items[-50:], "recent": recent[:20]})
if not SVC.match(svc) or not ID.match(pid):
    out({"error": "неверный черновик"})
if op == "retry":                               # «Повторить»: .failed → .json, снова ждёт «Да» человека
    g, f = root / svc / (pid + ".failed"), root / svc / (pid + ".json")
    if g.is_symlink() or not g.is_file() or f.exists():
        out({"error": "нечего повторять: черновик уже выполнен или снова ждёт «Да»"})
    try:
        r = json.loads(g.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        out({"error": "черновик повреждён"})
    if r.get("unknown"):
        out({"error": "итог неизвестен — повторять нельзя, пока не проверите в самом сервисе, ушло ли"})
    for k in ("error", "finished"):
        r.pop(k, None)
    t = root / svc / ("." + pid + ".tmp")
    t.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    t.chmod(0o600)
    t.rename(f)
    g.unlink()
    out({"ok": True})
f = root / svc / (pid + ".json")
if f.is_symlink() or not f.is_file():
    out({"error": "черновик не найден или уже выполнен"})
if op == "peek":                                # отпечаток черновика — для «Да» в памяти панели
    try:
        r = json.loads(f.read_text(encoding="utf-8"))
        out({"digest": str(r["digest"]), "action": str(r.get("action", ""))[:80]})
    except (OSError, ValueError, KeyError):
        out({"error": "черновик повреждён"})
if op == "no":
    try:
        act = str(json.loads(f.read_text(encoding="utf-8")).get("action", ""))[:80]
    except (OSError, ValueError, AttributeError):
        act = ""
    f.rename(f.with_suffix(".rejected"))
    out({"ok": True, "action": act})
out({"error": "неизвестное действие"})
"""


def _parse(text: str) -> dict:
    for line in reversed((text or "").splitlines()):
        if line.startswith(TAG):
            return json.loads(line[len(TAG):])
    raise RuntimeError("черновики не прочитались — попробуйте ещё раз")


def _run(slug: str | None, *args: str) -> dict:
    """Владелец — своей программой; пространство — от пользователя пространства (его домашняя папка)."""
    if slug:                               # папка подтверждений — в домашней папке пространства, как у коннекторов
        home = shlex.quote(str(tenants.paths(slug)["home"]))
        cmd = (f"env -u GAS_CONFIRM_DIR HOME={home} python3 -I -c " + shlex.quote(SCRIPT)
               + "".join(" " + shlex.quote(a) for a in args))
        return _parse(space_sessions.sh(slug, cmd))
    r = subprocess.run([sys.executable, "-I", "-c", SCRIPT, *args], capture_output=True, text=True, timeout=20)
    return _parse(r.stdout)


def _check(svc: str, pid: str) -> None:
    if not SVC.match(str(svc or "")) or not ID.match(str(pid or "")):
        raise ValueError("неверный черновик")


def _chat(items: list[dict], chat_of) -> None:
    for x in items:
        pane = x.pop("pane", "")
        x["w"] = (chat_of(pane) if chat_of and re.fullmatch(r"%\d+", pane or "") else None) or None


NUM_CHAT = re.compile(r"^Telegram → (-?\d{1,20})(?=$|:)")


def _names(items: list[dict]) -> None:
    """Черновик Telegram владельца: в «кому» — имя, а не номер чата (30.12: «Telegram → 1311485989» — кому это?)."""
    for x in items:
        for k in ("head", "summary"):
            m = NUM_CHAT.match(str(x.get(k) or "")) if x.get("svc") == "tgself" else None
            name = tgself_mcp.known_name(m.group(1)) if m else ""
            if name:
                x[k] = f"Telegram → {name}" + x[k][m.end():]


def listing(slug: str | None, chat_of=None, approved=None, expired=None) -> dict:
    """Всё о черновиках для панели. ``drafts`` — ждут «Да» (``expired: true`` — «Да» было, но истекло или потеряно
    после перезапуска панели: ``expired(svc, id)``); ``recent`` — итоги после «Да»: ``approved`` (есть «Да», агент
    ещё не взял), ``running``, ``done``, ``failed`` (с ``error``) — за сутки, свежие первыми."""
    raw = _run(slug, "list")
    items, recent = raw.get("drafts", [])[-LIMIT:], raw.get("recent", [])[:RECENT]
    if not slug:                                         # свой Telegram подключён только у владельца
        _names(items)
        _names(recent)
    wait = []
    for x in items:
        if approved and approved(x["svc"], x["id"]):     # «Да» нажато — ждёт агента: это уже не вопрос человеку
            recent.insert(0, {**x, "state": "approved", "at": x.get("created", ""), "age": 0})
            continue
        if expired and expired(x["svc"], x["id"]):
            x["expired"] = True
        wait.append(x)
    _chat(wait, chat_of)
    _chat(recent, chat_of)
    for x in recent:
        x.pop("created", None)
    return {"drafts": wait, "recent": recent[:RECENT]}


def pending(slug: str | None, chat_of=None, approved=None) -> list[dict]:
    """Черновики, ждущие «Да» (как раньше). ``approved(svc, id)`` — «Да» уже нажато (такие не показываем)."""
    return listing(slug, chat_of, approved)["drafts"]


def retry(slug: str | None, svc: str, pid: str) -> dict:
    """«Повторить» после «Не удалось»: ``.failed`` → ``.json``. Выполнить снова — только после нового «Да»."""
    _check(svc, pid)
    r = _run(slug, "retry", svc, pid)
    if r.get("error"):
        raise ValueError(r["error"])
    return {"ok": True}


def peek(slug: str | None, svc: str, pid: str) -> dict:
    """Отпечаток черновика и его действие (``action``, до 80 знаков; для журнала подтверждений) — от того, чей он."""
    _check(svc, pid)
    r = _run(slug, "peek", svc, pid)
    if r.get("error"):
        raise ValueError(r["error"])
    return {"digest": r["digest"], "action": str(r.get("action") or "")[:80]}


def digest(slug: str | None, svc: str, pid: str) -> str:
    """Отпечаток черновика (от того, чей он: владелец или пространство) — для «Да» в памяти панели."""
    return peek(slug, svc, pid)["digest"]


def reject(slug: str | None, svc: str, pid: str) -> dict:
    """«Нет» — черновик переименовывается в ``.rejected``: выполнить его уже нельзя. ``action`` — для журнала."""
    _check(svc, pid)
    r = _run(slug, "no", svc, pid)
    if r.get("error"):
        raise ValueError(r["error"])
    return {"ok": True, "action": str(r.get("action") or "")[:80]}


def chat_of(tm, pane: str, slug: str | None = None) -> str | None:
    """Окно чата, из которого пришёл черновик: панель «Вернуться в чат». Только окна сессии пульта этого человека."""
    if not re.fullmatch(r"%\d+", pane or ""):
        return None
    raw = (tm.run("display-message", "-p", "-t", pane, "#{window_id}") or "").strip()
    if not re.fullmatch(r"@\d+", raw) or raw not in {w["id"] for w in tm.windows()}:
        return None
    return f"t:{slug}:{raw}" if slug else raw
