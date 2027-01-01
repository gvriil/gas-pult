"""``tools/check.py`` — одна команда проверки перед PR: выбор тестов, что считается правкой, что печатается (T754)."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_tool", ROOT / "tools/check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_imports_in_every_form():
    text = """
from gas_pult.panel import sessions, usage as u
from gas_pult import (
    jsonl,
    access as rules,
)
import gas_pult.messengers.wa
"""
    got = check.imports(text)
    assert {"panel", "panel.sessions", "panel.usage", "jsonl", "access", "messengers.wa"} <= got
    assert "rules" not in got and "panel.u" not in got                       # имя после as — не модуль


@pytest.mark.parametrize(("path", "want"), [
    ("src/gas_pult/panel/sessions.py", "panel.sessions"),
    ("src/gas_pult/messengers/__init__.py", "messengers"),
    ("src/gas_pult/web/index.html", ""),
    ("tools/check.py", ""),
])
def test_module_of_a_file(path, want):
    assert check.module(path) == want


def test_file_name_is_matched_whole():
    """«hub.js» не должно находить «github.json», иначе правка одной части страницы тянет десятки чужих тестов."""
    files = ["src/gas_pult/web/js/hub.js"]
    assert check.why("test_a.py", 'X = (WEB / "js" / "hub.js").read_text()', files)
    assert not check.why("test_b.py", 'X = read("integrations/github.json")', files)
    # «CLAUDE.md» тесты создают у себя во временной папке — правка правил репозитория их не касается
    assert not check.why("test_c.py", '(tmp_path / "CLAUDE.md").write_text("x")', ["CLAUDE.md"])


def test_walking_the_sources_counts_but_a_temp_folder_does_not():
    js = ["src/gas_pult/web/js/hub.js"]
    assert check.why("test_a.py", 'for f in (WEB / "js").glob("*.js"): pass', js)
    assert check.why("test_a.py", 'for f in (ROOT / "src").rglob("*"): pass', js)
    assert not check.why("test_a.py", 'for f in (WEB / "css").glob("*.css"): pass', js)
    assert not check.why("test_a.py", 'assert list(tmp_path.glob("*")) == []', js)


def test_pick_names_the_reason(tmp_path):
    for name, text in {
        "test_itself.py": "x = 1",
        "test_import.py": "from gas_pult import jsonl",
        "test_name.py": 'SRC = "jsonl.py"',
        "test_other.py": "from gas_pult import access",
    }.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    got = check.pick(["src/gas_pult/jsonl.py", "tests/test_itself.py"], tmp_path)
    assert got == {"test_import.py": "импортирует jsonl", "test_itself.py": "изменён сам",
                   "test_name.py": "называет jsonl.py"}


def test_change_is_commits_plus_worktree_plus_new_files(tmp_path, monkeypatch):
    """Коммит ветки, незакоммиченное, новое и переименованное; русское имя — как есть, а не «\\320\\270…»."""
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a], cwd=tmp_path, check=True,
                       capture_output=True)
    git("init", "-q", "-b", "main")
    for name in ("same.py", "committed.py", "edited.py", "old.py"):
        (tmp_path / name).write_text(f"{name}\n" * 9, encoding="utf-8")
    git("add", "."), git("commit", "-qm", "начало"), git("switch", "-qc", "feature/x")
    (tmp_path / "committed.py").write_text("иначе\n", encoding="utf-8")
    git("mv", "old.py", "new.py"), git("commit", "-qam", "правка")
    (tmp_path / "edited.py").write_text("иначе\n", encoding="utf-8")
    (tmp_path / "тема.исправлено.md").write_text("[общее] …\n", encoding="utf-8")
    monkeypatch.setattr(check, "ROOT", tmp_path)
    assert check.changed("main") == ["committed.py", "edited.py", "new.py", "old.py", "тема.исправлено.md"]


def test_code_without_a_fragment_is_a_hint_not_an_error():
    ok, text = check.fragment(["src/gas_pult/jsonl.py"])
    assert ok and "changelog.d/" in text
    assert check.fragment(["src/gas_pult/jsonl.py", "changelog.d/тема.исправлено.md"]) == (True, "")
    assert check.fragment(["tests/test_jsonl.py"]) == (True, "")


def test_only_errors_are_printed(monkeypatch, tmp_path):
    (tmp_path / "ok.py").write_text("print('шум ' * 50)", encoding="utf-8")
    (tmp_path / "bad.py").write_text("print('шум\\na.py:3: E501 длинно'); raise SystemExit(1)", encoding="utf-8")
    monkeypatch.setattr(check, "ROOT", tmp_path)
    assert check.command([check.sys.executable, "ok.py"], r"^\S+:\d+") == (True, "")
    assert check.command([check.sys.executable, "bad.py"], r"^\S+:\d+") == (False, "a.py:3: E501 длинно")


@pytest.mark.parametrize("broken", ["", "линтер", "тесты"])
def test_exit_code_and_one_line_per_part(broken, monkeypatch, capsys):
    monkeypatch.setattr(check, "python", lambda: "python")
    monkeypatch.setattr(check, "changed", lambda base: ["src/gas_pult/jsonl.py"])
    monkeypatch.setattr(check, "pick", lambda files: {"test_jsonl.py": "импортирует jsonl"})
    monkeypatch.setattr(check, "fragment", lambda files: (True, ""))
    monkeypatch.setattr(check, "command", lambda args, keep:
                        (False, "a.py:3: E501") if broken == "линтер" and "ruff" in args else (True, ""))
    monkeypatch.setattr(check, "tests", lambda exe, names:
                        (False, "FAILED test_x") if broken == "тесты" else (True, "3 passed"))
    assert check.main([]) == (1 if broken else 0)
    out = capsys.readouterr().out
    assert out.count("✓") == (3 if broken else 4) and out.count("✗") == bool(broken)
    assert ("НЕ ПРОШЛО" if broken else "можно отправлять") in out


def test_list_and_fast_do_not_run_tests(monkeypatch, capsys):
    ran = []
    monkeypatch.setattr(check, "python", lambda: "python")
    monkeypatch.setattr(check, "changed", lambda base: ["src/gas_pult/jsonl.py"])
    monkeypatch.setattr(check, "fragment", lambda files: (True, ""))
    monkeypatch.setattr(check, "command", lambda args, keep: (True, ""))
    monkeypatch.setattr(check, "tests", lambda *a: ran.append(a) or (True, ""))
    assert check.main(["--list"]) == 0 and check.main(["--fast"]) == 0
    assert not ran and "test_jsonl.py — импортирует jsonl" in capsys.readouterr().out
