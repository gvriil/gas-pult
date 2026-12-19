"""Служба ``gas-pult-asr-giga``: GigaAM-v4 E2E (ONNX, CPU) для пересчёта итога диктовки. Клиент — ``gas_pult.asr.giga``.

    python -m gas_pult.asr.giga_service [--socket …] [--threads 4] [--idle 120]

Запускается из venv службы (``gas-pult asr install --giga``: onnx-asr). Модель — в ``asr/hf`` (Hugging Face), без сети.
Поднимается по требованию, считает по одному запросу за раз, после ``--idle`` секунд простоя выходит: ~2 ГБ памяти
возвращаются системе. Протокол — кадры ``gas_pult.asr``.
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
from gas_pult.asr import giga

MODEL = "gigaam-v4-e2e-rnnt"
MAX_AUDIO_S = 600
IDLE_CONN = 30.0


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, path: Path, engine):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.unlink(missing_ok=True)
        self.engine, self.one = engine, threading.Lock()      # один пересчёт за раз: потоки onnxruntime заняты им
        self.active, self.last, self.lock = 0, time.monotonic(), threading.Lock()
        old = os.umask(0o077)
        try:
            super().__init__(str(path), Handler)
        finally:
            os.umask(old)

    def idle_for(self) -> float:
        with self.lock:
            return 0.0 if self.active else time.monotonic() - self.last


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        srv: Server = self.server
        sock: socket.socket = self.request
        sock.settimeout(IDLE_CONN)
        with srv.lock:
            srv.active += 1
        try:
            r = asr.recv(sock)
            if not r or r[0] != b"J" or r[1].get("op") != "recognize":
                return asr.send_json(sock, {"error": "неизвестная команда"})
            rate, pcm, cap = int(r[1].get("rate") or 16000), bytearray(), MAX_AUDIO_S * 32000
            while True:
                f = asr.recv(sock)
                if f is None:
                    return
                if f[0] == b"A":
                    pcm += f[1]
                    if len(pcm) > cap:
                        return asr.send_json(sock, {"error": "запись слишком длинная"})
                elif f[1].get("op") == "end":
                    break
            t0 = time.perf_counter()
            with srv.one:
                text = srv.engine.recognize(bytes(pcm), rate)
            asr.send_json(sock, {"final": text, "ms": round((time.perf_counter() - t0) * 1000)})
        except (OSError, ValueError):
            return
        except Exception as e:                       # сбой движка — клиент берёт текст T-one, служба живёт
            print(f"gas-pult-asr-giga: сбой: {e!r}", file=sys.stderr, flush=True)
            try:
                asr.send_json(sock, {"error": "сбой распознавания"})
            except OSError:
                pass
        finally:
            with srv.lock:
                srv.active -= 1
                srv.last = time.monotonic()


class Engine:
    """GigaAM-v4 E2E + голосовой детектор (длинная запись режется по паузам). numpy, onnx-asr — только в venv службы."""

    def __init__(self, threads: int = 4):
        import onnx_asr
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        self.model = onnx_asr.load_model(MODEL, sess_options=so)
        self.vad = onnx_asr.load_vad("silero", sess_options=so)
        self.vmodel = self.model.with_vad(self.vad)

    def recognize(self, pcm: bytes, rate: int = 16000) -> str:
        import numpy as np
        wave = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
        parts = [str(getattr(s, "text", s)).strip() for s in self.vmodel.recognize(wave, sample_rate=rate)]
        return " ".join(p for p in parts if p)


def watch_idle(srv: Server, idle: float, every: float = 5.0) -> threading.Thread:
    def run():
        while True:
            time.sleep(min(every, idle))
            if srv.idle_for() > idle:
                print(f"gas-pult-asr-giga: простой {idle:.0f} с — выхожу, память свободна", file=sys.stderr,
                      flush=True)
                srv.shutdown()
                return
    t = threading.Thread(target=run, daemon=True, name="giga-idle")
    t.start()
    return t


def main(argv: list[str] | None = None):
    p = argparse.ArgumentParser(prog="gas-pult-asr-giga")
    p.add_argument("--socket", type=Path, default=None)
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--idle", type=float, default=giga.IDLE)
    a = p.parse_args(argv)
    t0 = time.perf_counter()
    engine = Engine(a.threads)
    path = a.socket or giga.socket_path()
    srv = Server(path, engine)
    print(f"gas-pult-asr-giga: {MODEL} загружен за {time.perf_counter() - t0:.1f} с, сокет {path}", file=sys.stderr,
          flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if a.idle > 0:
        watch_idle(srv, a.idle)
    try:
        srv.serve_forever()
    finally:
        path.unlink(missing_ok=True)
        srv.server_close()


if __name__ == "__main__":
    main()
