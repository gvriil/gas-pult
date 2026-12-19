#!/usr/bin/env python3
"""Замеры скорости Лагоды (пакет «Скорость», T165): повторяемо до и после правок. Только стандартная библиотека и,
для ``browser``, Playwright из окружения разработки.

  perf-baseline.py caddy [--hours 24] [--dir ~/.local/share/caddy-logs]   # бой: время ответа и размер по маршрутам
  perf-baseline.py host [--pid N]                                          # CPU, память, диск, потоки процесса панели
  perf-baseline.py browser URL [--cookie k=v] [--idle 60] [--soak 0]       # браузер: загрузка, долгие задачи, опрос
  perf-baseline.py slow URL --cookie k=v [--path P --delay 1500]           # держит ли медленный маршрут загрузку

Каждая команда печатает JSON. ``caddy`` читает журнал запросов Caddy (подпись и куки в нём вырезаны) и ничего не шлёт
на сервер. ``browser`` открывает адрес в чистом профиле Chromium: холодный запуск, повторный запуск (из кэша), покой в
видимой и в скрытой вкладке; адрес боевой панели — только с разрешения владельца (нужен вход), по умолчанию — свой
стенд из ``tools/perf-stand.py`` на синтетических данных.
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import os
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

ID = re.compile(r"[0-9a-f]{8,}|\d{3,}")


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(p / 100 * (len(xs) - 1)))] if xs else 0.0


def route(uri: str) -> str:
    path = urlsplit(uri).path
    return ID.sub("<id>", path)


def caddy(a) -> dict:
    since = time.time() - a.hours * 3600
    files = sorted(glob.glob(os.path.expanduser(a.dir) + "/pult-access*"))
    dur, size, hits, status, per_min = defaultdict(list), defaultdict(list), Counter(), Counter(), Counter()
    first = last = None
    for f in files:
        op = gzip.open if f.endswith(".gz") else open
        try:
            fh = op(f, "rt", errors="ignore")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                t = d.get("ts", 0)
                if t < since or d.get("msg") != "handled request":
                    continue
                r = d["request"]
                if r.get("method") not in ("GET", "POST"):
                    continue
                key = f"{r['method']} {route(r['uri'])}"
                dur[key].append(float(d.get("duration", 0)) * 1000)
                size[key].append(int(d.get("size", 0)))
                hits[key] += 1
                status[str(d.get("status"))] += 1
                per_min[int(t // 60)] += 1
                first, last = min(first or t, t), max(last or t, t)
    span_min = max(1.0, ((last or 0) - (first or 0)) / 60)
    rows = [
        {
            "route": k,
            "n": hits[k],
            "per_min": round(hits[k] / span_min, 2),
            "ms_median": round(statistics.median(dur[k]), 1),
            "ms_p95": round(pct(dur[k], 95), 1),
            "bytes_median": int(statistics.median(size[k])),
            "bytes_p95": int(pct(size[k], 95)),
            "bytes_total": sum(size[k]),
        }
        for k in hits
    ]
    rows.sort(key=lambda r: -r["n"])
    busy = list(per_min.values())
    return {
        "what": "Caddy: запросы к панели (бой)",
        "hours": a.hours,
        "files": len(files),
        "window_min": round(span_min),
        "requests": sum(hits.values()),
        "status": dict(status),
        "per_min_median": statistics.median(busy) if busy else 0,
        "per_min_p95": pct(busy, 95),
        "bytes_total": sum(r["bytes_total"] for r in rows),
        "routes": rows[: a.top],
    }


def host(a) -> dict:
    def kv(path):
        try:
            return dict(x.split(":", 1) for x in Path(path).read_text().splitlines() if ":" in x)
        except OSError:
            return {}

    mem = {k: int(v.split()[0]) for k, v in kv("/proc/meminfo").items()}
    pid = a.pid or next(
        (
            int(p)
            for p in os.listdir("/proc")
            if p.isdigit()
            and b"gas_pult" in Path(f"/proc/{p}/cmdline").read_bytes()
            and b"webapp" in Path(f"/proc/{p}/cmdline").read_bytes()
        ),
        0,
    )
    st = kv(f"/proc/{pid}/status") if pid else {}
    clk = os.sysconf("SC_CLK_TCK")

    def cpu_s():
        try:
            f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            return (int(f[11]) + int(f[12])) / clk
        except (OSError, IndexError):
            return 0.0

    c0, t0 = cpu_s(), time.time()
    time.sleep(a.sample)
    cpu_pct = round((cpu_s() - c0) / (time.time() - t0) * 100, 2)
    io = (
        {k: int(v) for k, v in (x.split(": ") for x in Path(f"/proc/{pid}/io").read_text().splitlines())}
        if pid and os.access(f"/proc/{pid}/io", os.R_OK)
        else {}
    )
    return {
        "what": "сервер",
        "pid": pid,
        "load1": os.getloadavg()[0],
        "cpus": os.cpu_count(),
        "mem_total_mb": mem.get("MemTotal", 0) // 1024,
        "mem_available_mb": mem.get("MemAvailable", 0) // 1024,
        "swap_used_mb": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) // 1024,
        "proc_rss_mb": int(st.get("VmRSS", "0 kB").split()[0]) // 1024,
        "proc_threads": int(st.get("Threads", 0)),
        "proc_cpu_pct_over_sample": cpu_pct,
        "sample_s": a.sample,
        "proc_fds": len(os.listdir(f"/proc/{pid}/fd")) if pid and os.access(f"/proc/{pid}/fd", os.R_OK) else None,
        "proc_io": io,
        "disk_free_gb": round(os.statvfs("/").f_bavail * os.statvfs("/").f_frsize / 1e9, 1),
    }


INIT = """
window.__perf = { long: [], lcp: 0, cls: 0, inp: [], req: [] };
new PerformanceObserver((l) => l.getEntries().forEach((e) =>
  window.__perf.long.push([Math.round(e.startTime), Math.round(e.duration)])))
  .observe({ type: 'longtask', buffered: true });
new PerformanceObserver((l) => l.getEntries().forEach((e) => (window.__perf.lcp = Math.round(e.startTime))))
  .observe({ type: 'largest-contentful-paint', buffered: true });
new PerformanceObserver((l) => l.getEntries().forEach((e) => { if (!e.hadRecentInput) window.__perf.cls += e.value; }))
  .observe({ type: 'layout-shift', buffered: true });
new PerformanceObserver((l) => l.getEntries().forEach((e) => window.__perf.inp.push(Math.round(e.duration))))
  .observe({ type: 'event', durationThreshold: 16, buffered: true });
"""

STATS = """() => {
  const nav = performance.getEntriesByType('navigation')[0] || {};
  const res = performance.getEntriesByType('resource');
  const js = res.filter((r) => /\\.js(\\?|$)/.test(r.name)), css = res.filter((r) => /\\.css(\\?|$)/.test(r.name));
  const heap = performance.memory ? performance.memory.usedJSHeapSize : 0;
  return { dcl: Math.round(nav.domContentLoadedEventEnd || 0), load: Math.round(nav.loadEventEnd || 0),
    ttfb: Math.round(nav.responseStart || 0), html_transfer: nav.transferSize || 0, html_decoded: nav.decodedBodySize || 0,
    html_encoded: nav.encodedBodySize || 0, dom_nodes: document.getElementsByTagName('*').length,
    resources: res.length, js_files: js.length, js_transfer: js.reduce((s, r) => s + r.transferSize, 0),
    js_decoded: js.reduce((s, r) => s + r.decodedBodySize, 0), css_transfer: css.reduce((s, r) => s + r.transferSize, 0),
    api_calls: res.filter((r) => r.name.includes('/api/')).length,
    heap_mb: Math.round(heap / 1048576 * 10) / 10, listeners: window.__listeners || null,
    perf: window.__perf, intervals: window.__intervals || null };
}"""

TIMERS = """
(() => { const si = window.setInterval; window.__intervals = { created: 0, active: new Map(), fired: 0 };
  window.setInterval = function (fn, ms, ...a) { const id = si.call(window, function () { window.__intervals.fired++; return fn.apply(this, arguments); }, ms, ...a);
    window.__intervals.created++; window.__intervals.active.set(id, ms); return id; };
  const ci = window.clearInterval; window.clearInterval = function (id) { window.__intervals.active.delete(id); return ci.call(window, id); };
  const snap = () => ({ ...window.__intervals, active: [...window.__intervals.active.values()] });
  window.__timerSnap = snap; })();
"""


def browser(a) -> dict:
    from playwright.sync_api import sync_playwright

    out: dict = {"what": "браузер", "url": a.url, "viewport": a.viewport, "idle_s": a.idle, "cpu_slowdown": a.cpu}
    w, h = (int(x) for x in a.viewport.split("x"))
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--enable-precise-memory-info", "--disable-dev-shm-usage"])
        ctx = br.new_context(viewport={"width": w, "height": h}, has_touch=w < 700)
        if a.cookie:
            k, v = a.cookie.split("=", 1)
            host = urlsplit(a.url).hostname
            ctx.add_cookies([{"name": k, "value": v, "domain": host, "path": "/"}])
        reqs: list[tuple[float, str, int, str]] = []
        for label in ("cold", "warm"):
            pg = ctx.new_page()
            if a.cpu > 1:                                   # слабый телефон: процессор в N раз медленнее
                ctx.new_cdp_session(pg).send("Emulation.setCPUThrottlingRate", {"rate": a.cpu})
            pg.add_init_script(INIT)
            pg.add_init_script(TIMERS)
            t0 = time.time()
            reqs.clear()
            pg.on(
                "response",
                lambda r, t0=t0: reqs.append(
                    (
                        round(time.time() - t0, 2),
                        urlsplit(r.url).path,
                        int(r.headers.get("content-length", 0) or 0),
                        r.request.method,
                    )
                ),
            )
            pg.goto(a.url, wait_until="load")
            pg.wait_for_timeout(a.settle * 1000)
            s = pg.evaluate(STATS)
            s["intervals"] = pg.evaluate("() => window.__timerSnap ? window.__timerSnap() : null")
            s["requests_until_settled"] = len(reqs)
            s["api_requests_until_settled"] = len([r for r in reqs if r[1].startswith("/api/")])
            lt = s["perf"]["long"]
            s["long_tasks_n"], s["long_tasks_ms_total"] = len(lt), sum(d for _, d in lt)
            s["long_task_max_ms"] = max((d for _, d in lt), default=0)
            out[label] = {k: v for k, v in s.items() if k != "perf"} | {
                "lcp": s["perf"]["lcp"],
                "cls": round(s["perf"]["cls"], 3),
            }
            if label == "warm":
                page = pg
            else:
                pg.close()
        # покой: видимая и скрытая вкладка
        for mode in ("visible", "hidden"):
            reqs.clear()
            t0 = time.time()
            if mode == "hidden":
                page.evaluate("""() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
                    Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'hidden'});
                    document.dispatchEvent(new Event('visibilitychange')); }""")
            page.wait_for_timeout(a.idle * 1000)
            api = [r for r in reqs if r[1].startswith("/api/")]
            c = Counter(r[1] for r in api)
            before = out.setdefault("idle", {})
            before[mode] = {
                "seconds": a.idle,
                "api_requests": len(api),
                "per_min": round(len(api) / (a.idle / 60), 1),
                "bytes": sum(r[2] for r in api),
                "by_route": dict(c.most_common(8)),
                "timers_fired": page.evaluate("() => window.__intervals ? window.__intervals.fired : null"),
            }
        if a.soak:
            beats = []
            for _ in range(a.soak):
                page.wait_for_timeout(60_000)
                beats.append(
                    page.evaluate(
                        "() => ({ heap: performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576 * 10) / 10 : 0, "
                        "nodes: document.getElementsByTagName('*').length })"
                    )
                )
            out["soak"] = {
                "minutes": a.soak,
                "samples": beats,
                "heap_growth_mb": round(beats[-1]["heap"] - beats[0]["heap"], 1) if beats else 0,
            }
        br.close()
    return out


def delay_proxy(target: str, path: str, delay_ms: int):
    """Прокси к ``target``: ответ на ``path`` задерживается на ``delay_ms``. Задержка внутри Playwright остановила бы весь
    браузер, поэтому она — в отдельном процессе-прокси."""
    import threading
    import urllib.error
    import urllib.request
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.split("?")[0] == path:
                time.sleep(delay_ms / 1000)
            req = urllib.request.Request(
                target.rstrip("/") + self.path, headers={k: v for k, v in self.headers.items() if k.lower() != "host"}
            )
            try:
                r = urllib.request.urlopen(req, timeout=60)
            except urllib.error.HTTPError as e:
                r = e
            body = r.read()
            self.send_response(r.status if hasattr(r, "status") else r.code)
            for k, v in r.headers.items():
                if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def slow(a) -> dict:
    """Медленная интеграция не должна держать загрузку: маршрут ``--path`` отвечает с задержкой ``--delay`` мс,
    меряем, когда появился главный экран (холодный запуск, чистый профиль)."""
    from playwright.sync_api import sync_playwright

    out: dict = {"what": "медленная интеграция", "url": a.url, "path": a.path, "delay_ms": a.delay, "runs": []}
    with sync_playwright() as p:
        br = p.chromium.launch()
        for delay in (0, a.delay):
            srv = delay_proxy(a.url, a.path, delay)
            url = f"http://127.0.0.1:{srv.server_address[1]}/"
            ctx = br.new_context(viewport={"width": 390, "height": 844})
            if a.cookie:
                k, v = a.cookie.split("=", 1)
                ctx.add_cookies([{"name": k, "value": v, "domain": "127.0.0.1", "path": "/"}])
            pg = ctx.new_page()
            t0 = time.time()
            pg.goto(url, wait_until="commit")
            pg.wait_for_function(
                "() => { const h = document.getElementById('home'); return h && !h.hidden "
                "&& document.querySelectorAll('#sessionsView .card, #projectsView .card').length > 0; }",
                timeout=30000,
            )
            out["runs"].append({"delay_ms": delay, "home_visible_ms": round((time.time() - t0) * 1000)})
            ctx.close()
            srv.shutdown()
        br.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("caddy")
    c.add_argument("--hours", type=float, default=24)
    c.add_argument("--dir", default="~/.local/share/caddy-logs")
    c.add_argument("--top", type=int, default=25)
    h = sub.add_parser("host")
    h.add_argument("--pid", type=int, default=0)
    h.add_argument("--sample", type=float, default=5)
    b = sub.add_parser("browser")
    b.add_argument("url")
    b.add_argument("--cookie", default="")
    b.add_argument("--viewport", default="390x844")
    b.add_argument("--idle", type=int, default=60)
    b.add_argument("--settle", type=int, default=6)
    b.add_argument("--soak", type=int, default=0, help="минут наблюдения за ростом памяти")
    b.add_argument("--cpu", type=float, default=1, help="замедление процессора в N раз (телефон ≈ 4)")
    sl = sub.add_parser("slow")
    sl.add_argument("url")
    sl.add_argument("--cookie", default="")
    sl.add_argument("--path", default="/api/setup/status")
    sl.add_argument("--delay", type=int, default=1500)
    a = ap.parse_args()
    res = {"caddy": caddy, "host": host, "browser": browser, "slow": slow}[a.cmd](a)
    res["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    json.dump(res, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
