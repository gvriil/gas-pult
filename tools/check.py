#!/usr/bin/env python3
"""Одна команда проверки перед пулл-реквестом: линтер, правила, опись API, фрагменты и тесты, которых касается правка.

    python tools/check.py            всё, что проверит PR, и связанные с правкой тесты
    python tools/check.py --list     какие тесты выбраны и почему; ничего не запускать
    python tools/check.py --fast     без тестов (около 3 секунд)
    python tools/check.py --all      полный набор вместо выбранных

Зачем (31.12): агенты собирали эту проверку заново каждый раз — ruff, pytest по одному файлу, правила, опись — и на
каждую команду тратили обращение к модели; тест, который ищет строку в исходнике, находили уже в main. Здесь один
запуск: части идут одновременно, при удаче — одна строка на часть, при поломке — только ошибки.

Как выбираются тесты: изменённые файлы (против ``origin/main``, с незакоммиченными) → сами тесты из правки; тесты,
которые импортируют изменённый модуль; тесты, где названо имя изменённого файла; тесты, которые обходят всю папку
изменённого файла. Полный набор всё равно идёт в CI на main — это быстрый отбор, а не замена.
Код выхода: 0 — можно отправлять, 1 — есть ошибки. Только стандартная библиотека."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEV = Path.home() / ".local/share/gas-pult-dev/venv/bin/python"      # среда разработки на сервере пульта
NEEDS = ("pytest", "ruff")
MANY = 60                                                            # тестовых файлов: дальше — в несколько процессов
COMMON = ("__init__.py", "README.md", "CLAUDE.md", "GEMINI.md", "AGENTS.md")     # такие файлы тесты создают у себя


def python() -> str:
    """Python, где есть pytest и ruff: текущий, иначе среда разработки сервера."""
    for exe in (sys.executable, str(DEV)):
        if Path(exe).exists() and subprocess.run([exe, "-c", "import " + ", ".join(NEEDS)], capture_output=True,
                                                 check=False).returncode == 0:
            return exe
    sys.exit("нет среды с pytest и ruff: pip install -e '.[dev]'")


def git(*args: str) -> list[str]:
    """Имена файлов от git: ``-z`` — как есть, а не «\\320\\270…» вместо русских букв."""
    r = subprocess.run(["git", *args, "-z"], cwd=ROOT, capture_output=True, text=True, check=False)
    return r.stdout.split("\0")


def changed(base: str = "origin/main") -> list[str]:
    """Файлы правки: коммиты ветки, незакоммиченное и новое; у переименованного — оба имени."""
    diff = ("diff", "--name-only", "--no-renames")
    return sorted({*git(*diff, f"{base}...HEAD"), *git(*diff, "HEAD"),
                   *git("ls-files", "--others", "--exclude-standard")} - {""})


def module(path: str) -> str:
    """``src/gas_pult/panel/sessions.py`` → ``panel.sessions``; не код пульта — пусто."""
    if not path.startswith("src/gas_pult/") or not path.endswith(".py"):
        return ""
    return path[len("src/gas_pult/"):-3].replace("/", ".").removesuffix(".__init__")


def imports(text: str) -> set[str]:
    """Модули пульта в импортах теста: ``from gas_pult.panel import sessions`` → ``panel``, ``panel.sessions``."""
    out = set()
    for m in re.finditer(r"(?:from|import)\s+gas_pult(?:\.([\w.]+))?(?:\s+import\s+(\([^)]*\)|[^\n#;]+))?", text):
        base = m[1] or ""
        out.add(base)
        out |= {f"{base}.{x}".strip(".") for x in re.findall(r"\w+", re.sub(r"\bas\s+\w+", "", m[2] or ""))}
    return out - {""}


def walks(text: str, suffix: str) -> bool:
    """Тест обходит исходники: ``glob("*.js")`` — файлы этого вида, ``(ROOT / …).rglob("*")`` — любые."""
    return bool(re.search(rf"glob\(\s*[\"'](?:\*\*/)?\*{re.escape(suffix)}[\"']", text)
                or re.search(r"\b(?:ROOT|REPO|SRC|WEB|PKG)\b.*glob\(\s*[\"']\*[\"']", text))


def why(test: str, text: str, files: list[str]) -> str:
    """Почему тест относится к правке; пусто — не относится."""
    got = None
    for f in files:
        name = f.rsplit("/", 1)[-1]
        if f == f"tests/{test}":
            return "изменён сам"
        if (mod := module(f)) and mod in (got := imports(text) if got is None else got):
            return f"импортирует {mod}"
        # имя файла — целиком: «hub.js» не должно находить «github.json»
        if name not in COMMON and re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text):
            return f"называет {name}"
        if f.startswith("src/") and walks(text, Path(f).suffix):
            return f"обходит файлы {Path(f).suffix}"
    return ""


def pick(files: list[str], folder: Path | None = None) -> dict[str, str]:
    """{тест: причина} — тесты, которых касается правка."""
    out = {}
    for p in sorted((folder or ROOT / "tests").glob("test_*.py")):
        if reason := why(p.name, p.read_text(encoding="utf-8"), files):
            out[p.name] = reason
    return out


def fragment(files: list[str]) -> tuple[bool, str]:
    """Правка кода — с фрагментом changelog.d (правила вклада). Без него — подсказка, не ошибка: бывают и мелочи."""
    r = subprocess.run([sys.executable, "tools/changelog_build.py", "--check"], cwd=ROOT, capture_output=True,
                       text=True, check=False)
    if r.returncode:
        return False, (r.stdout + r.stderr).strip()[-600:]
    code = any(f.startswith("src/") and "/whatsnew.d/" not in f for f in files)
    if code and not any(f.startswith("changelog.d/") and f != "changelog.d/README.md" for f in files):
        return True, "код изменён, а фрагмента changelog.d/<тема>.<тип>.md нет"
    return True, ""


def command(args: list[str], keep: str) -> tuple[bool, str]:
    """(прошло, текст ошибок). ``keep`` — какие строки вывода нужны при поломке."""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT / "src"), os.environ.get("PYTHONPATH")])))
    r = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    text = (r.stdout + r.stderr).strip()
    if r.returncode == 0:
        return True, ""
    lines = [x for x in text.splitlines() if re.search(keep, x)] or text.splitlines()
    return False, "\n".join(lines[-40:])


def tests(exe: str, names: list[str]) -> tuple[bool, str]:
    args = [exe, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not quarantine", "--tb=short"]
    if not names or len(names) > MANY:
        have = subprocess.run([exe, "-c", "import xdist"], capture_output=True, check=False).returncode == 0
        args += ["-n", str(max(2, (os.cpu_count() or 2) - 2)), "--dist", "loadfile"] if have else []
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT / "src"), os.environ.get("PYTHONPATH")])))
    r = subprocess.run([*args, *(f"tests/{n}" for n in names)], cwd=ROOT, env=env, capture_output=True, text=True,
                       check=False)
    text = r.stdout.strip()
    if r.returncode in (0, 5):                                       # 5 — всё выбранное в карантине
        return True, text.splitlines()[-1] if text else ""
    start = text.find("= FAILURES =")
    start = text.find("= ERRORS =") if start < 0 else start
    return False, (text[max(start, 0):][-6000:] + "\n" + r.stderr.strip()[-800:]).strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Проверка перед пулл-реквестом (подробно — в начале файла)")
    ap.add_argument("--list", action="store_true", help="показать выбранные тесты и причину")
    ap.add_argument("--fast", action="store_true", help="без тестов")
    ap.add_argument("--all", action="store_true", help="полный набор тестов")
    ap.add_argument("--base", default="origin/main", help="с чем сравнивать (по умолчанию origin/main)")
    a = ap.parse_args(argv)
    files = changed(a.base)
    chosen = {} if a.all or a.fast else pick(files)
    if a.list:
        for name, reason in chosen.items():
            print(f"{name} — {reason}")
        print(f"изменено файлов {len(files)}, тестов выбрано {len(chosen)}")
        return 0
    exe, t0 = python(), time.time()
    jobs = {
        "линтер": lambda: command([exe, "-m", "ruff", "check", ".", "--output-format", "concise"], r"^\S+:\d+"),
        "правила и опись API": lambda: command([exe, "tools/four_rules.py", "--no-tests"], "ОШИБКА|^- "),
        "записи об изменениях": lambda: fragment(files),
    }
    if a.all or chosen:
        jobs["тесты"] = lambda: tests(exe, list(chosen))
    bad = 0
    with ThreadPoolExecutor(len(jobs)) as pool:
        for name, job in {k: pool.submit(v) for k, v in jobs.items()}.items():
            ok, text = job.result()
            bad += not ok
            print(f"{'✓' if ok else '✗'} {name}" + ((": " if ok else ":\n") + text if text else ""))
    if not a.fast and not a.all and not chosen:
        print("тестов, связанных с правкой, нет")
    print(f"{'НЕ ПРОШЛО' if bad else 'можно отправлять'} · файлов в правке {len(files)}"
          + (f", тестовых файлов {len(chosen)}" if chosen else "") + f" · {time.time() - t0:.0f} с")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
