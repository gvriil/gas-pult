"""GigaAM-v4: пересчёт итога диктовки после «Стоп» (задача T234+, владелец 19.12: «да, ставь GigaAM-v4 для пересчёта
после «стоп»»). Только стандартная библиотека: клиент отдельной службы ``gas-pult-asr-giga``.

Живые подсказки по-прежнему даёт T-one (``gas_pult.asr``). Итог с заглавными буквами, знаками и названиями латиницей
считает GigaAM-v4 E2E (ONNX, CPU, ~2 ГБ памяти). Служба поднимается по требованию и выходит после простоя
(``--idle``): память свободна, пока никто не диктует. Не успела за срок (``deadline``) или недоступна — ``Unavailable``,
и пульт отдаёт текст T-one: человек не ждёт.

Протокол — те же кадры, что у T-one (``asr.send``/``asr.recv``): ``{"op": "recognize", "rate": 16000}``, затем кадры
``A`` с PCM 16 бит и ``{"op": "end"}`` → ``{"final": "…", "ms": …}`` или ``{"error": "…"}``.
"""

from __future__ import annotations

import re
import socket
import subprocess
import time
from pathlib import Path

from gas_pult import asr

UNIT = "gas-pult-asr-giga.service"
IDLE = 120                                  # с без распознаваний — служба выходит, память свободна
MIN_DEADLINE, PER_SECOND, MAX_DEADLINE = 4.0, 0.25, 25.0   # срок: 4 с + 0,25 с на секунду записи, не больше 25 с
FALLBACK_NOTE = "GigaAM не успел — текст быстрого распознавания"


def home(data: Path | None = None) -> Path:
    return asr.home(data)


def socket_path(data: Path | None = None) -> Path:
    return home(data) / "giga.sock"


def unit_file() -> Path:
    return Path.home() / ".config/systemd/user" / UNIT


def installed() -> bool:
    """Юнит службы установлен (``gas-pult asr install --giga``) — иначе GigaAM не предлагаем и не ждём."""
    return unit_file().exists()


def deadline_for(seconds: float) -> float:
    """Сколько ждать пересчёт записи длиной ``seconds`` с: человек не должен ждать дольше (нет — текст T-one)."""
    return min(MAX_DEADLINE, MIN_DEADLINE + PER_SECOND * max(0.0, seconds))


def _start() -> None:
    subprocess.run(["systemctl", "--user", "start", "--no-block", UNIT], capture_output=True, timeout=10)


def warm(data: Path | None = None) -> bool:
    """Начали запись — поднять службу заранее: модель грузится ~9 с, пока человек говорит. Не ждём. → запущена ли."""
    if not installed():
        return False
    if asr.alive(socket_path(data)):
        return True
    try:
        _start()
    except (OSError, subprocess.SubprocessError):
        return False
    return True


# Одиночные английские междометия, которые модель иногда вписывает в паузы и фон («Yeah.», «Uh», «Oh right»).
_NOISE = re.compile(
    r"(?:(?<=^)|(?<=[\s.,!?…—«»\"]))(?:Yeah|Yes|Uh|Um|Oh(?:\s+right)?|Ah|Hmm+|Mm+|Okay|OK)\b[.,!?…]*\s*", re.I)


def clean(text: str) -> str:
    """Убрать вписанные в русскую речь английские междометия. Английский текст (латиницы больше, чем кириллицы) не
    трогаем: человек мог диктовать по-английски."""
    cyr, lat = len(re.findall(r"[а-яё]", text, re.I)), len(re.findall(r"[a-z]", text, re.I))
    if lat >= cyr:
        return text.strip()
    out = _NOISE.sub("", text)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([.,!?…])", r"\1", out)
    return out.strip()


def recognize(pcm: bytes, rate: int = 16000, deadline: float | None = None, data: Path | None = None) -> str:
    """Запись целиком → текст GigaAM. Не успели за ``deadline`` с, службы нет или она упала — ``Unavailable``."""
    if not installed():
        raise asr.Unavailable("GigaAM не установлен")
    seconds = len(pcm) / 2 / rate
    deadline = deadline_for(seconds) if deadline is None else deadline
    t_end = time.monotonic() + deadline
    path = socket_path(data)
    if not asr.alive(path):
        try:
            _start()
        except (OSError, subprocess.SubprocessError):
            raise asr.Unavailable("GigaAM не запустился") from None
        while not asr.alive(path):
            if time.monotonic() >= t_end:
                raise asr.Unavailable("GigaAM не успел загрузиться")
            time.sleep(0.2)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(max(0.5, t_end - time.monotonic()))
        sock.connect(str(path))
        asr.send_json(sock, {"op": "recognize", "rate": rate})
        for i in range(0, len(pcm), asr.CHUNK):
            asr.send(sock, b"A", pcm[i:i + asr.CHUNK])
        asr.send_json(sock, {"op": "end"})
        while True:
            sock.settimeout(max(0.2, t_end - time.monotonic()))
            r = asr.recv(sock)
            if r is None:
                raise asr.Unavailable("GigaAM закрыл соединение")
            if r[0] == b"J" and "error" in r[1]:
                raise asr.Unavailable(str(r[1]["error"]))
            if r[0] == b"J" and "final" in r[1]:
                return clean(str(r[1]["final"]))
            if time.monotonic() >= t_end:
                raise asr.Unavailable("GigaAM не успел")
    except (OSError, ValueError) as e:
        raise asr.Unavailable(f"GigaAM: {e}") from None
    finally:
        sock.close()
