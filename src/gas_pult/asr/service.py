"""Служба распознавания речи ``gas-pult-asr`` (задача 46): T-one в памяти, unix-сокет, протокол — ``gas_pult.asr``.

    python -m gas_pult.asr.service [--socket …] [--model …/model.onnx] [--threads 2] [--streams 3] [--idle 1200]

Запускается из своего venv (``gas-pult asr install``: onnxruntime, numpy) юнитом systemd --user с потолком памяти.
Здесь — только стандартная библиотека: движок (``gas_pult.asr.tone``) грузится при старте, а в проверках подменяется.
Каждое соединение — свой поток; одновременно не больше ``--streams`` распознаваний, лишнему — ``busy``.
``--idle N`` — нет распознаваний N секунд (``ping`` не в счёт) — выход с кодом 0 и память свободна; следующий голос
поднимет службу снова (``asr.ensure_service``). Без ``--idle`` (0) — работает всегда, как раньше.
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import socketserver
import sys
import threading
import time
from pathlib import Path

from gas_pult import asr

IDLE = 30.0                     # тишина в соединении дольше — закрываем
MAX_AUDIO_S = 600               # одна запись — не длиннее 10 минут


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, path: Path, engine, streams: int = 3):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.unlink(missing_ok=True)                # сокет прошлого запуска
        self.engine, self.limit = engine, threading.BoundedSemaphore(streams)
        self.active, self.started, self.lock = 0, time.time(), threading.Lock()
        self.last = time.monotonic()                 # последнее распознавание (начало или конец) — для ``--idle``
        old = os.umask(0o077)                        # сокет — только владельцу
        try:
            super().__init__(str(path), Handler)
        finally:
            os.umask(old)


    def idle_for(self) -> float:
        """Сколько секунд нет ни одного распознавания (идёт — 0)."""
        with self.lock:
            return 0.0 if self.active else time.monotonic() - self.last


def watch_idle(srv: Server, idle: float, every: float = 5.0) -> threading.Thread:
    """Фоновый поток: простой дольше ``idle`` — ``srv.shutdown()``: ``serve_forever`` вернётся, сокет — за ``main``."""
    def run():
        while True:
            time.sleep(min(every, idle))
            if srv.idle_for() > idle:
                print(f"gas-pult-asr: простой {idle:.0f} с — выхожу, память свободна", file=sys.stderr, flush=True)
                srv.shutdown()
                return
    t = threading.Thread(target=run, daemon=True, name="asr-idle")
    t.start()
    return t


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        srv: Server = self.server
        sock: socket.socket = self.request
        sock.settimeout(IDLE)
        try:
            r = asr.recv(sock)
            if not r or r[0] != b"J":
                return
            op = r[1].get("op")
            if op == "ping":
                return asr.send_json(sock, {"ok": True, "engine": getattr(srv.engine, "name", "?"),
                                            "streams": srv.active, "uptime": round(time.time() - srv.started)})
            if op != "start":
                return asr.send_json(sock, {"error": "неизвестная команда"})
            if not srv.limit.acquire(blocking=False):
                return asr.send_json(sock, {"error": "служба распознавания занята", "code": "busy"})
            reply = None
            try:
                with srv.lock:
                    srv.active += 1
                    srv.last = time.monotonic()
                reply = self.stream(sock, r[1])
            except (OSError, ValueError):
                raise
            except Exception as e:                    # сбой движка — сказать клиенту, служба живёт дальше
                print(f"gas-pult-asr: сбой распознавания: {e!r}", file=sys.stderr, flush=True)
                reply = {"error": "сбой распознавания", "code": "asr_off"}
            finally:           # слот — ровно один раз и ДО ответа: клиент, получив итог, сразу открывает следующую
                with srv.lock:                  # запись и не должен получить «занята» (T684)
                    srv.active -= 1
                    srv.last = time.monotonic()
                srv.limit.release()
            if reply is not None:
                asr.send_json(sock, reply)
        except (OSError, ValueError):
            return                                    # клиент ушёл или прислал мусор — просто закрываем

    def stream(self, sock: socket.socket, start: dict) -> dict | None:
        """Ведёт запись; частичные итоги шлёт сам, а завершающий ответ (итог или ошибку) возвращает: его отправит
        handle после освобождения слота."""
        srv: Server = self.server
        rate, partials = int(start.get("rate") or 16000), start.get("partials", True) is not False
        try:
            st = srv.engine.stream(rate)
        except ValueError as e:
            return {"error": str(e)}
        asr.send_json(sock, {"ready": True})
        last, got, cap = "", 0, MAX_AUDIO_S * rate * 2
        while True:
            r = asr.recv(sock)
            if r is None:
                return                                    # клиент ушёл, не дожидаясь итога
            kind, msg = r
            if kind == b"A":
                got += len(msg)
                if got > cap:
                    return {"error": f"запись длиннее {MAX_AUDIO_S // 60} минут"}
                text = st.feed(msg)
                if partials and text is not None and text != last:
                    last = text
                    asr.send_json(sock, {"partial": text})
            elif msg.get("op") == "end":
                t0 = time.perf_counter()
                final = st.finish()
                return {"final": final, "lag_ms": round((time.perf_counter() - t0) * 1000)}
            elif msg.get("op") == "cancel":
                return


def main(argv: list[str] | None = None):
    p = argparse.ArgumentParser(prog="gas-pult-asr", description="служба распознавания речи gas-pult (T-one)")
    p.add_argument("--socket", type=Path, default=None, help="unix-сокет (по умолчанию <данные пульта>/asr/asr.sock)")
    p.add_argument("--model", type=Path, default=asr.home() / "model" / "model.onnx")
    p.add_argument("--threads", type=int, default=2, help="потоков onnxruntime на одно распознавание")
    p.add_argument("--streams", type=int, default=3, help="одновременных распознаваний")
    p.add_argument("--idle", type=float, default=0, help="с без распознаваний до выхода (0 — не выходить)")
    a = p.parse_args(argv)
    from gas_pult.asr import tone  # numpy и onnxruntime — только в venv службы

    t0 = time.perf_counter()
    engine = tone.Engine(a.model, threads=a.threads)
    path = a.socket or asr.socket_path()
    srv = Server(path, engine, a.streams)
    print(f"gas-pult-asr: T-one загружен за {time.perf_counter() - t0:.1f} с, сокет {path}", file=sys.stderr,
          flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))   # остановка службы — убрать сокет за собой
    if a.idle > 0:
        watch_idle(srv, a.idle)
    try:
        srv.serve_forever()
    finally:
        path.unlink(missing_ok=True)
        srv.server_close()


if __name__ == "__main__":
    main()
