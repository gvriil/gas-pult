"""GigaAM-v4: пересчёт итога диктовки после «Стоп». Служба — на заглушке движка (без модели и сети): протокол, срок,
запасной путь, выход по простою, фильтр английских междометий."""

import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest

from gas_pult import asr
from gas_pult.asr import giga, giga_service


class Stub:
    def __init__(self, text="Привет, мир.", delay=0.0):
        self.text, self.delay, self.got = text, delay, None

    def recognize(self, pcm, rate=16000):
        self.got = (len(pcm), rate)
        time.sleep(self.delay)
        return self.text


@pytest.fixture
def short_dir():
    """Сокет AF_UNIX — путь ≤ 104 знаков (macOS): tmp_path длиннее, берём /tmp."""
    d = Path(tempfile.mkdtemp(prefix="g", dir="/tmp"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def svc(short_dir, monkeypatch):
    sock = short_dir / "giga.sock"
    monkeypatch.setattr(giga, "installed", lambda: True)
    monkeypatch.setattr(giga, "socket_path", lambda data=None: sock)
    made = []

    def run(engine):
        srv = giga_service.Server(sock, engine)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        made.append(srv)
        return srv
    yield run
    for s in made:
        s.shutdown()
        s.server_close()


def test_recognize_roundtrip(svc):
    eng = Stub("Мне очень важно, чтобы бот работал.")
    svc(eng)
    assert giga.recognize(b"\0\0" * 16000, 16000, deadline=5) == "Мне очень важно, чтобы бот работал."
    assert eng.got == (32000, 16000)


def test_deadline_falls_back(svc):
    svc(Stub(delay=1.5))
    t0 = time.monotonic()
    with pytest.raises(asr.Unavailable):
        giga.recognize(b"\0\0" * 1600, 16000, deadline=0.4)                  # не успел — пульт берёт текст T-one
    assert time.monotonic() - t0 < 1.2                                        # человек не ждёт дольше срока


def test_engine_error_is_unavailable(svc):
    class Boom:
        def recognize(self, pcm, rate=16000):
            raise RuntimeError("модель упала")
    svc(Boom())
    with pytest.raises(asr.Unavailable):
        giga.recognize(b"\0\0" * 1600, 16000, deadline=3)


def test_not_installed_is_unavailable(monkeypatch):
    monkeypatch.setattr(giga, "installed", lambda: False)
    with pytest.raises(asr.Unavailable):
        giga.recognize(b"\0\0", 16000)
    assert giga.warm() is False


def test_deadline_grows_with_recording_but_is_capped():
    assert giga.deadline_for(0) == giga.MIN_DEADLINE
    assert giga.deadline_for(30) == pytest.approx(4 + 7.5)
    assert giga.deadline_for(3600) == giga.MAX_DEADLINE


def test_idle_service_exits(short_dir):
    srv = giga_service.Server(short_dir / "g.sock", Stub())
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    giga_service.watch_idle(srv, 0.2, every=0.05)
    t.join(3)
    assert not t.is_alive()                                                   # вышел сам — память свободна
    srv.server_close()


def test_busy_connection_keeps_service_alive(short_dir):
    srv = giga_service.Server(short_dir / "g.sock", Stub(delay=0.6))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = socket.socket(socket.AF_UNIX)
    c.connect(str(short_dir / "g.sock"))
    asr.send_json(c, {"op": "recognize", "rate": 16000})
    asr.send(c, b"A", b"\0\0" * 100)
    asr.send_json(c, {"op": "end"})
    time.sleep(0.2)
    assert srv.idle_for() == 0.0                                              # идёт распознавание — не простой
    assert asr.recv(c)[1]["final"] == "Привет, мир."
    c.close()
    srv.shutdown()
    srv.server_close()


@pytest.mark.parametrize("raw,want", [
    ("Он всё время просит продолжить, в итоге Yeah. Ну, мы продолжаем.",
     "Он всё время просит продолжить, в итоге Ну, мы продолжаем."),
    ("Это сработает. Oh right. Вау, эффект, конечно.", "Это сработает. Вау, эффект, конечно."),
    ("Yeah. Хорошо, поехали.", "Хорошо, поехали."),
    ("Хорошо, Uh поехали", "Хорошо, поехали"),
    ("Подписки Google, OpenAI и Anthropic.", "Подписки Google, OpenAI и Anthropic."),     # названия остаются
    ("Yeah, that works. Okay.", "Yeah, that works. Okay."),  # английская диктовка — как есть
])
def test_clean_removes_stray_english_fillers(raw, want):
    assert giga.clean(raw) == want
