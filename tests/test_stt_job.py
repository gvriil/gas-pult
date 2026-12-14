"""GAS-34 (владелец 18.11: «надо не потерять запись… долгую запись»): запись сначала на сервер, распознавание — в
фоне без лимита 90 с; не вышло — файл остаётся, «Повторить» берёт его с сервера; чужой не видит. P0 14.12: текст —
на диске (переживает перезапуск), запись после распознавания хранится по сроку и квоте, а не удаляется сразу."""

import time

import pytest

from gas_pult import voice, webapp
from gas_pult.config import Config


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    monkeypatch.setattr(p, "voice_settings", lambda: {"stt": "local", "tts": "local"})
    return p


def wait(p, jid, uid=1):
    for _ in range(100):
        r = p.stt_job_get(jid, uid)
        if r["state"] != "work":
            return r
        time.sleep(0.05)
    raise AssertionError("задание не закончилось")


def test_fail_keeps_record_and_retry_recognises(panel, monkeypatch):
    calls = []

    def flaky(path, model, timeout, data):
        calls.append(timeout)
        if len(calls) == 1:
            raise RuntimeError("служба распознавания: Broken pipe")
        return "длинная запись разговора"
    monkeypatch.setattr(voice, "transcribe_any", flaky)
    jid = panel.stt_job(b"webm-audio", "audio/webm", 1)["job"]
    r = wait(panel, jid)
    assert r["state"] == "fail" and r["kept"] and "Broken pipe" in r["error"]
    assert len(list((panel.cfg.data / "voice-keep").iterdir())) == 1          # запись на сервере, не потеряна
    assert calls[0] == webapp.STT_JOB_TIMEOUT                                # без лимита 90 с
    with pytest.raises(LookupError):
        panel.stt_job_get(jid, 2)                                            # чужой не видит
    panel.stt_retry(jid, 1)
    r = wait(panel, jid)
    assert r["state"] == "done" and r["text"] == "длинная запись разговора"
    assert len(list((panel.cfg.data / "voice-keep").iterdir())) == 1          # запись цела ещё voice_keep_days дней
    with pytest.raises(LookupError):
        panel.stt_retry(jid, 1)


def test_old_kept_records_are_removed(panel, monkeypatch):
    monkeypatch.setattr(voice, "transcribe_any", lambda *a: "текст")
    d = panel._keep_dir()
    old = d / "old.webm"
    old.write_bytes(b"x")
    t = time.time() - (webapp.STT_KEEP_DAYS + 1) * 86400
    import os
    os.utime(old, (t, t))
    wait(panel, panel.stt_job(b"a", "audio/webm", 1)["job"])
    assert not old.exists()


def test_empty_record_rejected(panel):
    with pytest.raises(ValueError):
        panel.stt_job(b"", "audio/webm", 1)


def test_transcript_survives_restart(panel, monkeypatch):
    """14.12: 31 тысяча знаков жили только в памяти и пропали при перезапуске веб-службы."""
    monkeypatch.setattr(voice, "transcribe_any", lambda *a: "длинный разговор " * 2000)
    jid = panel.stt_job(b"a", "audio/webm", 1)["job"]
    wait(panel, jid)
    again = webapp.Panel(Config(token="1:T", owners=[1]))                      # служба перезапущена
    r = again.stt_job_get(jid, 1)
    assert r["state"] == "done" and r["text"].startswith("длинный разговор")
    assert again.voice_recent(1)[0]["id"] == jid and again.voice_recent(1)[0]["audio"] is True
    assert again.voice_recent(2) == []                                          # чужое не показываем
    with pytest.raises(LookupError):
        again.stt_job_get(jid, 2)
    with pytest.raises(LookupError):
        again.stt_job_get("../../etc", 1)


def test_interrupted_job_restarts_after_service_restart(panel, monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(voice, "transcribe_any", lambda *a: gate.wait(5) and "")
    jid = panel.stt_job(b"a", "audio/webm", 1)["job"]
    monkeypatch.setattr(voice, "transcribe_any", lambda *a: "распозналось со второго раза")
    again = webapp.Panel(Config(token="1:T", owners=[1]))
    monkeypatch.setattr(again, "voice_settings", lambda: {"stt": "local", "tts": "local"})
    assert wait(again, jid)["text"] == "распозналось со второго раза"
    gate.set()


def test_recording_quota_drops_oldest_done_only(tmp_path, monkeypatch):
    import os
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    p = webapp.Panel(Config(token="1:T", owners=[1], voice_keep_mb=1))
    d = p._keep_dir()
    for i, (jid, state) in enumerate((("a" * 16, "done"), ("b" * 16, "fail"), ("c" * 16, "done"))):
        f = d / f"{jid}.webm"
        f.write_bytes(b"x" * 400_000)
        t = time.time() - 1000 + i
        os.utime(f, (t, t))
        p.stt_jobs[jid] = {"state": state, "uid": 1, "at": t, "file": f.name, "text": "т"}
        p._job_save(jid)
    p.voice_prune()
    assert sorted(f.name[0] for f in d.iterdir()) == ["b", "c"]     # нераспознанную по размеру не трогаем
