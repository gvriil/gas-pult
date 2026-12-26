"""Изолированные демо-пространства (задача 25): что видит пульт.

Пространство — отдельный пользователь Linux ``pult_t_<slug>`` (дефисы в имени — «_») и папка
``/srv/pult/tenants/<slug>/`` на своём образе ext4 (дисковый лимит), свой сервер tmux (служба systemd в своём slice с
лимитами памяти, процессора и числа процессов) и своя папка Claude Code. Создаёт, бэкапит и удаляет пространства
владелец — скриптом ``bin/pult-tenant`` через sudo (``tenant_admin.py``); подробно — ``docs/TENANTS.md``.

Пульт с пространством только работает: окна — ``sudo -n -u pult_t_<slug> tmux -S <сокет>`` (``tmux.Tmux(user=…)``),
описание и журналы — на чтение через группу ``pult-ro``. Без настройки (``bin/pult-tenant-setup``: правило sudo и
отметка ``<root>/.enabled``) функция выключена — ``enabled()`` ложно, пульт работает как раньше.

Модель: по умолчанию — профиль с ключом API (OpenRouter, GLM, DeepSeek; для юрисдикции RU — только российские профили,
те же правила стран, что в ``models.allowed``). Подписка владельца в пространство не копируется; вход в Claude внутри —
только вручную владельцем (``pult-tenant login``), с предупреждением ``LOGIN_WARNING``.

API для экрана пространств (часть C): ``status()`` — включено ли и список (``public``), ``tmux_of`` и ``new_window`` —
как пульт открывает окно в пространстве, ``command`` — команда запуска Claude Code в нём.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shlex
import subprocess
import time
from datetime import date
from pathlib import Path

from gas_pult import chatmode, models, personal_memory, personas, space_budget
from gas_pult.tmux import Tmux

ROOT = "/srv/pult/tenants"
PREFIX = "pult_t_"
SLUG = re.compile(r"^[a-z][a-z0-9-]{0,22}[a-z0-9]$")   # 2–24 знака: имя пользователя pult_t_… — до 31
MARKER = ".enabled"                                     # пишет pult-tenant-setup: правило sudo на месте
META = "tenant.json"
BUDGET = "budget.json"
GROUP_RO = "pult-ro"                                    # пульт читает описание и журналы пространств
GROUP_TENANTS = "pult-tenants"                          # все пользователи пространств: им пульт — sudo -u
DEFAULT_PERSONA = "business_owner"
DEFAULT_BUDGET = 3.0                                    # USD в день
JURISDICTION = re.compile(r"^[A-Z]{2}$")
LOGIN_WARNING = ("Вход в Claude в пространстве — только для ваших тестов. Подписка Claude — личная (условия "
                 "Consumer): не давайте её клиентам и не копируйте её токены в пространства. Для демо — профиль с "
                 "ключом API.")
READY_TTL = 60                                          # секунд: как часто заново проверять sudo, если не пускает
READY_OK_TTL = 300                                      # …а если пускает — реже (26.12: 10 пространств × 2 процесса = 20 в минуту)
SUDO_TIMEOUT = 5

# Устройство папки пространства: путь → (права, чья группа). «own» — личная группа пользователя пространства,
# GROUP_RO — пульт читает. Всё остальное — только пользователь пространства.
LAYOUT = {
    "home": (0o700, "own"),
    "config": (0o710, GROUP_RO),
    "config/claude": (0o710, GROUP_RO),                 # CLAUDE_CONFIG_DIR: вход и настройки — не для пульта
    "config/claude/projects": (0o2750, GROUP_RO),       # журналы сессий: расход и ответы читает пульт
    "config/agy": (0o2750, GROUP_RO),                   # данные Antigravity (~/.gemini — ссылка сюда): читает пульт
    "config/codex": (0o2750, GROUP_RO),                 # CODEX_HOME: журналы — пульту, auth.json — только пространству
    "config/profiles": (0o700, "own"),                  # файлы настроек профилей с ключом (0600)
    "run": (0o700, "own"),
    "run/tmux": (0o700, "own"),
    "tmp": (0o700, "own"),
    "data": (0o700, "own"),
    "inbox": (0o2770, GROUP_RO),                        # входящие клиента: пишет пульт (группа), читает агент (ACL)
    "trash": (0o700, "own"),
    "usage": (0o2750, GROUP_RO),
}

_ready: dict[str, tuple[float, bool]] = {}


def root() -> Path:
    return Path(os.environ.get("GAS_PULT_TENANTS_ROOT") or ROOT)


def check_slug(slug) -> str:
    """Имя пространства: латиница в нижнем регистре, цифры, дефис; 2–24 знака, начинается с буквы."""
    slug = str(slug or "")
    if not SLUG.match(slug) or "--" in slug:
        raise ValueError("имя пространства — 2–24 знака: латиница a–z, цифры и дефис, начинается с буквы")
    return slug


def user_of(slug: str) -> str:
    """Пользователь Linux пространства; он же имя slice и службы (дефис в имени юнита systemd — уровень вложенности)."""
    return PREFIX + check_slug(slug).replace("-", "_")


def panel_user() -> str:
    """Пользователь Linux, от которого работает сам пульт: окна людей без пространства — окна его сервера tmux."""
    try:
        import pwd
        return pwd.getpwuid(os.geteuid()).pw_name
    except (ImportError, AttributeError, KeyError):              # Windows или uid без записи в /etc/passwd
        import getpass
        return getpass.getuser()


def linux_user(tenant: str | None, panel: str) -> dict:
    """От какого пользователя Ubuntu пульт запускает окна tmux человека (карточка в «Людях»). С пространством —
    пользователь пространства (``user_of``: окна — ``sudo -n -u <он> tmux``), без пространства — пользователь пульта
    ``panel``: человек работает в окнах владельца. ``via`` — откуда взялось: ``space`` или ``panel``."""
    if not tenant:
        return {"name": panel, "via": "panel"}
    try:
        return {"name": user_of(tenant), "via": "space", "space": tenant}
    except ValueError:                                           # имя пространства испорчено вручную
        return {"name": "", "via": "space", "space": tenant}


def paths(slug: str, base_root: Path | None = None) -> dict[str, Path]:
    base = (base_root or root()) / check_slug(slug)
    p = {k.replace("/", "_"): base / k for k in LAYOUT}
    return p | {"base": base, "claude": base / "config/claude", "socket": base / "run/tmux/default",
                "secrets": base / "secrets.json", "audit": base / "audit.jsonl", "budget": base / BUDGET,
                "meta": base / META}


# Кэш по подписи файлов (inode, mtime, размер): список пространств, отметка и описания читаются на каждый
# /api/sessions — при 100 клиентах это главная очередь к процессу панели (docs/STORAGE.md, замер 24.11). Файл
# изменился — подпись другая, читаем заново; вызывающий получает копию.
_cache: dict[tuple, tuple] = {}


def _sig(p: Path):
    try:
        st = p.stat()
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _cached(key: tuple, sig, make):
    hit = _cache.get(key)
    if hit and hit[0] == sig:
        return copy.deepcopy(hit[1])
    val = make()
    _cache[key] = (sig, val)
    return copy.deepcopy(val)


def marker(base_root: Path | None = None) -> dict | None:
    """Отметка настройки (``pult-tenant-setup install``): владелец, путь к tmux. Нет или не читается — None."""
    f = (base_root or root()) / MARKER

    def read():
        try:
            m = json.loads(f.read_text())
        except (OSError, ValueError):
            return None
        return m if isinstance(m, dict) else None
    return _cached(("marker", str(f)), _sig(f), read)


def enabled(base_root: Path | None = None) -> bool:
    """Включена ли функция: настройка сделана (отметка на месте). Без неё пульт работает как раньше."""
    return marker(base_root) is not None


def tmux_bin(base_root: Path | None = None) -> str:
    """Тот путь к tmux, что разрешён в правиле sudo (из отметки)."""
    return str((marker(base_root) or {}).get("tmux") or "/usr/bin/tmux")


def ready(slug: str, base_root: Path | None = None, runner=None, now=time.monotonic) -> bool:
    """Пускает ли sudo пульт в пространство без пароля: ``sudo -n -u <user> tmux -S <сокет> -V`` (ничего не меняет,
    только печатает версию). Ответ кэшируется на ``READY_TTL`` секунд. Нет отметки или sudo — ложно, без вызова."""
    if not enabled(base_root):
        return False
    key = f"{base_root or root()}/{slug}"
    if (c := _ready.get(key)) and now() - c[0] < (READY_OK_TTL if c[1] else READY_TTL):
        return c[1]
    cmd = ["sudo", "-n", "-u", user_of(slug), tmux_bin(base_root), "-S", str(paths(slug, base_root)["socket"]), "-V"]
    try:
        r = (runner or subprocess.run)(cmd, capture_output=True, text=True, timeout=SUDO_TIMEOUT,
                                       stdin=subprocess.DEVNULL)
        ok = r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    _ready[key] = (now(), ok)
    return ok


def load(slug: str, base_root: Path | None = None) -> dict | None:
    """Описание пространства (``tenant.json``, пишет ``pult-tenant``); бюджет — из ``budget.json``. Кэш — по подписи
    обоих файлов и дате (бюджет без start считается от даты файла)."""
    p = paths(slug, base_root)
    return _cached(("load", str(p["meta"])), (_sig(p["meta"]), _sig(p["budget"]), date.today()),
                   lambda: _load(slug, p))


def _load(slug: str, p: dict) -> dict | None:
    try:
        meta = json.loads(p["meta"].read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    try:
        raw = json.loads(p["budget"].read_text())
        made = date.fromtimestamp(p["budget"].stat().st_mtime)      # старый budget.json без start — от даты файла
    except (OSError, ValueError):
        raw, made = None, None
    cfg = space_budget.config(raw, made)
    return meta | {"slug": slug, "budget_usd": cfg["daily"] if cfg else None, "budget": cfg}


def slugs(base_root: Path | None = None) -> list[str]:
    d = Path(base_root or root())

    def read():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            return []
        return [n for n in names if SLUG.match(n) and "--" not in n]
    return _cached(("slugs", str(d)), _sig(d), read)          # папка изменилась (добавили, убрали) — новая подпись


def api_profiles(jurisdiction: str = "") -> list[str]:
    """Профили с ключом API, разрешённые в юрисдикции (``models.allowed``): RU — только российские (через шлюз).
    Без юрисдикции — все профили с ключом, кроме российских."""
    j = (jurisdiction or "").upper()
    ids = [p["id"] for p in models.PROFILES if p.get("key")]
    if j:
        return [i for i in ids if models.allowed(i, j)]
    return [i for i in ids if not models.BY_ID[i].get("gateway")]


def default_profile(jurisdiction: str = "") -> str:
    ok = api_profiles(jurisdiction)
    if not ok:
        raise ValueError(f"нет профилей с ключом API для юрисдикции {jurisdiction}")
    return ok[0]


# Часовой пояс по стране пространства (штаб 19.12): «Напомни …» ставится по поясу человека; новое пространство получает
# его сразу, без вопроса. Ключ ``--tz`` у ``pult-tenant create`` важнее таблицы.
TZ_BY_COUNTRY = {"RU": "Europe/Moscow", "AE": "Asia/Dubai", "NL": "Europe/Amsterdam", "DE": "Europe/Berlin",
                 "ES": "Europe/Madrid", "GB": "Europe/London", "US": "America/New_York", "CA": "America/Toronto"}


def check_tz(tz) -> str:
    """Часовой пояс IANA («Europe/Moscow») или пусто."""
    tz = str(tz or "").strip()
    if tz:
        import zoneinfo
        try:
            zoneinfo.ZoneInfo(tz)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError(f"нет такого часового пояса: {tz!r} (пример: Europe/Moscow)") from None
    return tz


def tz_of(meta: dict) -> str:
    """Пояс пространства: заданный явно (``tz`` в tenant.json), иначе по стране; неизвестная страна — пусто."""
    return meta.get("tz") or TZ_BY_COUNTRY.get(str(meta.get("jurisdiction") or "").upper(), "")


def check_jurisdiction(j) -> str:
    j = str(j or "").strip().upper()
    if j and not JURISDICTION.match(j):
        raise ValueError("юрисдикция — код страны из двух букв (RU, NL…) или пусто")
    return j


def check_profile(profile: str, jurisdiction: str = "", login: bool = False) -> str:
    """Профиль модели пространства. С ключом API — из ``api_profiles``; «claude» (подписка) — только после ручного
    входа владельца (``login``) и там, где Claude разрешён по стране."""
    j = check_jurisdiction(jurisdiction)
    if profile == "claude":
        if not login:
            raise ValueError("Claude в пространстве — только после ручного входа владельца (pult-tenant login). "
                             + LOGIN_WARNING)
        if j and not models.allowed("claude", j):
            raise ValueError(f"Claude недоступен для юрисдикции {j}")
        return profile
    if profile not in api_profiles(j):
        allowed = ", ".join(api_profiles(j)) or "—"
        raise ValueError(f"профиль {profile!r} не подходит для юрисдикции {j or '—'}; можно: {allowed}")
    return profile


def check_persona(persona: str) -> str:
    if persona not in personas.PERSONAS:
        raise ValueError(f"нет такой роли интерфейса: {persona}; есть: {', '.join(personas.PERSONAS)}")
    return persona


def public(t: dict, is_ready: bool | None = None) -> dict:
    """Пространство для панели: без путей к секретам. ``ready`` — пускает ли sudo (None — не проверяли)."""
    out = {"slug": t["slug"], "title": t.get("title") or t["slug"], "jurisdiction": t.get("jurisdiction", ""),
           "persona": t.get("persona") or DEFAULT_PERSONA, "profile": t.get("profile", ""),
           "budget_usd": t.get("budget_usd"), "user": user_of(t["slug"]), "claude_login": bool(t.get("claude_login"))}
    if out["claude_login"]:
        out["warning"] = LOGIN_WARNING
    if is_ready is not None:
        out["ready"] = is_ready
    return out


def status(base_root: Path | None = None, check: bool = False, runner=None) -> dict:
    """Для экрана пространств: ``enabled`` и список. Выключено — пустой список, ни одного вызова sudo.
    ``check`` — проверить sudo для каждого (поле ``ready``)."""
    if not enabled(base_root):
        return {"enabled": False, "tenants": []}
    out = []
    for s in slugs(base_root):
        if t := load(s, base_root):
            out.append(public(t, ready(s, base_root, runner) if check else None))
    return {"enabled": True, "tenants": out}


def tmux_of(slug: str, session: str = "main", base_root: Path | None = None) -> Tmux:
    """tmux пространства: все команды — ``sudo -n -u <user> <tmux> -S <сокет>``; сессия — в его домашней папке."""
    p = paths(slug, base_root)
    return Tmux(session, socket=str(p["socket"]), user=user_of(slug), home=str(p["home"]), tmux=tmux_bin(base_root))


def path_env(slug: str, base_root: Path | None = None) -> str:
    """PATH пространства: Claude Code ставится в его ``home/.local/bin``. Тот же PATH — у службы tmux пространства."""
    return f"{paths(slug, base_root)['home']}/.local/bin:/usr/local/bin:/usr/bin:/bin"


OAUTH_FILE = "oauth-token"   # долгий токен подписки в config/claude пространства (0600 его пользователя)


def claude_ready(t: dict, base_root: Path | None = None) -> bool:
    """Claude в пространстве доступен: вход владельца (``claude_login``) ИЛИ долгий токен подписки пространства
    (``oauth-token``, #756). Один признак для выбора модели, запуска окна и проверки платного доступа (0015):
    раньше выбор смотрел только на ``claude_login`` и у пространства с токеном Claude в листе не было."""
    if t.get("claude_login"):
        return True
    try:
        return (paths(t["slug"], base_root)["claude"] / OAUTH_FILE).exists()
    except (OSError, ValueError, KeyError):
        return False


def command(t: dict, base: str = "claude", base_root: Path | None = None, profile: str = "") -> str:
    """Команда запуска Claude Code в пространстве: своя папка Claude и файл настроек профиля с ключом (его пишет
    ``pult-tenant key`` в ``config/profiles/<id>.json``, 0600). «claude» — только после ручного входа владельца.
    ``profile`` — поставщик этого чата (амбассадор выбрал, ``space_models``); пусто — профиль пространства.

    Сначала — ``export PATH=<home>/.local/bin:…``: окно получает окружение клиента tmux, а это ``sudo`` с его
    ``secure_path`` без папки пространства — без этого «claude: command not found». ``export`` — чтобы тот же PATH
    был у программ, которые запускает Claude, и у оболочки, что остаётся в окне после его выхода."""
    p = paths(t["slug"], base_root)
    profile = check_profile(profile or t.get("profile") or default_profile(t.get("jurisdiction", "")),
                            t.get("jurisdiction", ""), claude_ready(t, base_root))
    if profile != "claude":
        base = f"{base} --settings {shlex.quote(str(p['config_profiles'] / f'{profile}.json'))}"
    elif (p["claude"] / OAUTH_FILE).exists():
        # Долгий вход подписки (``claude setup-token``, владелец 19.12, decisions/0014): файл 0600 пользователя
        # пространства, пульт его не читает — только проверяет, что он есть. Токен читает сама оболочка окна и отдаёт
        # Claude Code переменной: в командной строке процесса его нет, вход не истекает, как /login.
        base = f'CLAUDE_CODE_OAUTH_TOKEN="$(cat {shlex.quote(str(p["claude"] / OAUTH_FILE))})" {base}'
    return f"export PATH={shlex.quote(path_env(t['slug'], base_root))}; {models.with_home(base, p['claude'])}"


def with_mode(cmd: str, sid: str) -> str:
    """Режим чата (``chatmode``; память, инструкции, подключения) — в команду окна пространства: переменные — после
    ``export PATH=…;`` и перед ``claude``, пустой набор MCP и личные сведения владельца чата (``personal_memory``) — в
    конце. Один код с окнами владельца (0015). Без режима, сведений и ``sid`` команда как была."""
    mode = chatmode.of_data(sid)
    mem = personal_memory.flag_for_chat(sid)         # личные сведения владельца чата (PR2b); режимы выше — пусто
    if mode == chatmode.NORMAL and not mem:
        return cmd
    head, sep, rest = cmd.partition("; ") if cmd.startswith("export PATH=") else ("", "", cmd)
    return f"{head}{sep}{chatmode.env(mode)}{rest}{chatmode.space_flags(mode)}{mem}"


def usable_profile(t: dict, wanted: str, have: set[str]) -> tuple[str, str]:
    """Профиль, с которым окно пространства реально запустится: ``wanted`` (профиль окна; пусто — профиль
    пространства), если его файл настроек есть (``have`` — профили с файлом, ``space_models.keys``); иначе запасной —
    профиль пространства, затем другие с файлом, затем «claude» (только если владелец вошёл). Возвращает профиль и
    пояснение человеку («» — всё в порядке). Ничего подходящего нет — ``RuntimeError`` с понятным текстом: окно с
    ``--settings`` на несуществующий файл Claude Code закрывает сразу, остаётся пустая оболочка (18.12, alexey-354)."""
    j = t.get("jurisdiction", "")
    want = wanted or t.get("profile") or default_profile(j)
    if want == "claude" or want in have:
        return want, ""
    order = [t.get("profile") or "", *api_profiles(j)]
    for p in order:
        if p and p != want and p in have:
            return p, (f"Профиль {want} в этом пространстве не настроен (нет файла настроек) — чат запущен на "
                       f"профиле {p}. Чтобы вернуть {want}, попросите владельца добавить ключ.")
    if claude_ready(t) and (not j or models.allowed("claude", j)):
        return "claude", (f"Профиль {want} в этом пространстве не настроен (нет файла настроек) — чат запущен на "
                          "Claude.")
    raise RuntimeError(f"Профиль {want} в этом пространстве не настроен: нет файла настроек, и запасного профиля нет. "
                       f"Владельцу: sudo bin/pult-tenant key {t.get('slug', '<имя>')} {want} (ключ — со стандартного "
                       "ввода).")


def with_notice(cmd: str, notice: str) -> str:
    """Пояснение человеку — строкой в самом окне перед запуском (``cmd`` начинается с ``export PATH=…; ``)."""
    return f"echo {shlex.quote(notice)}; {cmd}" if notice else cmd


def have_profiles(slug: str) -> set[str] | None:
    """Профили пространства с файлом настроек; ``None`` — проверить не вышло (тогда запуск как раньше)."""
    from gas_pult import space_models
    try:
        return space_models.keys(slug)
    except (RuntimeError, OSError):
        return None


def new_window(slug: str, name: str, path: str = "", session: str = "main", base_root: Path | None = None,
               args: str = "", profile: str = "", sid: str = "") -> str:
    """Открыть окно с Claude Code в пространстве. Выключено или sudo не пускает — ошибка, окно не открывается.
    ``args`` — к команде claude (``--continue`` — продолжить разговор папки). ``profile`` — поставщик этого окна
    (пусто — профиль пространства), ``sid`` — метка разговора окна (``--resume``)."""
    if not enabled(base_root):
        raise RuntimeError("пространства выключены: не сделана настройка (bin/pult-tenant-setup)")
    t = load(slug, base_root)
    if not t:
        raise RuntimeError(f"нет пространства {slug}")
    if not ready(slug, base_root):
        raise RuntimeError(f"sudo не пускает пульт в пространство {slug} — см. docs/TENANTS.md, «Проверка»")
    tm = tmux_of(slug, session, base_root)
    have, notice = have_profiles(slug), ""
    if have is not None:                                # файла профиля нет — запасной профиль или понятная ошибка
        profile, notice = usable_profile(t, profile, have)
    cmd = with_mode(with_notice(command(t, base_root=base_root, **({"profile": profile} if profile else {})), notice),
                    sid)
    cmd += f" {args}" if args else ""
    from gas_pult import claude_trust  # «доверять папке?» не должен появляться (как у владельца, 25.11)
    claude_trust.ensure_space(slug, path or str(paths(slug, base_root)["home"]), base_root=base_root)
    return tm.new_window(name, path or str(paths(slug, base_root)["home"]), cmd,
                         mark=profile or t.get("profile") or "claude", **({"sid": sid} if sid else {}))
