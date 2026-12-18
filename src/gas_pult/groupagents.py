"""Вопросы владельца в группе — на его подписках (владелец 16.12: «чтобы бот работал на моих подписках Google, OpenAI и
Anthropic, поскольку я это использую сам»).

Только вопросы самого владельца (``botparts/group.py`` сверяет Telegram ID) — с его аккаунта или с другого, который он
сам указал в тестовом профиле (``lab.py``, 17.12: «через аккаунт… задаю я»). Вопросы партнёров идут через ключ API
(``groupchat.ask``): условия всех трёх поставщиков не дают пропускать чужие запросы через личную подписку —
https://code.claude.com/docs/en/legal-and-compliance («route requests through … plan credentials on behalf of their
users»), https://antigravity.google/terms §6 («sharing, pooling»), https://learn.chatgpt.com/docs/auth («untrusted or
public environments»); сверено 16.12.2026.

Программы запускаются под пользователем владельца: вход остаётся у него (копия — только для Antigravity, ниже).
Ответ читает вся группа, а в вопрос попадают слова партнёров, поэтому каждая заперта в папке знаний:

- **Claude Code** — только инструменты чтения, без MCP и без настроек владельца: вне папки — отказ;
- **Codex** — профиль прав ``grp``: его команды видят только папку знаний и саму программу, без сети и без записи;
- **Antigravity** сам чтение не ограничивает — запускается в ``bwrap``: виден только файл программы, папка знаний и
  временный дом с копией входа; чтение дома, команды и запись запрещены настройками. Ответ с куском входа не уходит.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import time
import uuid
from pathlib import Path

from gas_pult import groupchat, harness, space_sessions, tenants

TITLES = {"claude": "Claude", "codex": "ChatGPT", "agy": "Gemini"}
SUBS = {"claude": "claude", "codex": "codex", "agy": "antigravity"}       # имя подписки в тестовом профиле (lab.py)
NAMES = {"claude": "claude|клод", "codex": r"codex|кодекс|(?:chat|чат)?\s?gpt|гпт", "agy": "gemini|джемини|гемини|agy"}
PREFIX = {k: re.compile(rf"^(?:{v})\s*[:,—-]\s*", re.I) for k, v in NAMES.items()}
TIMEOUT = 280
AGY_TOKEN = Path(".gemini/antigravity-cli/antigravity-oauth-token")
AGY_SETTINGS = {"allowNonWorkspaceAccess": False, "trustedWorkspaces": ["/k"], "permissions": {
    "allow": ["read_file(/k)", "list_dir(/k)", "grep_search(/k)", "find_by_name(/k)", "view_file(/k)"],
    "deny": ["read_file(/h)", "command(*)", "write_file(*)"]}}


def pick(text: str, default: str) -> tuple[str, str]:
    """«gpt: вопрос» → ("codex", "вопрос"); без имени — выбор владельца по умолчанию."""
    for k, rx in PREFIX.items():
        if m := rx.match(text):
            return k, text[m.end():].strip()
    return default, text


def run(cmd: list[str], text: str, cwd: Path, env: dict | None = None) -> str:
    try:
        r = subprocess.run(cmd, input=text, cwd=cwd, env=env, capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(type(e).__name__) from None
    if r.returncode != 0 and not r.stdout.strip():
        raise RuntimeError(f"код {r.returncode}")
    return r.stdout.strip()


def clean_env() -> dict:
    """Только нужное для запуска: ни ключей, ни адресов чужих поставщиков из окружения службы."""
    keep = ("HOME", "PATH", "USER", "LANG", "LC_ALL", "TZ", "CODEX_HOME", "CLAUDE_CONFIG_DIR")
    return {k: v for k, v in os.environ.items() if k in keep}


def claude(text: str, root: Path, base: str = "claude") -> str:
    out = run([*shlex.split(base), "-p", "--output-format", "json", "--tools", "Read,Grep,Glob", "--strict-mcp-config",
               "--setting-sources", "project", "--permission-mode", "default", "--no-session-persistence",
               "--max-turns", str(groupchat.MAX_TURNS), "--append-system-prompt", groupchat.RULES],
              text, root, clean_env())
    try:
        d = json.loads(out)
    except ValueError:
        return ""
    return "" if d.get("is_error") else str(d.get("result") or "").strip()


def codex(text: str, root: Path) -> str:
    b = harness.HARNESSES["codex"].binary()
    if not b:
        raise RuntimeError("Codex не установлен")
    p = Path(b).resolve()
    home = p.parents[1] if p.parent.name == "bin" else p.parent
    fs = f'{{":minimal"="read",{json.dumps(str(home))}="read",":workspace_roots"={{"."="read"}}}}'
    off = [x for f in ("apps", "plugins", "remote_plugin", "memories", "computer_use", "browser_use", "in_app_browser")
           for x in ("-c", f"features.{f}=false")]
    return run([b, "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
                "-c", 'default_permissions="grp"', "-c", f"permissions.grp.filesystem={fs}", *off, "-"],
               f"{groupchat.RULES}\n\n{briefing(root, 'команды grep -rn и sed -n')}\n\n{text}", root, clean_env())


def briefing(root: Path, tool: str) -> str:
    """Описания целиком и список файлов — Codex и Antigravity иначе ищут вслепую и сдаются."""
    docs = "\n\n".join(f"### {p.name}\n{p.read_text(errors='replace')}" for p in sorted(root.glob("*.md")))[:60_000]
    files = sorted(str(p.relative_to(root)) for p in root.rglob("*")
                   if p.suffix in (".py", ".md", ".toml", ".yml") and p.is_file()
                   and not {".git", "tests", "templates"} & set(p.relative_to(root).parts))[:700]
    out = f"Описания проекта:\n{docs}\n\nФайлы папки:\n" + "\n".join(files)
    out = out.encode()[:100_000].decode(errors="ignore")       # один аргумент команды — не больше 128 КБ
    return out + f"\n\nНет ответа в описаниях — найди его в файлах ({tool}), прежде чем отвечать."


def jail(home: Path, root: Path, binary: Path) -> list[str]:
    """``bwrap``: из системы — программы и сертификаты, от владельца — ничего, кроме временного дома."""
    ro = [x for p in ("/usr", "/etc/ssl", "/etc/resolv.conf", "/etc/hosts", "/etc/ca-certificates")
          for x in ("--ro-bind-try", p, p)]
    return ["bwrap", "--die-with-parent", "--unshare-all", "--share-net", *ro,
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--bind", str(home), "/h",
            "--ro-bind", str(root), "/k", "--ro-bind", str(binary), "/agy", "--clearenv", "--setenv", "HOME", "/h",
            "--setenv", "PATH", "/usr/bin", "--setenv", "LANG", "C.UTF-8", "--chdir", "/k"]


def leaks(answer: str, token: str) -> bool:
    """В ответе есть кусок входа (любые 16 знаков подряд из длинных строк файла)."""
    body = re.sub(r"\s", "", answer)
    return any(s[i:i + 16] in body for s in re.findall(r"[\w./+=-]{20,}", token) for i in range(0, len(s) - 15))


def agy(text: str, root: Path, data: Path) -> str:
    b, src = harness.HARNESSES["antigravity"].binary(), Path.home() / AGY_TOKEN
    if not b or not shutil.which("bwrap") or not src.is_file():
        raise RuntimeError("Antigravity не готов: нет программы, входа или bwrap")
    home = data / "group-agents" / f"agy-{uuid.uuid4().hex[:8]}"      # свой у каждого вопроса: групп может быть две
    (home / AGY_TOKEN).parent.mkdir(parents=True, mode=0o700)
    home.chmod(0o700)
    try:
        shutil.copy2(src, home / AGY_TOKEN)
        out = run([*jail(home, root, Path(b).resolve()), "/agy", "--sandbox", "--settings", json.dumps(AGY_SETTINGS),
                   "--print-timeout", "240s",
                   "-p", f"{groupchat.RULES}\n\n{briefing(root, 'поиск и чтение файлов')}\n\n{text}"], "", root)
        if leaks(out, src.read_text(errors="ignore")):
            raise RuntimeError("в ответе был вход — не отправляю")
    finally:
        shutil.rmtree(home, ignore_errors=True)
    if re.search(r"RESOURCE_EXHAUSTED|quota reached|no output produced", out):
        raise RuntimeError("квота Antigravity исчерпана или нет ответа")
    return out


def ask(kind: str, text: str, root: Path, data: Path, base: str = "claude") -> str:
    """Ответ по подписке владельца. Не вышло (лимит, вход, сбой) — RuntimeError: ответит общая модель."""
    out = claude(text, root, base) if kind == "claude" else codex(text, root) if kind == "codex" else \
        agy(text, root, data)
    if not out:
        raise RuntimeError("пустой ответ")
    return out


# ---------- папка знаний: одна на всех, хозяин — пространство ----------
def knowledge(slug: str, data: Path, sh=None, git=None) -> Path:
    """Копия папки знаний пространства для программ владельца: описания ``*.md`` — каждый раз, репозитории — по их
    адресам, не чаще раза в час. Владелец пополняет только папку пространства."""
    sh = sh or space_sessions.sh
    # без входа владельца: адрес закрытого репозитория в папке пространства его кода сюда не принесёт
    git = git or (lambda *a: subprocess.run(["git", "-c", "credential.helper=", *a], capture_output=True, timeout=60,
                                            check=False, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}))
    src = tenants.paths(slug)["home"] / "projects" / groupchat.FOLDER
    dst = data / "group-knowledge" / slug
    dst.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw = sh(slug, f"cd {shlex.quote(str(src))} && tar -czf - *.md | base64 -w0")
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(raw.strip().splitlines()[-1])), mode="r:gz") as t:
        items = [m for m in t.getmembers() if m.isfile() and "/" not in m.name and m.name.endswith(".md")]
        for old in dst.glob("*.md"):
            old.unlink()
        t.extractall(dst, members=items, filter="data")
    urls = sh(slug, f"cd {shlex.quote(str(src))} && for d in */.git; do git -C $d/.. remote get-url origin; done; true")
    keep = set()
    for url in urls.split():
        if not (m := re.fullmatch(r"https://github\.com/[\w.-]+/([\w-][\w.-]*?)(?:\.git)?", url)):
            continue
        repo = dst / m[1]
        keep.add(repo.name)
        head = repo / ".git" / "FETCH_HEAD"
        if not repo.is_dir():
            git("clone", "-q", "--depth", "1", url, str(repo))
        elif not head.exists() or time.time() - head.stat().st_mtime > 3600:
            git("-C", str(repo), "pull", "-q", "--ff-only")
    for old in dst.iterdir():                                   # репозиторий убрали из пространства — убираем и копию
        if old.is_dir() and old.name not in keep:
            shutil.rmtree(old, ignore_errors=True)
    return dst
