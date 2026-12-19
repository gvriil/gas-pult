#!/usr/bin/env python3
"""Нагрузка на панель несколькими «вкладками» (T165): каждая раз в ``--every`` секунд спрашивает те же маршруты, что
открытая панель (проекты, активность, подсказка), как в журнале боя. Только стандартная библиотека.

    perf-load.py URL --cookie gp_session=… [--clients 3] [--seconds 60] [--every 3]

Печатает JSON: число запросов, медиана, p95, максимум (мс), ошибки — по каждому маршруту. Адрес — стенд
``tools/perf-stand.py`` (синтетические данные); на боевую панель — только с разрешения владельца.
"""

from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
import urllib.request

ROUTES = ("/api/projects", "/api/activity?w=%401", "/api/hint?w=%401")


def client(base: str, cookie: str, every: float, until: float, out: dict, lock: threading.Lock, offset: float):
    time.sleep(offset)
    while time.time() < until:
        t0 = time.time()
        for r in ROUTES:
            a = time.perf_counter()
            try:
                req = urllib.request.Request(base + r, headers={"Cookie": cookie, "Accept-Encoding": "gzip"})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    n, ok = len(resp.read()), True
            except Exception:
                n, ok = 0, False
            with lock:
                out.setdefault(r.split("?")[0], []).append(((time.perf_counter() - a) * 1000, n, ok))
        time.sleep(max(0.0, every - (time.time() - t0)))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("url")
    ap.add_argument("--cookie", required=True)
    ap.add_argument("--clients", type=int, default=3)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--every", type=float, default=3.0)
    a = ap.parse_args()
    out: dict = {}
    lock, until = threading.Lock(), time.time() + a.seconds
    ts = [
        threading.Thread(
            target=client,
            args=(a.url.rstrip("/"), a.cookie, a.every, until, out, lock, i * a.every / max(1, a.clients)),
        )
        for i in range(a.clients)
    ]
    [t.start() for t in ts]
    [t.join() for t in ts]
    res = {}
    for r, xs in out.items():
        ms = sorted(x[0] for x in xs)
        res[r] = {
            "n": len(xs),
            "ms_median": round(statistics.median(ms), 1),
            "ms_p95": round(ms[int(0.95 * (len(ms) - 1))], 1),
            "ms_max": round(ms[-1], 1),
            "bytes_median": int(statistics.median(x[1] for x in xs)),
            "errors": sum(1 for x in xs if not x[2]),
        }
    print(
        json.dumps(
            {
                "clients": a.clients,
                "seconds": a.seconds,
                "every_s": a.every,
                "routes": res,
                "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
