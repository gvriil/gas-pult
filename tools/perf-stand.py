#!/usr/bin/env python3
"""Стенд для замеров скорости (T165): настоящая панель на СИНТЕТИЧЕСКИХ данных, свой tmux и своя домашняя папка.

    perf-stand.py [--windows 40] [--port 0]     # печатает JSON {"url", "cookie"} и ждёт; Ctrl+C — всё убрать

Окна — настоящие окна tmux на отдельном сокете, в них «агент» (процесс с именем claude): сервер делает те же вызовы
tmux, что в бою. Журналов и переписки нет, чужие данные не читаются: HOME, данные пульта и сокет — во временной папке,
которая удаляется при выходе. Боевой пульт и tmux не затрагиваются.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--windows", type=int, default=40)
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args()
    root = Path(tempfile.mkdtemp(prefix="perf-stand-"))
    os.chmod(root, 0o700)
    home, data, sock = root / "home", root / "data", str(root / "tmux.sock")
    for d in (home, data):
        d.mkdir()
    os.environ.update(
        HOME=str(home),
        GAS_PULT_DATA_DIR=str(data),
        GAS_PULT_TMUX_SOCKET=sock,
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_STATE_HOME=str(home / ".local/state"),
    )
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from gas_pult import webapp
    from gas_pult.config import Config

    cfg = Config(token="1:T", owners=[1])
    tm = ["tmux", "-S", sock]
    shell = (
        "printf '%s\\n' 'Агент работает над задачей {i}' '● Читает файл report.md' '? для подсказок'; "
        "exec -a claude sleep 100000"
    )
    for i in range(a.windows):
        proj = home / "projects" / f"proj-{i % 8}"
        proj.mkdir(parents=True, exist_ok=True)
        cmd = (
            [*tm, "new-session", "-d", "-s", cfg.session, "-n", f"chat-{i}", "-c", str(proj)]
            if i == 0
            else [*tm, "new-window", "-t", cfg.session, "-n", f"chat-{i}", "-c", str(proj)]
        )
        subprocess.run([*cmd, "bash", "-c", shell.format(i=i)], check=True)
    webapp.Tmux.ttl = webapp.WINDOWS_TTL  # список окон — в кэше, как в бою (webapp.serve)
    p = webapp.Panel(cfg)
    p.people.accept(1)
    p.people.set_country(1, chosen="NL")
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), webapp.handler(p))
    for _ in range(100):  # замер пустого списка ничего не значит: ждём, пока панель увидит все окна
        if (seen := len(p.sessions())) >= a.windows:
            break
        time.sleep(0.1)
    else:
        subprocess.run([*tm, "kill-server"], capture_output=True)
        shutil.rmtree(root, ignore_errors=True)
        raise SystemExit(f"стенд не готов: панель видит окон {seen} из {a.windows}")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(
        json.dumps(
            {
                "url": f"http://127.0.0.1:{srv.server_address[1]}/",
                "cookie": f"{webapp.webauth.COOKIE}={p.auth.issue(1)}",
                "windows": a.windows,
            }
        ),
        flush=True,
    )
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        subprocess.run([*tm, "kill-server"], capture_output=True)
        shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
