"""Версии «Лагоды» — LGD x.y.z (решение владельца 20.12: «давай будем вводить версии LGD, чтоб мы работали версиями»).

Схема — semver, номер ставится сам при каждой выкладке в бой (``gas-pult-deploy``), человек ничего не вводит:
- ``x`` (MAJOR) — меняет только человек: ``gas-pult-deploy --major 2`` или ``LGD_MAJOR=2``; сбрасывает минор и патч;
- ``y`` (MINOR) — в выкладке есть фрагмент ``changelog.d/*.добавлено|изменено|удалено.md``: новое для человека;
- ``z`` (PATCH) — только исправления и безопасность (``исправлено``, ``безопасность``), либо фрагментов нет.
Первая выкладка — LGD 1.0.0. Версия — аннотированный git-тег ``lgd-x.y.z`` на выложенном коммите; в сообщении тега — что
вошло в выпуск (JSON): номера фрагментов «Что нового» (``whatsnew.d``), типы изменений и короткие строки из
``changelog.d``. Панель читает версию и записи «Что нового» из тега: показывает «LGD x.y.z» и один раз после каждой
новой версии — что в ней нового.

Командная строка (её зовёт ``gas-pult-deploy``)::

    python -m gas_pult.lgd release --repo <репо> --commit <коммит> [--major N]   # создать тег (есть — вывести его)
    python -m gas_pult.lgd untag   --repo <репо> <тег>                            # откат выкладки: убрать тег
    python -m gas_pult.lgd show    [--repo <репо>]                                # какая версия в бою

Только стандартная библиотека и ``git``."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PREFIX = "lgd-"
TAG = re.compile(r"^lgd-(\d+)\.(\d+)\.(\d+)$")
MINOR_KINDS = {"добавлено", "изменено", "удалено"}                # новое для человека → минор
FRAG = "changelog.d"
WHATS = "src/gas_pult/web/whatsnew.d"
LINE_MAX = 140                                                     # короткая строка из changelog.d для «Что нового»
LABEL_RX = re.compile(r"^\s*(?:-\s*)?(?:\[[^\]]{1,20}\]\s*)+")    # «[общее] », «[инструмент] » в начале пункта


def root() -> Path:
    """Папка с кодом (боевая копия или рабочая): там лежит git."""
    return Path(__file__).resolve().parents[2]


def git(repo: Path | str, *args: str, timeout: int = 30) -> str:
    r = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=false", *args], capture_output=True, text=True,
                       timeout=timeout)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"git {args[0]} не удался")
    return r.stdout


def parse(tag: str) -> tuple[int, int, int] | None:
    m = TAG.match(tag or "")
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def label(tag: str) -> str:
    v = parse(tag)
    return "LGD " + ".".join(map(str, v)) if v else ""


def tags(repo: Path | str, merged: str = "") -> list[str]:
    """Теги версий по возрастанию; ``merged`` — только те, что вошли в историю этого коммита."""
    out = git(repo, "tag", "--list", PREFIX + "*", *(["--merged", merged] if merged else ""))
    return sorted((t for t in out.split() if parse(t)), key=parse)


def added(repo: Path | str, prev: str, new: str, path: str) -> list[str]:
    """Файлы ``path``, добавленные любым коммитом диапазона ``prev..new`` (даже если потом их убрали)."""
    rng = f"{prev}..{new}" if prev else new
    out = git(repo, "log", "--diff-filter=A", "--name-only", "--format=", rng, "--", path, timeout=60)
    return sorted({x.strip() for x in out.splitlines() if x.strip()})


def kind_of(name: str) -> str:
    """``changelog.d/<тема>.<тип>.md`` → тип (или пусто)."""
    parts = Path(name).name.split(".")
    return parts[-2] if len(parts) >= 3 and parts[-1] == "md" else ""


def next_version(prev: tuple[int, int, int] | None, kinds: set[str], major: int | None = None) -> tuple[int, int, int]:
    if prev is None:
        return (major or 1, 0, 0)
    if major and major > prev[0]:
        return (major, 0, 0)
    return (prev[0], prev[1] + 1, 0) if kinds & MINOR_KINDS else (prev[0], prev[1], prev[2] + 1)


def short_line(text: str) -> str:
    """Пункт changelog.d → одна короткая человеческая строка: без метки трека, до первой точки, не длиннее LINE_MAX."""
    t = LABEL_RX.sub("", " ".join(str(text).split()))
    cut = re.search(r"(?<=[.!?])\s", t)
    t = t[:cut.start()] if cut else t
    t = t.rstrip(".")
    return t if len(t) <= LINE_MAX else t[:LINE_MAX - 1].rstrip() + "…"


def plan(repo: Path | str, commit: str, major: int | None = None) -> dict:
    """Что за версия получится у ``commit``: тег, предыдущий, типы изменений, номера записей «Что нового», строки."""
    commit = git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").strip()
    have = tags(repo)
    prevs = tags(repo, commit)
    prev = prevs[-1] if prevs else ""
    files = added(repo, prev, commit, FRAG)
    kinds = {k for f in files if (k := kind_of(f))}
    ids = [Path(f).stem for f in added(repo, prev, commit, WHATS) if f.endswith(".json")]
    lines = []
    for f in files:
        try:
            body = git(repo, "show", f"{commit}:{f}")
        except RuntimeError:
            continue                              # фрагмент убрали сборкой выпуска — строки нет, тип уже учтён
        if kind_of(f) in MINOR_KINDS and (s := short_line(body)):
            lines.append(s)
    v = next_version(parse(prev), kinds, major)
    tag = PREFIX + ".".join(map(str, v))
    while tag in have:                            # занят (тег на другой ветке истории) — следующий патч
        v = (v[0], v[1], v[2] + 1)
        tag = PREFIX + ".".join(map(str, v))
    return {"tag": tag, "prev": prev, "kinds": sorted(kinds), "ids": sorted(ids, reverse=True), "lines": lines[:8]}


def exact(repo: Path | str, commit: str = "HEAD") -> str:
    """Тег версии, который указывает ровно на ``commit``; нет — пусто."""
    try:
        out = git(repo, "tag", "--points-at", commit, "--list", PREFIX + "*").split()
    except RuntimeError:
        return ""
    ok = sorted((t for t in out if parse(t)), key=parse)
    return ok[-1] if ok else ""


def release(repo: Path | str, commit: str = "HEAD", major: int | None = None) -> dict:
    """Версия выкладки: уже есть тег на коммите — он; нет — создаём аннотированный тег с составом выпуска."""
    commit = git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").strip()
    if tag := exact(repo, commit):
        return {"tag": tag, "created": False, **info(repo, tag)}
    p = plan(repo, commit, major)
    who = ["-c", "user.name=Лагода", "-c", "user.email=lgd@localhost"]  # тегу нужен автор (в CI git пуст)
    git(repo, *who, "tag", "-a", p["tag"], commit, "-m",
        json.dumps({k: p[k] for k in ("prev", "kinds", "ids", "lines")}, ensure_ascii=False))
    return {**p, "created": True}


def untag(repo: Path | str, tag: str) -> None:
    if parse(tag):
        git(repo, "tag", "-d", tag)


def info(repo: Path | str, tag: str) -> dict:
    """Состав выпуска из сообщения тега: ``{prev, kinds, ids, lines}``; нет или не разобрали — пустой."""
    try:
        data = json.loads(git(repo, "tag", "--list", tag, "--format=%(contents)").strip() or "{}")
    except (RuntimeError, ValueError):
        return {"prev": "", "kinds": [], "ids": [], "lines": []}
    return {"prev": "", "kinds": [], "ids": [], "lines": [], **(data if isinstance(data, dict) else {})}


def current(repo: Path | str | None = None) -> dict:
    """Версия кода, который работает: ``{tag, label, exact, ahead}``. Коммит после тега — ``exact`` ложь, ``ahead`` —
    сколько коммитов; тегов нет — пустые поля (панель не показывает номер)."""
    repo = repo or root()
    try:
        d = git(repo, "describe", "--tags", "--match", PREFIX + "*", "--long", "HEAD").strip()
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return {"tag": "", "label": "", "exact": False, "ahead": 0}
    m = re.match(r"^(lgd-\d+\.\d+\.\d+)-(\d+)-g[0-9a-f]+$", d)
    if not m:
        return {"tag": "", "label": "", "exact": False, "ahead": 0}
    ahead = int(m[2])
    return {"tag": m[1], "label": label(m[1]) + (f"+{ahead}" if ahead else ""), "exact": ahead == 0, "ahead": ahead}


def releases(repo: Path | str | None = None) -> dict[str, dict]:
    """Все выпуски: тег → состав (``ids``, ``lines``, ``kinds``). Для привязки записей «Что нового» к версиям."""
    repo = repo or root()
    try:
        return {t: info(repo, t) for t in tags(repo)}
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return {}


def panel_info(whatsnew: list[dict], repo: Path | str | None = None) -> dict:
    """Для панели: ``meta`` — версия кода и её выпуск (записи «Что нового» этой версии; нет записей — короткие строки
    из changelog.d), ``by_id`` — в какой версии вышла каждая запись. Нет git или тегов — пустые поля, панель живёт как
    раньше."""
    try:
        return _panel_info(whatsnew, repo or root())
    except Exception as e:                      # версия — украшение: что бы ни было с git, панель стартует
        print(f"версия LGD не определена: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return {"meta": {}, "by_id": {}}


def _panel_info(whatsnew: list[dict], repo: Path | str) -> dict:
    cur = current(repo)
    rel = releases(repo)
    by_id = {i: label(t) for t, r in rel.items() for i in r.get("ids") or []}
    if not cur["tag"]:
        return {"meta": {}, "by_id": by_id}
    mine = rel.get(cur["tag"], {})
    ids = set(mine.get("ids") or [])
    rows = [{"id": e["id"], "title": str(e.get("title", "")), "items": [str(t) for t in e.get("items") or []]}
            for e in whatsnew if e.get("id") in ids]
    return {"meta": {"tag": cur["tag"], "label": cur["label"], "exact": cur["exact"], "rows": rows,
                     "lines": [] if rows else list(mine.get("lines") or [])[:5], "kinds": mine.get("kinds") or []},
            "by_id": by_id}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m gas_pult.lgd")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("release")
    r.add_argument("--repo", default=str(root()))
    r.add_argument("--commit", default="HEAD")
    r.add_argument("--major", type=int, default=None)
    u = sub.add_parser("untag")
    u.add_argument("--repo", default=str(root()))
    u.add_argument("tag")
    s = sub.add_parser("show")
    s.add_argument("--repo", default=str(root()))
    a = p.parse_args(argv)
    try:
        if a.cmd == "release":
            out = release(a.repo, a.commit, a.major)
            print(out["tag"])
            print(("создан" if out["created"] else "уже был") + f": {label(out['tag'])}", file=sys.stderr)
        elif a.cmd == "untag":
            untag(a.repo, a.tag)
        else:
            print(current(a.repo)["label"] or "версий ещё нет")
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(f"ошибка: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
