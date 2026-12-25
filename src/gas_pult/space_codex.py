"""Codex (OpenAI) в пространстве — по образцу ``space_agy`` (владелец 25.12: у тестового пространства Кости Пивоварова
должны быть «все мои подписки… Antigravity, OpenRouter, Codex, Claude… чтобы не нужно было нигде заходить»).

- Программа — общая копия ``/usr/local/bin/codex`` (статический бинарник из ``@openai/codex``; ставит владелец командой
  ``sudo install -m 755 …``, см. docs/TENANTS.md): папку владельца (``~/.local``) пространство не видит.
- Окно — в tmux пространства, от его пользователя Linux; ``CODEX_HOME`` — ``config/codex`` пространства (создаёт
  ``pult-tenant``; служба ``pult-share-<slug>`` открывает журналы группе пульта, ``auth.json`` остаётся только
  пространству: ``tenant_admin.SECRET_NAMES``).
- Вход — СВОЙ у пространства: ``codex login --device-auth`` в пространстве (окно «Вход Codex»). Файл входа владельца
  НЕ копируем: refresh-токен OpenAI ротируется (каждое обновление выдаёт новый, старый перестаёт работать;
  developers.openai.com/siwc/…/profiles-and-sessions: «serialize refreshes… so two processes do not race a rotating
  token»), и копия на двоих выбила бы вход владельца. Свой вход в пространстве — своя цепочка токенов; владелец входит
  один раз (его подписка, решение 0014 п. 3), либо сам человек — в свой аккаунт ChatGPT: режим тот же, меняется только
  то, чей аккаунт подтвердил вход.
- Журналы Codex читает тот же ``codex_journal``: ``Codex._base(home)`` находит ``config/codex/sessions`` рядом с
  ``config/claude`` окна.

Чего нет (первая версия): переноса разговора между Claude/Gemini и Codex при смене — начинается новый разговор
в той же папке; «Корзина»/удаление чата Codex пространства.
"""

from __future__ import annotations

import shlex
import shutil
from pathlib import Path

from gas_pult import codex_journal, harness, tenants

BIN_PATH = "/usr/local/bin:/usr/bin:/bin"      # где пространство находит общую копию (без папок владельца)
MARK = "codex"
LOGIN = "Вход Codex"
AUTH = "auth.json"                              # вход ChatGPT: только «есть ли», содержимое пульт не читает
EFFORTS = ["low", "medium", "high", "xhigh"]    # запасной список: у каждой модели — свой, из ``models_cache.json``


def binary() -> str:
    """Общая копия ``codex`` для пространств; нет — пусто."""
    return shutil.which("codex", path=BIN_PATH) or ""


def home(slug: str, base_root: Path | None = None) -> Path:
    return tenants.paths(slug, base_root)["config_codex"]


def logged_in(slug: str, base_root: Path | None = None) -> bool:
    """Вход в пространстве сделан: ``auth.json`` есть (открывать его пульту нечем — файл 0600 пространства)."""
    try:
        return (home(slug, base_root) / AUTH).is_file()
    except OSError:
        return False


def ready(slug: str, base_root: Path | None = None) -> bool:
    return bool(binary()) and logged_in(slug, base_root)


def catalog(slug: str, base_root: Path | None = None) -> list[dict]:
    """Модели подписки пространства: ``models_cache.json`` пишет сам Codex в его ``CODEX_HOME`` (пульт читает)."""
    return codex_journal.catalog(home(slug, base_root))


def command(slug: str, path: str = "", sid: str = "", model: str = "", effort: str = "",
            base_root: Path | None = None) -> str:
    """Команда окна: PATH пространства, ``CODEX_HOME`` — его ``config/codex``; запросы «разрешить?» проверяет сам
    Codex (``approvals_reviewer=auto_review``, как у владельца), «обновиться?» не спрашивает. ``sid`` — продолжить
    разговор (``codex resume``)."""
    h = harness.HARNESSES[MARK]
    cmd = h.launch(codex_journal.valid_sid(sid), resume=bool(codex_journal.valid_sid(sid)), path=path,
                   guest_home=home(slug, base_root), auto="1", model=model, effort=effort, binary=binary() or "codex")
    return f"export PATH={shlex.quote(tenants.path_env(slug, base_root))}; {cmd}"


def _tmux(slug: str, base_root: Path | None = None):
    if not tenants.enabled(base_root):
        raise RuntimeError("пространства выключены: не сделана настройка (bin/pult-tenant-setup)")
    if not tenants.load(slug, base_root):
        raise RuntimeError(f"нет пространства {slug}")
    if not tenants.ready(slug, base_root):
        raise RuntimeError(f"sudo не пускает пульт в пространство {slug} — см. docs/TENANTS.md, «Проверка»")
    if not binary():
        raise RuntimeError("Codex для пространств не установлен: нет общей копии /usr/local/bin/codex")
    return tenants.tmux_of(slug, base_root=base_root)


def new_window(slug: str, name: str, path: str, sid: str = "", model: str = "", effort: str = "",
               base_root: Path | None = None) -> str:
    """Окно Codex в пространстве. ``sid`` — продолжить разговор; пусто — новый."""
    tm = _tmux(slug, base_root)
    return tm.new_window(name, path or str(tenants.paths(slug, base_root)["home"]),
                         command(slug, path, sid, model, effort, base_root=base_root), mark=MARK,
                         **({"sid": codex_journal.valid_sid(sid)} if codex_journal.valid_sid(sid) else {}))


def login_window(slug: str, base_root: Path | None = None) -> str:
    """Окно «Вход Codex»: ``codex login --device-auth`` от пользователя пространства — ссылка и код на экране; человек
    открывает ссылку в браузере и вводит код. Уже открыто — то же окно."""
    tm = _tmux(slug, base_root)
    if w := next((x for x in tm.windows() if x.get("name") == LOGIN), None):
        return w["id"]
    cmd = (f"export PATH={shlex.quote(tenants.path_env(slug, base_root))}; "
           f"env CODEX_HOME={shlex.quote(str(home(slug, base_root)))} {shlex.quote(binary())} login --device-auth")
    return tm.new_window(LOGIN, str(tenants.paths(slug, base_root)["home"]), cmd, mark=MARK)
