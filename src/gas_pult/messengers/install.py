"""Автоустановка и обновление программ мостов (#987, владелец 20.12: «подключения ставятся и чинятся сами»).

Человек не получает «команду для администратора»: перед запуском моста ``ensure(svc)`` сам ставит недостающее и
обновляет устаревшее — Baileys (npm, точный набор пакетов — ``wa_node/package-lock.json``), signal-cli (архив с
GitHub), Telethon (свой venv). Всё — в папку данных пульта, без sudo; версия проверяется, а не только наличие папки
(старый Baileys 7.0.0-rc14 WhatsApp отклоняет кодом 405). Нет сети или Node — понятная ошибка ``NotInstalled`` с
причиной; если прежняя программа на месте, мост работает на ней.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.request
from pathlib import Path

from gas_pult import messengers as M

_lock = threading.Lock()
NPM_TIMEOUT = 240
DOWNLOAD_TIMEOUT = 300


def _wa_lock(d: Path) -> bytes:
    try:
        return (d / "package-lock.json").read_bytes()
    except OSError:
        return b""


def signal_version() -> str:
    """Версия поставленного нами signal-cli (метка рядом); чужой (``GAS_MSG_SIGNAL_CLI``) не трогаем."""
    try:
        return (M.shared_root() / "signal" / "bin" / ".version").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def outdated(svc: str) -> bool:
    """Программа есть, но не той версии, что закреплена в коде."""
    if svc == "whatsapp":
        return M.has_baileys(b := M.baileys_dir()) and _wa_lock(b) != _wa_lock(M.WA_NODE)
    if svc == "signal" and not os.environ.get("GAS_MSG_SIGNAL_CLI"):
        return bool(M.signal_bin()) and signal_version() != M.SIGNAL_CLI
    return False


def _run(cmd: list[str], cwd: Path | None, timeout: int, what: str):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise M.NotInstalled(f"{what}: установка не уложилась в {timeout} с — проверьте сеть сервера") from None
    except OSError as e:
        raise M.NotInstalled(f"{what}: не запустить {cmd[0]}: {e.strerror or e}") from None
    if r.returncode != 0:
        tail = " ".join((r.stderr or r.stdout or "").split())[-200:]
        raise M.NotInstalled(f"{what}: установка не удалась ({tail or 'код ' + str(r.returncode)})")


def install_baileys() -> None:
    """Ставим рядом и меняем папку целиком: при сбое прежняя цела. Она остаётся в ``node.prev`` до следующего
    обновления — из неё могут работать уже запущенные мосты других людей."""
    node = M.node()
    if not node:
        raise M.NotInstalled("WhatsApp: на сервере нет Node.js 20+ — без него мост не запустить")
    b = M.baileys_dir()
    b.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    npm = shutil.which("npm", path=os.pathsep.join([str(Path(node).parent), os.environ.get("PATH", "")])) or "npm"
    with tempfile.TemporaryDirectory(prefix="node.", dir=b.parent) as tmp:
        new = shutil.copytree(M.WA_NODE, Path(tmp) / "node")
        _run([npm, "ci", "--no-audit", "--no-fund", "--omit=dev", "--ignore-scripts"], new, NPM_TIMEOUT,
             "WhatsApp (Baileys)")
        if not M.has_baileys(new):
            raise M.NotInstalled("WhatsApp (Baileys): npm закончил без ошибки, но пакета нет — повторите попытку")
        shutil.rmtree(prev := b.with_name("node.prev"), ignore_errors=True)
        if b.exists():
            b.rename(prev)
        new.rename(b)


def install_signal() -> None:
    d = M.shared_root() / "signal" / "bin"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    url = (f"https://github.com/AsamK/signal-cli/releases/download/v{M.SIGNAL_CLI}/"
           f"signal-cli-{M.SIGNAL_CLI}-Linux-native.tar.gz")
    with tempfile.TemporaryDirectory(dir=d.parent) as tmp:
        arc = Path(tmp) / "s.tar.gz"
        try:
            with urllib.request.urlopen(url, timeout=60) as r, open(arc, "wb") as f:
                shutil.copyfileobj(r, f)
            with tarfile.open(arc) as t:
                t.extractall(tmp, filter="data")
        except (OSError, tarfile.TarError) as e:
            raise M.NotInstalled(f"Signal: не скачать signal-cli {M.SIGNAL_CLI} ({e}) — проверьте сеть") from None
        found = next((p for p in Path(tmp).rglob("signal-cli") if p.is_file()), None)
        if not found:
            raise M.NotInstalled("Signal: в архиве нет signal-cli")
        found.chmod(0o755)
        os.replace(found, d / "signal-cli")
    (d / ".version").write_text(M.SIGNAL_CLI + "\n", encoding="utf-8")


def install_telethon() -> None:
    d = M.shared_root() / "telegram"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    _run(["python3", "-m", "venv", str(d / "venv")], None, 120, "Telegram (venv)")
    _run([str(d / "venv" / "bin" / "pip"), "install", "--quiet", M.TELETHON], None, NPM_TIMEOUT, "Telegram (Telethon)")


def install_maxweb() -> None:
    d = M.shared_root() / "maxweb"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    _run(["python3", "-m", "venv", str(d / "venv")], None, 120, "MAX (venv)")
    _run([str(d / "venv" / "bin" / "pip"), "install", "--quiet", M.PYMAX], None, NPM_TIMEOUT, "MAX (PyMax)")


def ensure(svc: str) -> bool:
    """Поставить или обновить нужное для ``svc``. True — что-то сделали. Ошибка — ``NotInstalled`` с причиной."""
    if M.need_install(svc) is None and not outdated(svc):
        return False
    with _lock:                                           # два запроса подряд — одна установка
        if M.need_install(svc) is None and not outdated(svc):
            return False
        try:
            {"whatsapp": install_baileys, "signal": install_signal, "telegram": install_telethon,
             "maxweb": install_maxweb}[svc]()
        except (M.NotInstalled, OSError) as e:
            if M.need_install(svc):
                raise M.NotInstalled(str(e)) from None
            print(f"{svc}: обновить не вышло, мост работает на прежней программе: {e}", file=sys.stderr, flush=True)
            return False
        M.stop(svc)                                       # старый мост остановить: он держит прежнюю версию
        return True
