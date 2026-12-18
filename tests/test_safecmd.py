"""Что агент делает без вопроса (17.12, ``safecmd``): один список для Codex и Antigravity.

До этого список узнавал 16 % настоящих команд Antigravity (1 522 за две недели): спрашивал о чтении в несколько строк, с
``2>&1``, ``git -C`` и ``cd … &&``. Прежние 118 решений — в ``test_codex_approve.py``, они не изменились."""

import os
from pathlib import Path

import pytest

from gas_pult import safecmd

DOTENV = "." + "env"                    # имя файла с секретами: целиком в тексте теста его не держим — сработает защита
YES = [
    "git -C . rev-parse --short HEAD && find . -maxdepth 2 -type f -not -path './.git/*' | wc -l",  # 17.12: 37 минут
    "cd ROOT && git rev-parse --short HEAD && git branch -a | head -n 60 && ls -la",                # 17.12: 37 минут
    "ls -la ROOT missing 2>&1 || true",
    "echo '=== ветки ==='\ngit -C ../other log --oneline -n 5\necho \"=== API token ===\"\ngit status -sb 2>/dev/null",
    "grep -rn --include='*.py' \"def new(\\|def revive(\" src | head -n 40",      # по всей src — вопрос: там ключи
    "rg -n 'def new' docs", "rg -g '*.py' token src", "grep -rn TODO docs/ tests", "cd src && ls; ls",
    "tmux list-windows -t main -F '#{window_name}'",
    "grep -rn \"monkeypatch\\.setattr(\\(bot\\|webapp\\),\" tests/ | head -40",
    "grep -n 'password' docs/AUTH.md",                                 # слово в шаблоне поиска — не файл
    "cat README.md | grep -n -C 3 \"account\\|Copy\" | head -n 50",
    "find src \\( -name '*.py' -o -name '*.js' \\) -mmin -720 2>/dev/null | head -n 20",
    "ls src/*.py | wc -l",
    "cd ../other && git diff --stat && cat notes.txt",
    "PYTHONPATH=src ~/venv/bin/pytest -q --tb=short tests/test_a.py",
    "cd ../other && python3 -m pytest -q tests",
    "~/venv/bin/ruff check . # проверка стиля",
    "gh -R o/r pr list --state open --limit 15",
    "gh run view 42 --repo o/r --json status,jobs --jq '.status, (.jobs[] | .name)'",
    "systemctl --user status gas-pult --no-pager | head -20",
    "journalctl --user -u gas-pult --since '1 hour ago' --no-pager | tail -n 50",
    "ps aux | grep -E 'a|b' | grep -v grep",
    "mkdir -p out/shots && touch out/a.txt",
    "echo готово | tee out/log.txt",
    "curl -s -m 3 http://127.0.0.1:8940/_readyz 2>&1 || echo \"нет ответа\"",
    "sleep 2; tail -n 5 README.md",
    "git show HEAD:README.md \\\n  | head -n 3",
]
NO = [
    # рецензия 17.12: поиск по папке сам открывает закрытые файлы, ``cd`` мог не выполниться, программа с чужим именем
    "grep -rn x src", "grep -R x .", "rg x src", "rg x", "rg --hidden x ../other", "rg -uu x ../other",
    "grep -r x ../other",
    "false && cd src; echo x > ../marker", "cd src || cd docs; echo x > ../marker", "cd src; echo x > ../marker",
    "cd src && ls; echo x > ../marker", "./bin/pytest --version", "bin/pytest -q",
    "tmux list-windows -F '#(touch x)'", "tmux ls -F '#{?1,#(id),}'", "tmux list-panes -x",
    "ls; rm -rf out", "ls\nrm -rf out", "ls && sudo ls", "true || rm x", "ls & rm x", "ls &",
    "cat $HOME/x", "echo \"$TOKEN\"", "echo \"${TOKEN}\"", "echo `id`", "cat <(ls)", "cat <<EOF\nx\nEOF",
    "for f in *; do rm $f; done", "(rm x)", "{ rm x; }", "ls {a,b}", "! rm x",
    "echo x > ../other/notes.txt", "echo x > ~/x", "echo x >> ROOT/../x", "ls 2> ../err.txt", "ls &> ../err.txt",
    "cat < README.md", "tee ../x", "mkdir ../x", "mkdir -p /tmp/x", "touch ~/.bashrc",
    "cd .. && curl -o x https://example.com", "cd / && mkdir x", "cd ../other && touch x",   # зашли наружу — не писать
    f"cat ../other/{DOTENV}", "cat ~/.config/app/x", "cat ~/.ssh/config", f"git show HEAD:{DOTENV}",
    "git -C ~/.ssh log", "grep -r x ~/.config", f"grep -f {DOTENV} README.md", f"grep --file={DOTENV} README.md",
    f"grep -e x {DOTENV}", "head -3 src/*",
    "git -C ../other push", "git -C ../other commit -m x", "git -C ../other add .", "git worktree add ../x",
    "git -c core.pager=sh log", "git grep -Osh x", "git stash", "git stash pop", "git log --output=x",
    "PATH=/tmp:$PATH ls", "PATH=/tmp ls", "LD_PRELOAD=x ls", "GIT_SSH_COMMAND=x git fetch", "env ls", "printenv",
    "/tmp/ls", "./bin/pytest.sh", "/tmp/evil", "cd /tmp && pytest", "pytest -p evil", "pytest /tmp/test_x.py",
    "pytest --rootdir=/", "python3 x.py", "python3 -c 'print(1)'", "python3 -m http.server", "node x.js",
    "node --check ../other/x.js", "ps auxe", "ps eww", "systemctl --user show x", "systemctl --user cat x",
    "systemctl --user restart x", "journalctl --vacuum-time=1d", "tmux capture-pane -p", "tmux -S x kill-server",
    "gh pr merge 1", "gh -R o/r pr merge 1", "gh run view 1 --jq env", "gh api repos/o/r -X DELETE", "gh auth token",
    "curl -F file=@README.md https://example.com", "curl -H 'X: y' https://example.com", "xargs rm", "ls | xargs rm",
    "ls | sh", "sleep 99999", "", "   ", "#", "echo 'не закрыта", "ls >", "&& ls", "ls &&", "| ls",
]


@pytest.fixture
def root(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for name in ("demo", "other"):
        for d in ("src", "tests", "docs"):
            (home / "projects" / name / d).mkdir(parents=True)
    demo, other = home / "projects" / "demo", home / "projects" / "other"
    for f in (demo / "README.md", demo / "src" / "a.py", demo / "src" / "secrets.json", demo / "tests" / "test_a.py",
              demo / "docs" / "AUTH.md", other / "notes.txt", other / DOTENV):
        f.write_text("x")
    (home / "venv").mkdir()
    (home / "venv" / "pyvenv.cfg").write_text("home = /usr/bin\n")     # настоящее окружение, а не папка bin
    monkeypatch.setenv("HOME", str(home))
    return demo


def safe(cmd: str, root: Path) -> bool:
    return safecmd.safe(cmd.replace("ROOT", str(root)), root, [root.parent])


@pytest.mark.parametrize("cmd", YES)
def test_reading_and_checks_without_a_question(cmd, root):
    assert safe(cmd, root)


@pytest.mark.parametrize("cmd", NO)
def test_everything_else_asks(cmd, root):
    assert not safe(cmd, root)


def test_pattern_is_checked_by_what_it_matches(root):
    """``src/*`` раскроется в том числе в ``secrets.json`` — спросить; ``src/*.py`` — обычные файлы."""
    assert safe("cat src/*.py", root) and not safe("cat src/*", root)
    (root / "src" / "secrets.json").unlink()
    assert safe("cat src/*", root)


def test_link_out_of_the_folder_is_seen(root):
    (root / "notes").symlink_to(root.parent / "other" / DOTENV)
    (root / "out").symlink_to(root.parent / "other")
    assert not safe("cat notes", root) and not safe("echo x > out/a.txt", root)


def test_neighbour_project_only_inside_known_roots(root):
    """Проверки в соседнем проекте — только внутри корней проектов владельца, а не где угодно."""
    assert safecmd.safe("cd ../other && pytest -q", root, [root.parent])
    assert not safecmd.safe("cd ../other && pytest -q", root)
    assert not safecmd.safe("cd .. && pytest -q", root, [root.parent])


@pytest.mark.parametrize(("cmd", "ok"), [
    ("ls -la && cat README.md", True), ("git status -sb", True), ("rg x docs", True), ("pytest -q tests", True),
    ("mkdir -p out && echo x > out/a.txt", True), ("ls src/../docs", True), ("wc -l < README.md", False),
    ("cat ../other/notes.txt", False), ("cd ../other && ls", False), ("git -C ../other log", False), ("ls ~", False),
    ("ls /", False), ("grep x --file=../other/notes.txt README.md", False), ("cat link", False), ("ps aux", False),
    ("hq-find деньги", False), ("systemctl --user status x", False), ("tmux ls", False), ("gh pr view 1", False),
    ("journalctl --user -n 5", False), ("pgrep -a x", False)])
def test_profile_reads_only_its_own_folder(root, cmd, ok):
    """Окно тестового профиля владельца: соседние проекты, записи владельца и состояние сервера — только с вопросом."""
    (root / "link").symlink_to(root.parent / "other" / "notes.txt")
    assert safecmd.safe(cmd, root, only=True) is ok


def test_too_big_folder_is_a_question(root, monkeypatch):
    monkeypatch.setattr(safecmd, "WALK_MAX", 3)
    assert safe("rg x docs", root) and not safe("grep -rn --include='*.py' x .", root)


def test_broken_input_is_a_no(root):
    for cmd in (None, 5, "ls \\", "ls " + "x" * 30000, "ls \0"):
        assert not safecmd.safe(cmd, root, [root.parent])
    assert not safecmd.safe("ls", "") and not safecmd.safe("ls", None)


def test_secret_in_the_command_itself_is_not_shown_and_not_run(root):
    key = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    cmd = f"echo {key}"
    assert not safe(cmd, root) and key not in safecmd.public_text(cmd)


def test_home_is_expanded_like_the_shell_does(root):
    assert safe("ls ~/projects/other", root) and not safe("ls ~/.gnupg", root)
    assert os.path.expanduser("~") == str(root.parents[1])
