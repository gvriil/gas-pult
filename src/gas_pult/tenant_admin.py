"""Скрипт владельца ``bin/pult-tenant``: создать, показать, сохранить и убрать демо-пространство (задача 25).

Запускает **владелец** через sudo — пульт этого не делает и не может (``docs/TENANTS.md``). Всё системное — через
``Sys``: команды и записи файлов печатаются, а с ``--dry-run`` только печатаются (так работают и тесты). Каждый шаг
идемпотентен: сначала проверка «уже сделано?», затем действие; повторный запуск чинит то, что сбилось.

Что делает ``create``: пользователь без входа в систему (nologin, без пароля), образ ext4 на пространство (лимит
диска), строка в /etc/fstab (с бэкапом) и монтирование, папки с правами (``tenants.LAYOUT``), slice systemd с
``MemoryMax``, ``CPUQuota``, ``TasksMax`` и служба с сервером tmux пространства в этом slice (песочница:
``ProtectHome``, ``ProtectProc=invisible``, ``ProtectSystem=strict``). Подписку владельца и его ``~/.claude`` не
трогает и не копирует. ``destroy`` — сначала бэкап, затем всё — в корзину; удалить совсем — отдельной командой
``purge`` со вторым подтверждением.
"""

from __future__ import annotations

import argparse
import fnmatch
import getpass
import grp
import json
import os
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from gas_pult import claude_trust, models, reviewers, secrets_guard, space_claudemd, tenants
from gas_pult.tenants import GROUP_RO, GROUP_TENANTS, LAYOUT, LOGIN_WARNING

SIZE = re.compile(r"^(\d{1,4})([MG])$")
DEFAULT_SIZE = "2G"
LIMITS = {"MemoryMax": "1G", "CPUQuota": "80%", "TasksMax": "128"}
NOLOGIN = "/usr/sbin/nologin"
GUARD_PYTHON = "/usr/bin/python3"                   # хук пространства: системный Python (venv владельца не виден)
GITHUB = "github"                                       # pult-tenant key <имя> github — токен для repos.py


class Layout:
    """Где что лежит на сервере. Тесты подставляют временные папки."""

    def __init__(self, srv: Path = Path("/srv/pult"), etc: Path = Path("/etc")):
        self.srv, self.etc = Path(srv), Path(etc)
        self.tenants = self.srv / "tenants"
        self.images = self.srv / "images"
        self.backups = self.srv / "backups"
        self.trash = self.srv / "trash"
        self.etc_backup = self.srv / "etc-backup"
        self.systemd = self.etc / "systemd/system"
        self.fstab = self.etc / "fstab"

    def image(self, slug: str) -> Path:
        return self.images / f"{slug}.img"

    def units(self, slug: str) -> dict[str, Path]:
        """Юниты пространства: slice с лимитами, служба tmux, служба и таймер «журналы — группе пульта»."""
        u = tenants.user_of(slug)
        d = self.systemd
        return {"slice": d / f"{u}.slice", "service": d / f"{u}.service",
                "share": d / f"pult-share-{slug}.service", "timer": d / f"pult-share-{slug}.timer"}


class Sys:
    """Всё, что меняет систему. ``dry`` — только печать «что было бы»."""

    def __init__(self, dry: bool = False, out=print, runner=subprocess.run):
        self.dry, self.out, self.runner = dry, out, runner

    def run(self, *argv, check: bool = True, quiet: bool = False):
        argv = [str(a) for a in argv]
        if not quiet:
            self.out("$ " + shlex.join(argv))
        if self.dry:
            return None
        return self.runner(argv, check=check, capture_output=quiet, text=True)

    def read(self, *argv) -> str:
        """Команда только для чтения (systemctl is-active, df): выполняется и в сухом прогоне."""
        try:
            return self.runner([str(a) for a in argv], capture_output=True, text=True).stdout.strip()
        except OSError:
            return ""

    def write(self, path: Path, text: str, mode: int, user: str = "root", group: str = "root"):
        """Файл целиком (временный рядом и замена), сразу с нужными правами и владельцем."""
        if path.exists() and path.read_text(errors="replace") == text:
            self.fix(path, mode, user, group)
            return
        self.out(f"запись {path} ({mode:o} {user}:{group})")
        if self.dry:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        shutil.chown(tmp, user, group)
        os.chmod(tmp, mode)
        os.replace(tmp, path)

    def append(self, path: Path, line: str):
        self.out(f"дописать в {path}: {line.strip()}")
        if not self.dry:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)

    def mkdir(self, path: Path, mode: int, user: str = "root", group: str = "root"):
        if not path.is_dir():
            self.out(f"папка {path} ({mode:o} {user}:{group})")
            if self.dry:
                return
            path.mkdir(parents=True, exist_ok=True)
        self.fix(path, mode, user, group)

    def fix(self, path: Path, mode: int, user: str, group: str):
        if self.dry and not path.exists():
            return
        st = path.stat()
        want_u, want_g = _uid(user), _gid(group)
        if (st.st_mode & 0o7777) == mode and (want_u is None or st.st_uid == want_u) and \
                (want_g is None or st.st_gid == want_g):
            return
        self.out(f"права {path}: {mode:o} {user}:{group}")
        if not self.dry:
            shutil.chown(path, user, group)
            os.chmod(path, mode)

    def move(self, src: Path, dst: Path):
        self.out(f"перенести {src} → {dst}")
        if not self.dry:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))


def _uid(user: str) -> int | None:
    try:
        return pwd.getpwnam(user).pw_uid
    except KeyError:
        return None


def _gid(group: str) -> int | None:
    try:
        return grp.getgrnam(group).gr_gid
    except KeyError:
        return None


def user_exists(user: str) -> bool:
    return _uid(user) is not None


def mounted(path: Path, mountinfo: Path = Path("/proc/self/mountinfo")) -> bool:
    try:
        lines = mountinfo.read_text().splitlines()
    except OSError:
        return False
    p = str(path).rstrip("/")
    return any(len(f := line.split()) > 4 and f[4].replace("\\040", " ") == p for line in lines)


def check_size(size: str) -> str:
    m = SIZE.match(str(size or "").upper())
    if not m or int(m.group(1)) == 0 or (m.group(2) == "G" and int(m.group(1)) > 512):
        raise ValueError("размер диска — например 2G или 500M (до 512G)")
    return m.group(0)


def fstab_line(lay: Layout, slug: str) -> str:
    # nofail: битый образ не остановит загрузку сервера; nodev, nosuid — в пространстве нет устройств и suid
    return f"{lay.image(slug)} {lay.tenants / slug} ext4 loop,nodev,nosuid,nofail 0 2\n"


def slice_unit(slug: str, limits: dict | None = None) -> str:
    lim = {**LIMITS, **(limits or {})}
    return (f"# gas-pult: лимиты пространства {slug}. Создано pult-tenant; откат — pult-tenant destroy {slug}\n"
            f"[Unit]\nDescription=gas-pult: пространство {slug}\n\n[Slice]\n"
            + "".join(f"{k}={v}\n" for k, v in lim.items()))


def service_unit(lay: Layout, slug: str, tmux: str) -> str:
    """Сервер tmux пространства (``tmux -D``: не уходит в фон и не выходит без сессий). Окна, которые пульт открывает
    через сокет, — его дети: они в slice пространства и в его песочнице.

    ``RestrictSUIDSGID`` здесь нет: его фильтр seccomp запрещает ``openat2`` целиком (ENOSYS), а GNU tar 1.35 открывает
    им файлы во вложенных папках архива — «Cannot open: Function not implemented», агент не распаковывает архивы.
    suid/sgid и так не дают прав: образ смонтирован ``nosuid``, у службы ``NoNewPrivileges=yes``."""
    p = tenants.paths(slug, lay.tenants)
    u = tenants.user_of(slug)
    env = {"HOME": p["home"], "TMPDIR": p["tmp"], "CLAUDE_CONFIG_DIR": p["claude"], "SHELL": "/bin/bash",
           "PATH": tenants.path_env(slug, lay.tenants), "LANG": "C.UTF-8"}
    return (f"# gas-pult: tmux пространства {slug}. Создано pult-tenant; откат — pult-tenant destroy {slug}\n"
            f"[Unit]\nDescription=gas-pult: tmux пространства {slug}\nRequiresMountsFor={p['base']}\n\n"
            f"[Service]\nType=simple\nUser={u}\nGroup={u}\nSlice={u}.slice\nUMask=0027\n"
            f"WorkingDirectory={p['home']}\n"
            + "".join(f"Environment={shlex.quote(f'{k}={v}')}\n" for k, v in env.items())
            + f"ExecStart={tmux} -D -f /dev/null -S {p['socket']}\n"
            "Restart=always\nRestartSec=3\n"
            "NoNewPrivileges=yes\nPrivateTmp=yes\nProtectHome=yes\nProtectProc=invisible\nProtectSystem=strict\n"
            f"ReadWritePaths={p['base']}\nProtectKernelTunables=yes\nProtectKernelModules=yes\n"
            "ProtectControlGroups=yes\nLockPersonality=yes\n\n"
            "[Install]\nWantedBy=multi-user.target\n")


# файлы входа (Antigravity, другие агенты) — только у пространства: служба их не открывает группе пульта
SECRET_NAMES = ("*token*", "*credential*", "*oauth*", "auth.json*")   # auth.json — вход Codex (CODEX_HOME пространства)


def share_units(lay: Layout, slug: str) -> tuple[str, str]:
    """Журналы Claude Code (``config/claude/projects``) и история Antigravity (``config/agy``) — на чтение пульту.
    Claude Code пишет журналы 0600, новые папки — 0700. Раз в 30 секунд служба от имени пользователя пространства
    возвращает файлам и папкам группу ``pult-ro``, папкам — флаг setgid, и открывает группе чтение. Служба — в группе
    ``pult-ro`` (``SupplementaryGroups``): без этого ``chmod`` от пользователя пространства молча снимал с папки setgid
    (chmod(2): «the S_ISGID bit will be turned off»), и следующий журнал этой папки получал группу пространства — пульт
    его не читал (18.12). Файлы входа (``SECRET_NAMES``) служба не трогает — они остаются только у пространства."""
    p = tenants.paths(slug, lay.tenants)
    u, dirs = tenants.user_of(slug), f"{p['config_claude_projects']} {p['config_agy']} {p['config_codex']}"
    keep = "( " + " -o ".join(f"-name {n}" for n in SECRET_NAMES) + " ) -prune -o"
    service = (f"# gas-pult: журналы пространства {slug} — на чтение пульту. Создано pult-tenant\n"
               f"[Unit]\nDescription=gas-pult: журналы {slug} — группе {GROUP_RO}\nRequiresMountsFor={p['base']}\n\n"
               f"[Service]\nType=oneshot\nUser={u}\nGroup={u}\nSupplementaryGroups={GROUP_RO}\nSlice={u}.slice\n"
               "NoNewPrivileges=yes\n"
               f"ExecStart=-/usr/bin/find {dirs} {keep} ! -group {GROUP_RO} -exec chgrp -h {GROUP_RO} {{}} +\n"
               f"ExecStart=-/usr/bin/find {dirs} -type d ! -perm -2050 -exec chmod g+rxs {{}} +\n"
               f"ExecStart=-/usr/bin/find {dirs} {keep} -type f ! -perm -g=r -exec chmod g+r {{}} +\n")
    timer = (f"# gas-pult: см. pult-share-{slug}.service\n[Unit]\nDescription=gas-pult: журналы {slug} — пульту\n\n"
             "[Timer]\nOnBootSec=1min\nOnUnitActiveSec=30s\nAccuracySec=5s\n\n[Install]\nWantedBy=timers.target\n")
    return service, timer


def _journal_secret(name: str) -> bool:
    return any(fnmatch.fnmatch(name, n) for n in SECRET_NAMES)


def journal_fixes(lay: Layout, slug: str, gid: int) -> tuple[list[tuple[Path, str]], str]:
    """Что не так с журналами пространства: [(путь, что исправить)] и пометка («» или причина, почему не смотрели).
    То же правило, что у службы ``pult-share-<slug>`` (``share_units``): группа ``pult-ro`` у всех, папкам — g+rx и
    setgid, файлам — g+r; файлы входа (``SECRET_NAMES``) и ссылки не трогаем. Только чтение."""
    p, out = tenants.paths(slug, lay.tenants), []
    for top in (p["config_claude_projects"], p["config_agy"], p["config_codex"]):
        try:
            if not top.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(top):
                dirnames[:] = [d for d in dirnames if not _journal_secret(d)]
                items = [(Path(dirpath), True), *((Path(dirpath, n), False) for n in filenames
                                                   if not _journal_secret(n))]
                for q, is_dir in items:
                    st = q.lstat()
                    if stat.S_ISLNK(st.st_mode):
                        continue
                    why = []
                    if st.st_gid != gid:
                        why.append("группа")
                    if is_dir and st.st_mode & 0o2050 != 0o2050:
                        why.append("g+rx и setgid")
                    if not is_dir and not st.st_mode & 0o040:
                        why.append("g+r")
                    if why:
                        out.append((q, ", ".join(why)))
        except PermissionError:
            return out, "нет доступа к папке — запустите через sudo"
    return out, ""


def repair_journals(lay: Layout, s: Sys, slugs: list[str] | None = None) -> int:
    """Разовая починка прав журналов существующих пространств (18.12, alexey-354: журнал ``…projects/<папка>`` без
    setgid и в группе пространства — пульт его не читал, Errno 13). Для каждого пространства: группа ``pult-ro``,
    папкам g+rx и setgid, файлам g+r. Идемпотентно: что в порядке — не трогает. ``--dry-run`` — только список.
    Возвращает число исправленных (или найденных, если сухой прогон) путей."""
    gid = _gid(GROUP_RO)
    if gid is None:
        raise ValueError(f"нет группы {GROUP_RO}: сначала sudo bin/pult-tenant-setup install")
    names = slugs or tenants.slugs(lay.tenants)
    total = 0
    for slug in names:
        tenants.check_slug(slug)
        if not tenants.load(slug, lay.tenants):
            s.out(f"{slug}: нет такого пространства — пропуск")
            continue
        fixes, note = journal_fixes(lay, slug, gid)
        if note:
            s.out(f"{slug}: {note}")
            continue
        s.out(f"{slug}: {'исправить' if s.dry else 'исправлено'} путей: {len(fixes)}")
        for q, why in fixes[:20 if s.dry else 0]:
            s.out(f"  {q}  [{why}]")
        if s.dry and len(fixes) > 20:
            s.out(f"  … и ещё {len(fixes) - 20}")
        for q, _ in fixes:
            if s.dry:
                break
            st = q.lstat()
            os.lchown(q, -1, gid)                                   # chown сбрасывает setgid — режим ставим после
            os.chmod(q, st.st_mode & 0o7777 | (0o2050 if q.is_dir() else 0o040))
        total += len(fixes)
    s.out(f"Итого {'нужно исправить' if s.dry else 'исправлено'}: {total}. Откат не нужен: права только расширены "
          "для группы pult-ro; снять — chmod g-rwx и chgrp <группа пространства> вручную.")
    return total


def meta_of(old: dict | None, slug: str, title=None, jurisdiction=None, persona=None, profile=None,
            assistant=None, tz=None) -> dict:
    """Описание пространства: старое + то, что передали явно; всё проверено. Профиль по умолчанию — с ключом API."""
    m = dict(old or {})
    if title is not None:
        m["title"] = " ".join(str(title).split())[:60]
    m.setdefault("title", slug)
    if jurisdiction is not None:
        m["jurisdiction"] = tenants.check_jurisdiction(jurisdiction)
    m.setdefault("jurisdiction", "")
    m["persona"] = tenants.check_persona(persona or m.get("persona") or tenants.DEFAULT_PERSONA)
    prof = profile or m.get("profile")
    if prof and prof != "claude" and prof not in tenants.api_profiles(m["jurisdiction"]):
        if profile:                              # явно попросили неподходящий — ошибка
            tenants.check_profile(prof, m["jurisdiction"])
        prof = None                              # сменилась юрисдикция — профиль по умолчанию для новой
    if prof == "claude" and not tenants.claude_ready({**m, "slug": slug}):
        tenants.check_profile(prof, m["jurisdiction"])
    m["profile"] = prof or tenants.default_profile(m["jurisdiction"])
    if assistant is not None:
        m["assistant"] = space_claudemd.check_name(assistant)
    if tz is not None:
        m["tz"] = tenants.check_tz(tz)
    m.setdefault("created", time.strftime("%Y-%m-%dT%H:%M:%S"))
    return m


def audit(s: Sys, p: dict, event: str, **extra):
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, "by": os.environ.get("SUDO_USER", ""), **extra}
    if p["audit"].parent.is_dir():
        s.append(p["audit"], json.dumps(rec, ensure_ascii=False) + "\n")


def backup_file(s: Sys, lay: Layout, f: Path) -> Path:
    s.mkdir(lay.etc_backup, 0o700)
    dst = lay.etc_backup / f"{f.name}.{time.strftime('%Y%m%d-%H%M%S')}"
    s.out(f"бэкап {f} → {dst}")
    if not s.dry:
        shutil.copy2(f, dst)
    return dst


def guard(s: Sys, claude: Path, u: str, lay: Layout | None = None, python: str = GUARD_PYTHON):
    """Скрытие секретов в папке Claude пространства: ``hooks/gas-pult-secrets.py`` и хуки в ``settings.json`` —
    чужие хуки и настройки остаются; settings.json перед правкой — в бэкап (``etc-backup``). Идемпотентно."""
    script = claude / "hooks" / secrets_guard.SCRIPT
    s.mkdir(claude / "hooks", 0o755)                  # root: агент пространства скрипт хука не перепишет
    s.write(script, Path(secrets_guard.__file__).read_text(encoding="utf-8"), 0o644)
    sfile = claude / "settings.json"
    try:
        old = json.loads(sfile.read_text(encoding="utf-8") or "{}") if sfile.exists() else {}
    except ValueError:
        s.out(f"! {sfile}: не JSON — хуки скрытия секретов не поставлены, поправьте файл и повторите create")
        return
    if not isinstance(old, dict):
        s.out(f"! {sfile}: не объект JSON — хуки скрытия секретов не поставлены")
        return
    new = secrets_guard.merge(old, secrets_guard.wanted_hooks(script, python))
    if new == old and sfile.exists():
        s.fix(sfile, 0o600, u, u)
        return
    if sfile.exists() and lay is not None:
        backup_file(s, lay, sfile)
    s.write(sfile, json.dumps(new, ensure_ascii=False, indent=2) + "\n", 0o600, u, u)


def need_setup(lay: Layout, s: Sys):
    if not tenants.marker(lay.tenants):
        msg = "не сделана настройка: сначала sudo bin/pult-tenant-setup install (docs/TENANTS.md, шаг 1)"
        if not s.dry:
            raise SystemExit(msg)
        s.out("(сухой прогон) " + msg)


def create(lay: Layout, s: Sys, slug: str, title=None, jurisdiction=None, persona=None, profile=None,
           budget: float | None = None, size: str = DEFAULT_SIZE, period: int | None = None,
           day_cap: float | None = None, start: str | None = None, assistant: str | None = None,
           tz: str | None = None) -> dict:
    slug, size = tenants.check_slug(slug), check_size(size)
    need_setup(lay, s)
    p = tenants.paths(slug, lay.tenants)
    u = tenants.user_of(slug)
    old = tenants.load(slug, lay.tenants)
    meta = meta_of(old, slug, title, jurisdiction, persona, profile, assistant, tz)
    if budget is not None and not 0 <= float(budget) <= 1000:
        raise ValueError("бюджет — от 0 до 1000 USD в день")
    if period is not None and not 1 <= int(period) <= 366:
        raise ValueError("период бюджета — от 1 до 366 дней")
    if day_cap is not None and not (float(day_cap) == 0 or 1 <= float(day_cap) <= 30):
        raise ValueError("потолок дня — от 1 до 30 норм (0 — выключить)")
    if start is not None:
        date.fromisoformat(start)                       # ГГГГ-ММ-ДД, иначе ValueError
    tmux = tenants.tmux_bin(lay.tenants)
    s.out(f"== пространство {slug}: пользователь {u}, диск {size}, профиль {meta['profile']}")

    # 1. пользователь без входа в систему: nologin, без пароля, без своей группы входа у других
    if user_exists(u):
        s.out(f"✓ пользователь {u} уже есть")
    else:
        s.run("useradd", "--system", "--user-group", "--groups", GROUP_TENANTS, "--home-dir", p["home"],
              "--no-create-home", "--shell", NOLOGIN, "--comment", f"gas-pult tenant {slug}", u)
    # 2. образ ext4 — дисковый лимит
    img = lay.image(slug)
    s.mkdir(lay.images, 0o700)
    if img.exists():
        s.out(f"✓ образ {img} уже есть")
    else:
        s.run("fallocate", "-l", size, img)
        s.run("chmod", "600", img)
        s.run("mkfs.ext4", "-q", "-F", "-m", "0", img)
    # 3. точка монтирования, строка в fstab (с бэкапом), монтирование
    s.mkdir(lay.tenants, 0o751, "root", GROUP_RO)
    if not mounted(p["base"]):
        s.mkdir(p["base"], 0o700)
    line = fstab_line(lay, slug)
    fstab = lay.fstab.read_text() if lay.fstab.exists() else ""
    if any(ln.split()[:1] == [str(img)] for ln in fstab.splitlines()):
        s.out(f"✓ {img} уже в {lay.fstab}")
    else:
        if lay.fstab.exists():
            backup_file(s, lay, lay.fstab)
        s.append(lay.fstab, line)
        s.run("systemctl", "daemon-reload")
    if mounted(p["base"]):
        s.out(f"✓ {p['base']} смонтирован")
    else:
        s.run("mount", p["base"])
    # 4. папки и файлы с правами
    if p["base"].exists():
        s.fix(p["base"], 0o710, u, GROUP_RO)
    for rel, (mode, group) in LAYOUT.items():
        s.mkdir(p["base"] / rel, mode, u, u if group == "own" else group)
    # входящие клиента (T072 п.7): пульт пишет (группа pult-ro), агент читает — ACL на папке и по умолчанию на новое
    if p["base"].exists() or s.dry:
        s.run("setfacl", "-m", f"u:{u}:rwx", p["inbox"])
        s.run("setfacl", "-d", "-m", f"u:{u}:rwx", p["inbox"])
    if not p["secrets"].exists():
        s.write(p["secrets"], "{}\n", 0o600, u, u)
    else:
        s.fix(p["secrets"], 0o600, u, u)
    if not p["audit"].exists():
        s.write(p["audit"], "", 0o640, "root", GROUP_RO)
    install_agents(lay, s, slug, meta)
    # бюджет — запас на период (space_budget.py): норма в день × дни; прежние значения — если не заданы заново
    bo = (old or {}).get("budget") or {}
    daily = float(budget) if budget is not None else bo.get("daily", tenants.DEFAULT_BUDGET)
    cap = float(day_cap) if day_cap is not None else bo.get("day_cap_x")
    s.write(p["budget"], json.dumps({
        "daily_usd": daily, "period_days": int(period) if period is not None else bo.get("period_days", 30),
        "start": start or (bo["start"].isoformat() if bo.get("start") else date.today().isoformat()),
        "day_cap_x": cap or None}) + "\n", 0o640, "root", GROUP_RO)
    s.write(p["meta"], json.dumps({k: v for k, v in meta.items() if k not in ("slug", "budget_usd", "budget")},
                                  ensure_ascii=False, indent=1) + "\n", 0o644)
    # 4б. скрытие секретов (secrets_guard): хуки в settings.json папки Claude, скрипт — копией в неё же
    #     (домашнюю папку владельца пространство не видит — ProtectHome)
    guard(s, p["claude"], u, lay)
    # 5. slice с лимитами, служба tmux пространства, таймер «журналы — группе пульта»
    un = lay.units(slug)
    s.write(un["slice"], slice_unit(slug), 0o644)
    unit = service_unit(lay, slug, tmux)
    changed = un["service"].exists() and un["service"].read_text(errors="replace") != unit
    s.write(un["service"], unit, 0o644)
    share, timer = share_units(lay, slug)
    s.write(un["share"], share, 0o644)
    s.write(un["timer"], timer, 0o644)
    s.run("systemctl", "daemon-reload")
    s.run("systemctl", "enable", "--now", un["service"].name, un["timer"].name)
    if changed:                                         # работающая служба живёт по старому юниту до перезапуска
        s.out(f"! Служба пространства изменилась. Перезапустите её, когда в окнах никто не работает: sudo systemctl "
              f"restart {un['service'].name}. Окна закроются; история разговоров и файлы остаются — сессии "
              "продолжаются кнопкой «Продолжить».")
    audit(s, p, "update" if old else "create", profile=meta["profile"], size=size)
    s.out(f"Готово: {slug}. Ключ модели — sudo bin/pult-tenant key {slug} {meta['profile']} (ключ — со стандартного "
          f"ввода). Проверка изоляции — sudo bin/pult-tenant check {slug} <другое>.")
    return meta


def install_tz(lay: Layout, s: Sys, slug: str, meta: dict | None = None):
    """Часовой пояс для «Напомни …» (``napomni``: ``~/.lagoda/settings.json`` пользователя пространства): из ``tz``
    пространства или по стране (``tenants.tz_of``). Уже выбранный человеком пояс не трогаем — только пустое место."""
    t = meta or tenants.load(slug, lay.tenants) or {}
    tz = tenants.tz_of(t)
    if not tz:
        return
    p, u = tenants.paths(slug, lay.tenants), tenants.user_of(slug)
    d = p["home"] / ".lagoda"
    f = d / "settings.json"
    try:
        cur = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    if not isinstance(cur, dict) or cur.get("tz"):
        return
    s.mkdir(d, 0o700, u, u)
    s.write(f, json.dumps({**cur, "tz": tz}, ensure_ascii=False) + "\n", 0o600, u, u)


def install_trust(lay: Layout, s: Sys, slug: str):
    """Корень ``home/projects`` пространства — доверенная папка Claude Code с самого начала (ночная проверка e2e-smoke
    19.12: у нового пространства нет ``.claude.json``, первое сообщение нажимало «No, exit»). Файл — собственный конфиг
    пространства (0600, его пользователь): нет — создаётся минимальным, есть — дописывается только флаг доверия.
    Повторный запуск ничего не меняет."""
    p, u = tenants.paths(slug, lay.tenants), tenants.user_of(slug)
    f = p["claude"] / ".claude.json"
    try:
        cur = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    d, changed = claude_trust.merge(cur, [str(p["home"] / "projects")])
    if changed or not f.exists():
        s.write(f, json.dumps(d, ensure_ascii=False, indent=2) + "\n", 0o600, u, u)


def install_persona(lay: Layout, s: Sys, slug: str, meta: dict | None = None):
    """Памятка агенту в ``CLAUDE.md`` папки Claude пространства (``space_claudemd``) — для персоны «владелец бизнеса».
    Существующий текст (блок ``napomni``, свои правки) не перезаписывается: блок между метками обновляется, нет —
    дописывается в конец. Файл остаётся у пользователя пространства, 0600, как его пишет ``napomni``."""
    t = meta or tenants.load(slug, lay.tenants) or {}
    if not space_claudemd.applies(t):
        return
    p, u = tenants.paths(slug, lay.tenants), tenants.user_of(slug)
    md = p["claude"] / "CLAUDE.md"
    try:
        old = md.read_text(encoding="utf-8")
    except OSError:
        old = ""
    s.write(md, space_claudemd.merge(old, space_claudemd.block(t)), 0o600, u, u)


def install_agents(lay: Layout, s: Sys, slug: str, meta: dict | None = None):
    """Слепые проверяющие (``reviewers.py``) — в папку Claude Code пространства: ``agents/`` (папка — пользователя
    пространства: свои агенты он может добавить) и сторож в ``hooks/`` (папка и файл — root: агент в пространстве
    сторожа не перепишет). Повторный запуск ничего не меняет; обновлённые в пакете файлы — переписывает."""
    p, u = tenants.paths(slug, lay.tenants), tenants.user_of(slug)
    s.mkdir(p["claude"] / "agents", 0o700, u, u)
    s.mkdir(p["claude"] / "hooks", 0o755)
    for rel, text in reviewers.files().items():
        if rel.startswith("hooks/"):
            s.write(p["claude"] / rel, text, 0o755)
        else:
            s.write(p["claude"] / rel, text, 0o644, "root", u)
    install_persona(lay, s, slug, meta)
    install_tz(lay, s, slug, meta)
    install_trust(lay, s, slug)


def agents(lay: Layout, s: Sys, slugs: list[str]):
    """``pult-tenant agents [slug…]`` — разложить слепых проверяющих в пространства (без имён — во все)."""
    need_setup(lay, s)
    for slug in slugs or tenants.slugs(lay.tenants):
        slug = tenants.check_slug(slug)
        if not tenants.load(slug, lay.tenants):
            raise ValueError(f"нет пространства {slug}")
        install_agents(lay, s, slug)
        s.out(f"✓ {slug}: слепые проверяющие на месте ({', '.join(reviewers.AGENTS)})")


def backup(lay: Layout, s: Sys, slug: str) -> Path:
    """Архив папки пространства (без tmp и run) в ``/srv/pult/backups``, 0600, с числовыми владельцами и ACL."""
    slug = tenants.check_slug(slug)
    p = tenants.paths(slug, lay.tenants)
    if not p["base"].is_dir():
        raise SystemExit(f"нет папки пространства {p['base']}")
    s.mkdir(lay.backups, 0o700)
    dst = lay.backups / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}.tar.gz"
    s.run("tar", "--numeric-owner", "--acls", "-czf", dst, "-C", p["base"], "--exclude=./tmp", "--exclude=./run",
          "--exclude=./lost+found", ".")
    s.run("chmod", "600", dst)
    audit(s, p, "backup", file=str(dst))
    s.out(f"Бэкап: {dst}")
    return dst


def confirm(given: str | None, want: str, prompt: str) -> bool:
    if given is not None:
        return given == want
    if not sys.stdin.isatty():
        return False
    return input(prompt).strip() == want


def destroy(lay: Layout, s: Sys, slug: str, yes: str | None = None) -> Path | None:
    """Убрать пространство: бэкап → служба стоп → размонтировать → fstab (с бэкапом) → образ и юниты в корзину →
    пользователь заблокирован. Ничего не удаляется: вернуть — docs/TENANTS.md, удалить совсем — ``purge``."""
    slug = tenants.check_slug(slug)
    if not confirm(yes, slug, f"Убрать пространство {slug} в корзину? Введите его имя: "):
        raise SystemExit("Не подтверждено — ничего не сделано (нужно --yes <имя пространства>).")
    p = tenants.paths(slug, lay.tenants)
    u = tenants.user_of(slug)
    arch = backup(lay, s, slug) if p["base"].is_dir() and (mounted(p["base"]) or s.dry) else None
    if arch is None:
        s.out("! папка пространства не смонтирована — бэкапа нет; образ уйдёт в корзину целиком")
    audit(s, p, "destroy", backup=str(arch or ""))
    entry = lay.trash / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}"
    s.mkdir(lay.trash, 0o700)
    s.mkdir(entry, 0o700)
    un = lay.units(slug)
    s.run("systemctl", "disable", "--now", un["service"].name, un["timer"].name, check=False)
    if mounted(p["base"]):
        s.run("umount", p["base"])
    img = lay.image(slug)
    if lay.fstab.exists() and any(ln.split()[:1] == [str(img)] for ln in lay.fstab.read_text().splitlines()):
        backup_file(s, lay, lay.fstab)
        keep = "".join(ln for ln in lay.fstab.read_text().splitlines(keepends=True) if ln.split()[:1] != [str(img)])
        s.write(lay.fstab, keep, 0o644)
    for f in (img, *un.values()):
        if f.exists():
            s.move(f, entry / f.name)
    s.run("systemctl", "daemon-reload")
    if p["base"].is_dir() and not mounted(p["base"]):
        s.run("rmdir", p["base"], check=False)
    if user_exists(u):
        s.run("usermod", "--lock", "--expiredate", "1", u)
    s.write(entry / "info.json", json.dumps({"slug": slug, "user": u, "backup": str(arch or ""),
                                             "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n",
            0o600)
    s.out(f"Пространство {slug} — в корзине: {entry}. Бэкап: {arch or '—'}.\n"
          f"Удалить совсем (необратимо): sudo bin/pult-tenant purge {entry.name} --yes {slug}")
    return entry


def restore(lay: Layout, s: Sys, slug: str) -> Path:
    """Вернуть пространство из корзины: последняя запись ``<slug>-<время>`` → образ и юниты на место → пользователь
    разблокирован → fstab и монтирование → ``create`` (чинит права и запускает). Описание, бюджет и файлы — с образа:
    сначала монтируем, потом ``create``, иначе он записал бы описание по умолчанию."""
    slug = tenants.check_slug(slug)
    need_setup(lay, s)
    p, u, img = tenants.paths(slug, lay.tenants), tenants.user_of(slug), lay.image(slug)
    found = [e for e in sorted(lay.trash.glob(f"{slug}-*")) if re.fullmatch(re.escape(slug) + r"-\d{8}-\d{6}", e.name)
             and (e / img.name).exists()] if lay.trash.is_dir() else []
    if img.exists() or mounted(p["base"]):
        raise ValueError(f"пространство {slug} уже работает — возвращать нечего")
    if not found:
        raise ValueError(f"в корзине нет пространства {slug}")
    entry, un = found[-1], lay.units(slug)
    if not user_exists(u):
        raise ValueError(f"пользователя {u} нет — вернуть можно только из резервной копии")
    s.run("usermod", "--unlock", "--expiredate", "", u, check=False)    # пароля нет — «unlock» может ругнуться
    for dst in (img, *un.values()):
        if (entry / dst.name).exists():
            s.move(entry / dst.name, dst)
    s.mkdir(p["base"], 0o700)
    fstab = lay.fstab.read_text() if lay.fstab.exists() else ""
    if not any(ln.split()[:1] == [str(img)] for ln in fstab.splitlines()):
        if lay.fstab.exists():
            backup_file(s, lay, lay.fstab)
        s.append(lay.fstab, fstab_line(lay, slug))
    s.run("systemctl", "daemon-reload")
    s.run("mount", p["base"])
    create(lay, s, slug)
    audit(s, p, "restore", entry=entry.name)
    s.out(f"Пространство {slug} возвращено из корзины ({entry.name}).")
    return entry


def purge(lay: Layout, s: Sys, name: str, yes: str | None = None):
    """Удалить из корзины навсегда: папку корзины и пользователя. Второе подтверждение — имя пространства."""
    entry = lay.trash / name
    if "/" in name or name.startswith(".") or not entry.is_dir():
        raise SystemExit(f"нет такой записи в корзине: {name} (список — pult-tenant list)")
    try:
        info = json.loads((entry / "info.json").read_text())
        slug = tenants.check_slug(info["slug"])
    except (OSError, ValueError, KeyError) as e:
        raise SystemExit(f"не читается {entry}/info.json: {e}") from None
    if not confirm(yes, slug, f"НАВСЕГДА удалить {name} и пользователя? Введите имя пространства ещё раз: "):
        raise SystemExit("Не подтверждено — ничего не удалено (нужно --yes <имя пространства>).")
    u = tenants.user_of(slug)
    if (lay.tenants / slug).exists():
        s.out(f"! пространство {slug} создано заново — пользователя {u} не удаляю")
    elif user_exists(u):
        s.run("userdel", u)
    s.run("rm", "-rf", "--one-file-system", entry)
    s.out(f"Удалено: {entry}. Бэкап {info.get('backup') or '—'} остался — удалите его сами, если не нужен.")


def listing(lay: Layout, s: Sys) -> list[dict]:
    rows = []
    for slug in tenants.slugs(lay.tenants):
        t = tenants.load(slug, lay.tenants) or {}
        p = tenants.paths(slug, lay.tenants)
        sv = lay.units(slug)["service"]
        used = s.read("df", "--output=pcent", p["base"]).splitlines()[-1:] if mounted(p["base"]) else []
        rows.append({"slug": slug, "user": tenants.user_of(slug), "mounted": mounted(p["base"]),
                     "service": s.read("systemctl", "is-active", sv.name) or "?", "disk": "".join(used).strip(),
                     "profile": t.get("profile", ""), "jurisdiction": t.get("jurisdiction", ""),
                     "budget": (f"${t['budget']['daily']:g}/день × {t['budget']['period_days']} дн. с "
                                f"{t['budget']['start']:%d.%m}" if t.get("budget") else None)})
    s.out("Включено (настройка сделана)" if tenants.enabled(lay.tenants) else "Выключено: нет настройки")
    for r in rows:
        s.out(f"{r['slug']:<24} {r['user']:<31} смонтирован={'да' if r['mounted'] else 'нет'} "
              f"tmux={r['service']} диск={r['disk'] or '—'} профиль={r['profile'] or '—'} "
              f"юрисдикция={r['jurisdiction'] or '—'} бюджет={r['budget']}")
    if lay.trash.is_dir():
        for e in sorted(os.listdir(lay.trash)):
            s.out(f"корзина: {e}")
    return rows


def set_key(lay: Layout, s: Sys, slug: str, profile: str, key: str, base_url: str = "", default: bool = False):
    """Ключ API профиля — в ``secrets.json`` пространства и в его файл настроек ``config/profiles/<id>.json``
    (оба 0600, владелец — пользователь пространства). Ключи пульта и подписка владельца не используются."""
    slug = tenants.check_slug(slug)
    t = tenants.load(slug, lay.tenants)
    if not t:
        raise SystemExit(f"нет пространства {slug}")
    if profile != GITHUB:
        tenants.check_profile(profile, t.get("jurisdiction", ""))     # «claude» сюда не попадёт: у него нет ключа
    key = key.strip()
    if not key or len(key) > 400 or any(c.isspace() for c in key):
        raise ValueError("ключ — одна строка без пробелов")
    p = tenants.paths(slug, lay.tenants)
    u = tenants.user_of(slug)
    if profile == GITHUB:                         # токен GitHub пространства (repos.py): только в его secrets.json
        try:
            secrets = json.loads(p["secrets"].read_text()) if p["secrets"].exists() else {}
        except ValueError:
            secrets = {}
        s.write(p["secrets"], json.dumps({**secrets, GITHUB: key}, indent=1) + "\n", 0o600, u, u)
        return audit(s, p, "key", profile=GITHUB, tail=key[-4:])
    prof = models.BY_ID[profile]
    state = {}
    if prof.get("gateway"):
        url = models.check_url(base_url)
        if not url:
            raise ValueError(f"у {prof['title']} нужен адрес шлюза: --base-url https://…")
        state = {"model_profiles": {profile: {"base_url": url}}}
    try:
        secrets = json.loads(p["secrets"].read_text()) if p["secrets"].exists() else {}
    except ValueError:
        secrets = {}
    secrets[prof["key"]] = key
    s.write(p["secrets"], json.dumps(secrets, indent=1) + "\n", 0o600, u, u)
    s.write(p["config_profiles"] / f"{profile}.json",
            json.dumps({"env": models.env_of(prof, key, state)}, ensure_ascii=False) + "\n", 0o600, u, u)
    if default:
        meta = meta_of(t, slug, profile=profile)
        s.write(p["meta"], json.dumps({k: v for k, v in meta.items() if k not in ("slug", "budget_usd", "budget")},
                                      ensure_ascii=False, indent=1) + "\n", 0o644)
    audit(s, p, "key", profile=profile, tail=key[-4:])


def login(lay: Layout, s: Sys, slug: str, yes: str | None = None):
    """Разрешить профиль «claude» в пространстве — после того, как владелец сам войдёт в Claude внутри него.
    Ничего не копирует: вход — вручную, ``/login`` в окне пространства."""
    slug = tenants.check_slug(slug)
    t = tenants.load(slug, lay.tenants)
    if not t:
        raise SystemExit(f"нет пространства {slug}")
    j = t.get("jurisdiction", "")
    if j and not models.allowed("claude", j):
        raise SystemExit(f"Claude недоступен для юрисдикции {j} — только профили: {', '.join(tenants.api_profiles(j))}")
    s.out("ВНИМАНИЕ. " + LOGIN_WARNING)
    if not confirm(yes, "да", "Это только для ваших тестов? Введите «да»: "):
        raise SystemExit("Не подтверждено — ничего не сделано (нужно --yes да).")
    p = tenants.paths(slug, lay.tenants)
    meta = {k: v for k, v in t.items() if k not in ("slug", "budget_usd", "budget")} | {
        "claude_login": True, "claude_login_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    s.write(p["meta"], json.dumps(meta, ensure_ascii=False, indent=1) + "\n", 0o644)
    audit(s, p, "claude_login")
    sock, u = p["socket"], tenants.user_of(slug)
    s.out(f"Теперь войдите сами, в своём терминале: sudo -u {u} {tenants.tmux_bin(lay.tenants)} -S {sock} "
          f"new-session -A -s login claude — и /login в окне (выйти из окна: Ctrl-b d). Отменить: "
          f"sudo bin/pult-tenant logout {slug}.")


def logout(lay: Layout, s: Sys, slug: str):
    slug = tenants.check_slug(slug)
    t = tenants.load(slug, lay.tenants)
    if not t:
        raise SystemExit(f"нет пространства {slug}")
    p = tenants.paths(slug, lay.tenants)
    meta = {k: v for k, v in t.items() if k not in ("slug", "budget_usd", "budget", "claude_login", "claude_login_at")}
    if meta.get("profile") == "claude":
        meta["profile"] = tenants.default_profile(meta.get("jurisdiction", ""))
    s.write(p["meta"], json.dumps(meta, ensure_ascii=False, indent=1) + "\n", 0o644)
    cred = p["claude"] / ".credentials.json"
    if cred.exists():
        s.run("rm", "-f", cred)
    audit(s, p, "claude_logout")
    s.out(f"Вход в Claude в {slug} выключен; профиль — {meta['profile']}.")


def set_mcp(lay: Layout, s: Sys, slug: str, kind: str, secret: str, engine: str = "yandex", folder: str = "",
            rclone: str = ""):
    """Базовая интеграция пространства (задача 48): свой MCP-сервер пульта ``base_mcp.py`` — веб-поиск или Google Диск
    через rclone. Всё — в папке пространства (``config/mcp``, владелец — пользователь пространства): копия сервера,
    ключ или свой ``rclone.conf`` (0600), rclone — копией, если он лежит там, куда пространство не достаёт. Запись в
    ``config/claude/.claude.json`` (``mcpServers``) — команда и пути, без ключа. Ключи владельца не используются."""
    from gas_pult import mcp
    slug = tenants.check_slug(slug)
    if not tenants.load(slug, lay.tenants):
        raise SystemExit(f"нет пространства {slug}")
    p, u = tenants.paths(slug, lay.tenants), tenants.user_of(slug)
    d = p["config"] / "mcp"
    s.mkdir(d, 0o700, u, u)
    s.write(d / "base_mcp.py", mcp.BASE_SERVER.read_text(encoding="utf-8"), 0o644, u, u)
    secret = secret.strip()
    if kind == "websearch":
        if engine not in {e["v"] for e in mcp.SEARCH_ENGINES}:
            raise ValueError(f"сервис поиска — один из: {', '.join(e['v'] for e in mcp.SEARCH_ENGINES)}")
        if not secret or len(secret) > 400 or any(c.isspace() for c in secret):
            raise ValueError("ключ — одна строка без пробелов")
        env = {"GAS_SEARCH_ENGINE": engine, "GAS_SEARCH_KEY_FILE": str(d / "websearch.key")}
        if engine == "yandex":
            if not re.match(r"^[a-z0-9]{6,40}$", folder):
                raise ValueError("для Яндекса нужен --folder: ID каталога Yandex Cloud")
            env["GAS_SEARCH_FOLDER"] = folder
        s.write(d / "websearch.key", secret + "\n", 0o600, u, u)
    elif kind == "drive":
        src = rclone or shutil.which("rclone") or ""
        if not src or not Path(src).is_file():
            raise ValueError("нет rclone: --rclone /путь/к/rclone")
        exe = d / "rclone"
        if Path(src).resolve() != exe:
            s.run("install", "-o", u, "-g", u, "-m", "0755", src, exe)
        conf = d / "rclone.conf"
        s.write(conf, f"[gdrive]\ntype = drive\nscope = drive\ntoken = {mcp.rclone_token(secret)}\n", 0o600, u, u)
        env = {"RCLONE_CONFIG": str(conf), "GAS_DRIVE_REMOTE": "gdrive", "GAS_DRIVE_RCLONE": str(exe)}
    else:
        raise ValueError("интеграция — websearch или drive")
    cj = p["claude"] / ".claude.json"
    try:
        cfg = json.loads(cj.read_text()) if cj.exists() else {}
    except ValueError:
        cfg = {}
    cfg.setdefault("mcpServers", {})[kind] = {"type": "stdio", "command": "/usr/bin/python3",
                                              "args": [str(d / "base_mcp.py"), "search" if kind == "websearch"
                                                       else "drive"], "env": env}
    s.write(cj, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", 0o600, u, u)
    audit(s, p, "mcp", kind=kind, engine=engine if kind == "websearch" else "")
    s.out(f"Интеграция {kind} в {slug} подключена; открытые сессии пространства увидят её после перезапуска.")


def set_docs(lay: Layout, s: Sys, slug: str, folder: str = "Документы"):
    """«Документы» в пространстве (GAS-16, RAG): поиск по файлам клиента. Копия сервера ``docs_mcp.py`` (+ ``_core``)
    — в ``config/mcp`` пространства, папка — внутри его домашней папки (по умолчанию ``Документы``), индекс — там же,
    в ``config/mcp`` (0600). Запись в ``.claude.json`` пространства и пометка ``docs`` в описании — пульт покажет
    бейджик «Спросить по документам». Чужие папки и папки владельца — нельзя."""
    from gas_pult import mcp
    slug = tenants.check_slug(slug)
    t = tenants.load(slug, lay.tenants)
    if not t:
        raise SystemExit(f"нет пространства {slug}")
    folder = " ".join(str(folder or "Документы").split())
    rel = Path(folder)
    if not folder or rel.is_absolute() or ".." in rel.parts or len(folder) > 120:
        raise ValueError("папка — внутри пространства, без «/» в начале и без «..», например Документы")
    p, u = tenants.paths(slug, lay.tenants), tenants.user_of(slug)
    d, docs = p["config"] / "mcp", p["home"] / rel
    s.mkdir(d, 0o700, u, u)
    s.mkdir(docs, 0o700, u, u)
    for src in (mcp.DOCS_SERVER, mcp.DOCS_SERVER.with_name("_core.py")):
        s.write(d / src.name, src.read_text(encoding="utf-8"), 0o644, u, u)
    cj = p["claude"] / ".claude.json"
    try:
        cfg = json.loads(cj.read_text()) if cj.exists() else {}
    except ValueError:
        cfg = {}
    env = {"GAS_DOCS_DIRS": str(docs), "GAS_DOCS_INDEX": str(d / "docs.sqlite")}
    cfg.setdefault("mcpServers", {})["docs"] = {"type": "stdio", "command": "/usr/bin/python3",
                                                "args": [str(d / "docs_mcp.py")], "env": env}
    s.write(cj, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", 0o600, u, u)
    meta = {k: v for k, v in t.items() if k not in ("slug", "budget_usd", "budget")} | {"docs": folder}
    s.write(p["meta"], json.dumps(meta, ensure_ascii=False, indent=1) + "\n", 0o644)
    audit(s, p, "docs", folder=folder)
    s.out(f"«Документы» в {slug}: папка {folder} в пространстве; открытые сессии увидят find_in_docs после "
          "перезапуска.")


BRIDGE_HASH = "bridge.sha256"                    # хэш токена моста пространства: пульт читает (root:pult-ro 0640)


def set_bridge(lay: Layout, s: Sys, slug: str, panel: str = "http://127.0.0.1:8765", token: str = ""):
    """Мост к браузерам фокус-пользователей для пространства (владелец 17.11, «отдельный пользователь Linux»): клиент
    ``bridge_client.py`` → ``config/mcp/bridge_mcp.py``, токен пространства ``config/mcp/bridge.token`` (0600, владелец
    — пользователь пространства), хэш токена ``<папка>/bridge.sha256`` (root:pult-ro 0640) и запись MCP
    «browser-local» в ``config/claude/.claude.json``. Повторный запуск — тот же токен (пока файл на месте).
    Откат: ``pult-tenant bridge <slug> --off``."""
    import hashlib
    import secrets as _secrets
    slug = tenants.check_slug(slug)
    if not tenants.load(slug, lay.tenants):
        raise SystemExit(f"нет пространства {slug}")
    p, u = tenants.paths(slug, lay.tenants), tenants.user_of(slug)
    d = p["config"] / "mcp"
    s.mkdir(d, 0o700, u, u)
    s.write(d / "bridge_mcp.py", (Path(__file__).with_name("bridge_client.py")).read_text(encoding="utf-8"),
            0o644, u, u)
    tf = d / "bridge.token"
    if not token:
        try:
            token = tf.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
    token = token or _secrets.token_urlsafe(32)
    s.write(tf, token + "\n", 0o600, u, u)
    s.write(p["base"] / BRIDGE_HASH, hashlib.sha256(token.encode()).hexdigest() + "\n", 0o640, "root",
            tenants.GROUP_RO)
    cj = p["claude"] / ".claude.json"
    try:
        cfg = json.loads(cj.read_text()) if cj.exists() else {}
    except ValueError:
        cfg = {}
    cfg.setdefault("mcpServers", {})["browser-local"] = {
        "type": "stdio", "command": "/usr/bin/python3", "args": [str(d / "bridge_mcp.py")],
        "env": {"GAS_PULT_PANEL_URL": panel, "GAS_PULT_BRIDGE_TOKEN_FILE": str(tf)}}
    s.write(cj, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", 0o600, u, u)
    audit(s, p, "bridge")
    s.out(f"Мост к браузерам фокус-ссылок в {slug} подключён; открытые сессии увидят его после перезапуска.")


def bridge_off(lay: Layout, s: Sys, slug: str):
    """Откат ``set_bridge``: файлы моста — в сторону (не удаляются), запись MCP убрана."""
    slug = tenants.check_slug(slug)
    p, u = tenants.paths(slug, lay.tenants), tenants.user_of(slug)
    for f in (p["base"] / BRIDGE_HASH, p["config"] / "mcp" / "bridge.token"):
        if f.exists():
            s.run("mv", str(f), f"{f}.off")
    cj = p["claude"] / ".claude.json"
    try:
        cfg = json.loads(cj.read_text()) if cj.exists() else {}
    except ValueError:
        cfg = {}
    if (cfg.get("mcpServers") or {}).pop("browser-local", None) is not None:
        s.write(cj, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", 0o600, u, u)
    audit(s, p, "bridge-off")
    s.out(f"Мост в {slug} выключен.")


SUDOERS = "sudoers.d/gas-pult-tenants"            # правило пульта: tmux и claude от имени пользователей пространства
OWNER_NAME = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
CLAUDE_INSTALL = "https://claude.ai/install.sh"


def check_owner(owner: str | None, exists: bool = True) -> str:
    """Пользователь пульта — как ``check_owner`` в bin/pult-tenant-setup: задан, не root, обычное имя, есть."""
    owner = str(owner or "")
    if not owner:
        raise ValueError("не знаю пользователя пульта: --owner ПОЛЬЗОВАТЕЛЬ (тот, под кем работает пульт)")
    if owner == "root":
        raise ValueError("пользователь пульта — не root: --owner ПОЛЬЗОВАТЕЛЬ")
    if not OWNER_NAME.match(owner):
        raise ValueError(f"странное имя пользователя: {owner}")
    if exists and not user_exists(owner):
        raise ValueError(f"нет пользователя {owner}")
    return owner


def sudoers_text(owner: str, tmux: str, lay: Layout | None = None) -> str:
    """Правило sudo пульта — единственный источник: его же пишет ``pult-tenant-setup install`` (зовёт
    ``pult-tenant sudoers-text``) и чинит ``pult-tenant repair-sudo``. Пульт (owner) — tmux и claude от имени
    пользователей пространств (группа pult-tenants), без пароля; root и другие команды правило не даёт."""
    lay = lay or Layout()
    owner = check_owner(owner, exists=False)
    if not tmux.startswith("/") or any(c.isspace() or c in ",:=\\" for c in tmux):
        raise ValueError(f"путь к tmux — абсолютный, без пробелов и запятых: {tmux}")
    f = lay.etc / SUDOERS
    return (f"# gas-pult: пульт ({owner}) управляет окнами демо-пространств — tmux и claude от имени их пользователей\n"
            f"# (группа {GROUP_TENANTS}), без пароля. Создано bin/pult-tenant-setup. Откат: sudo bin/pult-tenant-setup "
            f"uninstall\n# (или sudo rm {f}).\n"
            "# tmux — с любыми аргументами: сузить их нечем (sudo-rs не знает шаблонов в аргументах), и это не даёт "
            "больше,\n# чем само право открыть окно в пространстве (а в нём — любую команду от имени его "
            "пользователя).\n"
            f"{owner} ALL=(%{GROUP_TENANTS}) NOPASSWD: {tmux}\n"
            f"{owner} ALL=(%{GROUP_TENANTS}) NOPASSWD: {lay.tenants}/*/home/.local/bin/claude, /usr/local/bin/claude\n")


def _visudo(s: Sys, *args) -> bool:
    """visudo -c… — только проверка, ничего не меняет (выполняется и в сухом прогоне)."""
    exe = shutil.which("visudo") or "/usr/sbin/visudo"
    try:
        return s.runner([exe, *map(str, args)], capture_output=True, text=True).returncode == 0
    except OSError:
        return False


def repair_sudo(lay: Layout, s: Sys, owner: str | None = None, tmux: str | None = None) -> bool:
    """Вернуть правило пульта (tmux/claude) в ``/etc/sudoers.d/gas-pult-tenants``, если его нет или оно другое
    (22.11 его затёрло правило администратора). Меняет только этот файл: проверка ``visudo -cf`` до установки,
    бэкап в ``etc-backup``, 0440 root:root, затем ``visudo -c`` всего sudoers — ошибка: файл из бэкапа.
    Правило администратора (``gas-pult-tenant-admin``) не трогает. Вернёт True, если файл переписан."""
    caller = os.environ.get("SUDO_USER")
    if caller and caller != "root":
        # вызов через «sudo -n» без пароля (правило администратора): правило — только для того, кто вызвал, и только
        # для настоящего tmux — иначе команда root без пароля выдавала бы права другому пользователю или программе
        if owner and owner != caller:
            raise SystemExit(f"--owner {owner}: через sudo правило ставится только для вызвавшего ({caller})")
        if tmux:
            raise SystemExit("--tmux через sudo не принимается: путь — из отметки настройки или системный tmux")
    marker = tenants.marker(lay.tenants) or {}
    owner = check_owner(owner or caller or marker.get("owner"))
    tmux = tmux or marker.get("tmux") or shutil.which("tmux") or "/usr/bin/tmux"
    text, f = sudoers_text(owner, tmux, lay), lay.etc / SUDOERS
    try:
        old = f.read_text(encoding="utf-8")
    except OSError:
        old = None
    if old == text:
        s.out(f"✓ правило пульта в {f} — как надо")
        return False
    s.out(f"! правило пульта в {f} " + ("отсутствует" if old is None else "другое") + " — ставлю:")
    s.out("".join(f"    {line}\n" for line in text.splitlines()).rstrip("\n"))
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "gas-pult-tenants"
        tmp.write_text(text, encoding="utf-8")
        ok = _visudo(s, "-cf", tmp)
    if s.dry:
        s.out("  (сухой прогон: правило не ставлю) visudo: " + ("правило верно" if ok else "правило НЕ принято"))
        return False
    if not ok:
        raise SystemExit("visudo не принял правило — ничего не поставлено")
    bak = backup_file(s, lay, f) if old is not None else None
    s.write(f, text, 0o440)
    if not _visudo(s, "-c"):
        if bak:
            s.run("cp", "-a", bak, f)
        else:
            s.run("rm", "-f", f)
        raise SystemExit("visudo -c: ошибка во всём sudoers — файл возвращён как был")
    s.out(f"Готово: пульт снова открывает окна пространств. Откат: sudo cp -a {bak} {f}" if bak else
          f"Готово: пульт снова открывает окна пространств. Откат: sudo rm {f}")
    return True


def _as_tenant(lay: Layout, slug: str, *argv) -> list[str]:
    """Команда от имени пользователя пространства с чистым окружением: ни переменных владельца, ни его PATH и HOME."""
    p = tenants.paths(slug, lay.tenants)
    return ["runuser", "-u", tenants.user_of(slug), "--", "env", "-i", f"HOME={p['home']}", f"TMPDIR={p['tmp']}",
            f"CLAUDE_CONFIG_DIR={p['claude']}", "PATH=/usr/bin:/bin", "LANG=C.UTF-8", *map(str, argv)]


def install_claude(lay: Layout, s: Sys, slug: str, update: bool = False) -> str:
    """Claude Code в домашнюю папку пространства (``home/.local/bin/claude``) — установщиком Anthropic от имени
    пользователя пространства. Уже стоит — только версия (``--update`` — поставить заново, свежий). Подписку и
    ``~/.claude`` владельца не трогает: вход — отдельно (ключ API или ``login``)."""
    slug = tenants.check_slug(slug)
    if not tenants.load(slug, lay.tenants):
        raise SystemExit(f"нет пространства {slug}")
    p = tenants.paths(slug, lay.tenants)
    if not p["home"].is_dir() and not s.dry:
        raise SystemExit(f"нет {p['home']}: пространство не смонтировано — sudo bin/pult-tenant create {slug}")
    exe = p["home"] / ".local/bin/claude"
    version = s.read(*_as_tenant(lay, slug, exe, "--version")) if exe.exists() else ""
    if version and not update:
        s.out(f"✓ Claude Code в {slug} уже установлен: {version} (обновить — --update)")
        return version
    # строка для bash — постоянная: имя пространства в неё не попадает (оно только в runuser -u и HOME=)
    s.run(*_as_tenant(lay, slug, "bash", "-c", f'cd "$HOME" && curl -fsSL {CLAUDE_INSTALL} | bash'))
    if s.dry:
        return ""
    version = s.read(*_as_tenant(lay, slug, exe, "--version"))
    if not version:
        raise SystemExit(f"Claude Code в {slug} не отвечает: {exe} --version — пусто. Повторите или смотрите вывод "
                         "выше.")
    audit(s, p, "claude_install", version=version, update=update)
    s.out(f"Claude Code в {slug}: {version}. Дальше — ключ модели: "
          f"sudo bin/pult-tenant key {slug} <профиль> --default")
    return version


def login_screen(lay: Layout, s: Sys, slug: str) -> None:
    """Окно ``login`` с Claude Code в tmux пространства — для ``/login`` через панель (окно видно в списке окон
    пространства). Только после ``pult-tenant login`` (вход в Claude — для тестов владельца)."""
    slug = tenants.check_slug(slug)
    t = tenants.load(slug, lay.tenants)
    if not t:
        raise SystemExit(f"нет пространства {slug}")
    if not t.get("claude_login"):
        raise SystemExit(f"вход в Claude в {slug} не разрешён: сначала sudo bin/pult-tenant login {slug}")
    p, tmux = tenants.paths(slug, lay.tenants), tenants.tmux_bin(lay.tenants)
    sock, exe = p["socket"], p["home"] / ".local/bin/claude"
    if not exe.exists() and not s.dry:
        raise SystemExit(f"Claude Code в {slug} не установлен: sudo bin/pult-tenant claude {slug}")
    r = s.runner(_as_tenant(lay, slug, tmux, "-S", sock, "has-session", "-t", "=login"), capture_output=True,
                 text=True) if not s.dry else None
    if r is not None and r.returncode == 0:
        s.out(f"✓ окно login в {slug} уже открыто — панель → пространство {slug} → окно login")
        return
    s.run(*_as_tenant(lay, slug, tmux, "-S", sock, "new-session", "-d", "-s", "login", "-c", p["home"], exe))
    audit(s, p, "claude_login_screen")
    s.out(f"Окно login открыто: панель → пространство {slug} → окно login → /login. Закрыть: в окне /exit.")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pult-tenant", description="Демо-пространства gas-pult (запускать через sudo). "
                                 "Подробно — docs/TENANTS.md.")
    ap.add_argument("--dry-run", action="store_true", help="только показать, что будет сделано")
    ap.add_argument("--srv", default="/srv/pult", help=argparse.SUPPRESS)
    ap.add_argument("--etc", default="/etc", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="создать пространство (повторно — починить и обновить описание)")
    c.add_argument("slug")
    c.add_argument("--title")
    c.add_argument("--jurisdiction", help="страна клиента: RU — только российские профили")
    c.add_argument("--persona", help=f"вид панели по умолчанию ({', '.join(tenants.personas.PERSONAS)})")
    c.add_argument("--profile", help="профиль модели (по умолчанию — первый с ключом API для юрисдикции)")
    c.add_argument("--budget", type=float, help=f"норма USD в день (по умолчанию {tenants.DEFAULT_BUDGET}); запас "
                   "периода = норма × --period, тратить можно больше нормы за счёт будущих дней")
    c.add_argument("--period", type=int, help="дней в периоде бюджета (по умолчанию 30)")
    c.add_argument("--day-cap", type=float,
                   help="потолок дня в нормах, например 3 (по умолчанию выключен; 0 — выключить)")
    c.add_argument("--start", help="первый день периода ГГГГ-ММ-ДД (по умолчанию — прежний или сегодня)")
    c.add_argument("--tz", help="часовой пояс пространства для напоминаний, например Europe/Moscow (по умолчанию — по "
                   "стране: RU Москва, AE Дубай, NL Амстердам, DE Берлин, ES Мадрид, GB Лондон, US Нью-Йорк, "
                   "CA Торонто)")
    c.add_argument("--assistant", help=f"имя помощника в CLAUDE.md персоны business_owner (по умолчанию "
                   f"{space_claudemd.DEFAULT_NAME})")
    c.add_argument("--size", default=DEFAULT_SIZE, help="диск пространства (по умолчанию 2G)")
    sub.add_parser("list", help="пространства, их состояние и корзина")
    ag = sub.add_parser("agents", help="разложить слепых проверяющих в пространства (без имён — во все)")
    ag.add_argument("slugs", nargs="*")
    b = sub.add_parser("backup", help="архив пространства в /srv/pult/backups")
    b.add_argument("slug")
    d = sub.add_parser("destroy", help="бэкап и перенос в корзину (не удаляет)")
    d.add_argument("slug")
    d.add_argument("--yes", metavar="ИМЯ", help="подтверждение: имя пространства")
    rt = sub.add_parser("restore", help="вернуть пространство из корзины (последнюю запись)")
    rt.add_argument("slug")
    pg = sub.add_parser("purge", help="удалить запись корзины навсегда (второе подтверждение)")
    pg.add_argument("entry")
    pg.add_argument("--yes", metavar="ИМЯ", help="подтверждение: имя пространства")
    k = sub.add_parser("key", help="ключ API профиля для пространства (ключ — со стандартного ввода)")
    k.add_argument("slug")
    k.add_argument("profile", choices=[*(p["id"] for p in models.PROFILES if p.get("key")), GITHUB],
                   help="профиль модели — или github: токен GitHub пространства (репозитории в сессиях)")
    k.add_argument("--base-url", default="", help="адрес шлюза (GigaChat, YandexGPT)")
    k.add_argument("--default", action="store_true", help="сделать профилем пространства по умолчанию")
    m = sub.add_parser("mcp", help="веб-поиск или Google Диск (rclone) для пространства (ключ — со стандартного ввода)")
    m.add_argument("slug")
    m.add_argument("kind", choices=["websearch", "drive"])
    m.add_argument("--engine", default="yandex", help="сервис поиска: yandex, brave, tavily, exa")
    m.add_argument("--folder", default="", help="ID каталога Yandex Cloud (для yandex)")
    m.add_argument("--rclone", default="", help="путь к rclone (для drive; копируется в пространство)")
    dc = sub.add_parser("docs", help="«Документы»: поиск по файлам пространства (папка внутри него)")
    dc.add_argument("slug")
    dc.add_argument("folder", nargs="?", default="Документы", help="папка внутри пространства (по умолчанию Документы)")
    br = sub.add_parser("bridge", help="мост к браузерам фокус-ссылок пространства (MCP browser-local)")
    br.add_argument("slug")
    br.add_argument("--panel", default="http://127.0.0.1:8765", help="адрес панели с сервера")
    br.add_argument("--off", action="store_true", help="выключить (откат)")
    lg = sub.add_parser("login", help="разрешить ручной вход в Claude — только для ваших тестов")
    lg.add_argument("slug")
    lg.add_argument("--yes", metavar="да")
    lo = sub.add_parser("logout", help="выключить вход в Claude в пространстве")
    lo.add_argument("slug")
    rs = sub.add_parser("repair-sudo", help="вернуть правило sudo пульта (tmux, claude), если его нет или оно другое")
    rs.add_argument("--owner", help="пользователь пульта (по умолчанию — тот, кто запустил sudo)")
    rs.add_argument("--tmux", help="путь к tmux (по умолчанию — из отметки настройки)")
    st = sub.add_parser("sudoers-text", help=argparse.SUPPRESS)       # для bin/pult-tenant-setup: один источник
    st.add_argument("--owner", required=True)
    st.add_argument("--tmux", required=True)
    cl = sub.add_parser("claude", help="поставить Claude Code в пространство (от имени его пользователя)")
    cl.add_argument("slug")
    cl.add_argument("--update", action="store_true", help="поставить заново (свежую версию)")
    rj = sub.add_parser("repair-journals", help="починить права журналов Claude Code и Antigravity у пространств "
                        "(группа pult-ro, setgid); без имён — у всех; с --dry-run — только список")
    rj.add_argument("slugs", nargs="*")
    ls = sub.add_parser("login-screen", help="окно login с Claude в пространстве — для /login через панель")
    ls.add_argument("slug")
    ck = sub.add_parser("check", help="автотест изоляции: из A — к файлам, процессам и tmux B и к ~владельца")
    ck.add_argument("a")
    ck.add_argument("b")
    ck.add_argument("--owner", help="пользователь пульта (по умолчанию — тот, кто запустил sudo)")
    return ap


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    lay, s = Layout(Path(a.srv), Path(a.etc)), Sys(dry=a.dry_run)
    if a.cmd == "sudoers-text":
        try:
            sys.stdout.write(sudoers_text(a.owner, a.tmux, lay))
        except ValueError as e:
            print(f"Ошибка: {e}", file=sys.stderr)
            return 2
        return 0
    if a.cmd not in ("list",) and not a.dry_run and os.geteuid() != 0:
        print("Нужны права root: sudo bin/pult-tenant … (или --dry-run — только показать шаги)", file=sys.stderr)
        return 2
    os.umask(0o077)
    try:
        if a.cmd == "create":
            create(lay, s, a.slug, a.title, a.jurisdiction, a.persona, a.profile, a.budget, a.size, a.period,
                   a.day_cap, a.start, a.assistant, a.tz)
        elif a.cmd == "list":
            listing(lay, s)
        elif a.cmd == "agents":
            agents(lay, s, a.slugs)
        elif a.cmd == "backup":
            backup(lay, s, a.slug)
        elif a.cmd == "destroy":
            destroy(lay, s, a.slug, a.yes)
        elif a.cmd == "restore":
            restore(lay, s, a.slug)
        elif a.cmd == "purge":
            purge(lay, s, a.entry, a.yes)
        elif a.cmd == "key":
            key = sys.stdin.readline() if not sys.stdin.isatty() else getpass.getpass("Ключ (не отображается): ")
            set_key(lay, s, a.slug, a.profile, key, a.base_url, a.default)
        elif a.cmd == "mcp":
            ask = "Ключ сервиса поиска (не отображается): " if a.kind == "websearch" else ""
            secret = (sys.stdin.read() if not sys.stdin.isatty() else
                      getpass.getpass(ask) if ask else input("Ответ rclone authorize \"drive\" (одной строкой): "))
            set_mcp(lay, s, a.slug, a.kind, secret, a.engine, a.folder, a.rclone)
        elif a.cmd == "docs":
            set_docs(lay, s, a.slug, a.folder)
        elif a.cmd == "bridge":
            (bridge_off(lay, s, a.slug) if a.off else set_bridge(lay, s, a.slug, a.panel))
        elif a.cmd == "login":
            login(lay, s, a.slug, a.yes)
        elif a.cmd == "logout":
            logout(lay, s, a.slug)
        elif a.cmd == "repair-sudo":
            repair_sudo(lay, s, a.owner, a.tmux)
        elif a.cmd == "claude":
            install_claude(lay, s, a.slug, a.update)
        elif a.cmd == "repair-journals":
            repair_journals(lay, s, a.slugs)
        elif a.cmd == "login-screen":
            login_screen(lay, s, a.slug)
        elif a.cmd == "check":
            from gas_pult import tenant_check
            return tenant_check.main(lay.tenants, a.a, a.b, a.owner)
    except ValueError as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as e:
        print(f"Ошибка: команда {shlex.join(e.cmd)} вернула {e.returncode}. Повторный запуск продолжит с этого шага.",
              file=sys.stderr)
        return 1
    return 0
