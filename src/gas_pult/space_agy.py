"""Google Antigravity (Gemini) в пространстве — шаг 2 (владелец 18.12: «Пространства… Программы agy в пространстве нет,
окно Antigravity пространство не открывает — надо добавить»; Antigravity — только другим пользователям Ubuntu, изоляция
на уровне ОС).

- Программа — общая копия ``/usr/local/bin/agy`` (владелец поставил 18.12): её видят все пользователи Ubuntu, папку
  владельца — нет.
- Окно — в tmux пространства, от его пользователя Linux; ``HOME`` окна — ``config/agy`` пространства (папку создаёт
  ``pult-tenant``; служба ``pult-share`` открывает историю группе пульта, файл входа остаётся только пространству).
- Историю пульт читает тем же кодом, что у участников: ``agy_journal.data_dir`` ищет папку ``agy`` рядом с
  ``config/claude`` — это и есть ``config/agy``.
- Вход Google — окно «Вход Gemini» (``login_window``): ``agy login --no-browser`` печатает ссылку и ждёт код. Входит
  владелец (все учётки — его тестовые профили, decisions/0013).

- Автопилот (владелец 19.12: «всё должно происходить под капотом, всегда bypass и автопилот; спрашиваем только удаление
  и критические невозвратные изменения»): ``AUTOPILOT`` — настройки на этот запуск (``--settings``, ``settings.json``
  пространства не меняем). Команды, файлы, сеть, MCP — без вопроса (правила ``allow``), правки файлов — тоже
  (``agentMode: accept-edits``), план — без ожидания отзыва. Вопрос остаётся только на удаление и необратимое
  (``ASK``; у agy ``ask`` сильнее ``allow``). Режим ``auto`` agy здесь недоступен (нужна песочница), а пространство и
  так отделено от системы на уровне ОС. Проверено 19.12 в alexey-354: ``ls``, ``git status``, ``echo >`` — без вопроса,
  ``rm`` — вопрос «Run this command?».

Чего нет (первая версия): переноса разговора между Claude и Gemini — смена поставщика начинает новый разговор в той же
папке, прежний остаётся в истории.
"""

from __future__ import annotations

import contextlib
import json
import shlex
import shutil
import subprocess
from pathlib import Path

from gas_pult import agy_journal, tenants

BIN_PATH = "/usr/local/bin:/usr/bin:/bin"       # где пространство находит общую копию (без папок владельца)
TOKEN = Path(".gemini") / "antigravity-cli" / "antigravity-oauth-token"   # только «есть ли», не читаем
# agy 1.6 пишет вход в «…-token-unified» (и «…-unified-session»), прежние версии — в «…-token»: годится любой
TOKENS = "antigravity-oauth-token*"
MARK = "antigravity"
DEFAULT_EFFORT = "high"           # усилие по умолчанию — явное, не «Авто» программы
LOGIN = "Вход Gemini"
# Удаление и необратимое — всегда вопрос (agy: слово или начало команды, docs/permissions «command(prefix)»)
ASK = tuple(f"command({c})" for c in (
    "rm", "rmdir", "unlink", "shred", "truncate", "dd", "mkfs", "wipefs",
    "git clean", "git reset --hard", "git push --force", "git push -f", "git push --delete", "git branch -D",
    "git checkout --", "git restore", "git stash drop", "git stash clear", "git filter-branch"))
# Остальное — разрешено правилом ``allow`` (порядок agy: deny > ask > allow). Не ``toolPermission: always-proceed``:
# проверено 19.12 на agy 1.6.0 — при нём правила ``ask`` не действуют, ``rm`` идёт без вопроса.
ALLOW = ("command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "download_url(*)", "mcp(*)")
AUTOPILOT = {"agentMode": "accept-edits", "artifactReviewPolicy": "always-proceed", "allowNonWorkspaceAccess": True,
             "permissions": {"allow": list(ALLOW), "ask": list(ASK)}}


def binary() -> str:
    """Общая копия ``agy`` для пространств; нет — пусто."""
    return shutil.which("agy", path=BIN_PATH) or ""


def home(slug: str, base_root: Path | None = None) -> Path:
    return tenants.paths(slug, base_root)["config_agy"]


def logged_in(slug: str, base_root: Path | None = None) -> bool:
    """Вход Google в пространстве сделан: файл входа есть (содержимое пульт не читает — он 0600 пространства)."""
    try:
        return any((home(slug, base_root) / TOKEN.parent).glob(TOKENS))
    except OSError:
        return False


def ready(slug: str, base_root: Path | None = None) -> bool:
    return bool(binary()) and logged_in(slug, base_root)


def models(slug: str, base_root: Path | None = None, wait: bool = False, run=None) -> list[dict]:
    """Модели Gemini (``agy models``) для пространства: запуск от его пользователя (``space_sessions.sh``: его HOME и
    вход Google), кэш на час и обновление в фоне — как у владельца (``agy_journal.models_cached``). Список ещё не
    получен или вход не сделан — пусто (окно запустится с усилием по умолчанию, без догадок о модели)."""
    script = (f"export PATH={shlex.quote(tenants.path_env(slug, base_root))}; "
              f"env HOME={shlex.quote(str(home(slug, base_root)))} agy models")

    def load():
        from gas_pult import space_sessions  # лениво: space_sessions тяжелее и нужен только здесь
        try:
            return agy_journal.parse_models_output((run or space_sessions.sh)(slug, script, 60)) or None
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return None

    val, _, _ = agy_journal._bg.get(("space-models", slug), agy_journal.MODELS_TTL, load, None, wait)
    return val or []


def command(slug: str, path: str = "", sid: str = "", model: str = "", effort: str = "", args: str = "",
            base_root: Path | None = None) -> str:
    """Команда окна: PATH пространства, ``HOME`` — его ``config/agy``; папка окна — доверенная на этот запуск
    (``--settings``, как у владельца) и автопилот (``AUTOPILOT``); ``sid`` — продолжить этот разговор
    (``--conversation``)."""
    cmd = (f"export PATH={shlex.quote(tenants.path_env(slug, base_root))}; "
           f"env HOME={shlex.quote(str(home(slug, base_root)))} agy")
    pick = {"model": agy_journal.valid_model(model), "effort": agy_journal.valid_effort(effort)}
    with contextlib.suppress(OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        # явные модель и усилие, а не «Авто» программы (владелец 19.12): первая модель списка, если человек не выбрал
        pick = agy_journal.explicit(pick, models(slug, base_root))
    if m := pick["model"]:
        cmd += f" --model {shlex.quote(m)}"
    cmd += f" --effort {pick['effort'] or DEFAULT_EFFORT}"
    cmd += f" --settings {shlex.quote(settings(path))}"
    if s := agy_journal.valid_sid(sid):
        cmd += f" --conversation {s}"
    return cmd + (f" {args}" if args else "")


def settings(path: str = "") -> str:
    """JSON для ``agy --settings``: автопилот (``AUTOPILOT``) и доверие к папке окна — только на этот запуск."""
    return json.dumps({**json.loads(agy_journal.trust_settings(path)), **AUTOPILOT}, ensure_ascii=False,
                      separators=(",", ":"))


def _tmux(slug: str, base_root: Path | None = None):
    if not tenants.enabled(base_root):
        raise RuntimeError("пространства выключены: не сделана настройка (bin/pult-tenant-setup)")
    if not tenants.load(slug, base_root):
        raise RuntimeError(f"нет пространства {slug}")
    if not tenants.ready(slug, base_root):
        raise RuntimeError(f"sudo не пускает пульт в пространство {slug} — см. docs/TENANTS.md, «Проверка»")
    if not binary():
        raise RuntimeError("Gemini для пространств не установлен: нет общей копии /usr/local/bin/agy")
    return tenants.tmux_of(slug, base_root=base_root)


def new_window(slug: str, name: str, path: str, sid: str = "", model: str = "", effort: str = "",
               base_root: Path | None = None) -> str:
    """Окно Antigravity в пространстве. ``sid`` — продолжить разговор и пометить им окно; пусто — новый разговор."""
    tm = _tmux(slug, base_root)
    return tm.new_window(name, path or str(tenants.paths(slug, base_root)["home"]),
                         command(slug, path, sid, model, effort, base_root=base_root), mark=MARK,
                         **({"sid": sid} if agy_journal.valid_sid(sid) else {}))


def login_window(slug: str, base_root: Path | None = None) -> str:
    """Окно «Вход Gemini»: ``agy login --no-browser`` от пользователя пространства — ссылка на экране, код — в поле.
    Уже открыто — то же окно (второе не нужно)."""
    tm = _tmux(slug, base_root)
    if w := next((x for x in tm.windows() if x.get("name") == LOGIN), None):
        return w["id"]
    cmd = (f"export PATH={shlex.quote(tenants.path_env(slug, base_root))}; "
           f"env HOME={shlex.quote(str(home(slug, base_root)))} agy login --no-browser")
    return tm.new_window(LOGIN, str(tenants.paths(slug, base_root)["home"]), cmd, mark=MARK)
