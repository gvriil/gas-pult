"""Диктовка: человек сам выбирает, чем распознавать свою речь (владелец 19.12: «в любом пространстве человек должен
иметь возможность выбирать»). Выбор — у каждого свой (``prefs.stt``); ElevenLabs — только вне пространства и с ключом;
«Автоматически» ведёт себя как раньше."""

import pytest

from gas_pult import voice, webapp
from gas_pult.config import Config


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    monkeypatch.setattr(p, "voice_settings", lambda: {"stt": "local", "tts": "local"})
    monkeypatch.setattr(webapp.providers, "key_info", lambda: {})
    from gas_pult.asr import giga
    monkeypatch.setattr(giga, "installed", lambda: False)         # на этой машине GigaAM мог быть установлен
    return p


def ids(d, only_ok=False):
    return [e["id"] for e in d["engines"] if e["ok"] or not only_ok]


def test_engines_for_space_person_are_local_only(panel):
    d = panel.stt_engines(1, cloud=False)
    assert ids(d) == ["auto", "tone", "whisper"] and d["current"] == "auto"


def test_elevenlabs_listed_outside_space_but_needs_key(panel, monkeypatch):
    d = panel.stt_engines(1, cloud=True)
    el = next(e for e in d["engines"] if e["id"] == "elevenlabs")
    assert not el["ok"] and "ключ" in el["why"]
    monkeypatch.setattr(webapp.providers, "key_info", lambda: {"elevenlabs": True})
    assert next(e for e in panel.stt_engines(1, cloud=True)["engines"] if e["id"] == "elevenlabs")["ok"]


def test_choice_is_per_person_and_validated(panel):
    panel.set_stt_engine(1, "whisper", cloud=False)
    assert panel.stt_engines(1, cloud=False)["current"] == "whisper"
    assert panel.stt_engines(2, cloud=False)["current"] == "auto"            # у другого — своё
    assert panel.people.prefs(1)["stt"] == "whisper"
    with pytest.raises(ValueError):
        panel.people.set_prefs(1, stt="vosk")                                # неизвестный движок


def test_elevenlabs_choice_falls_back_inside_space(panel, monkeypatch):
    monkeypatch.setattr(webapp.providers, "key_info", lambda: {"elevenlabs": True})
    panel.people.set_prefs(1, stt="elevenlabs")
    assert panel.stt_engine(1, cloud=True) == "elevenlabs"
    assert panel.stt_engine(1, cloud=False) == "tone"                        # в пространстве голос наружу не уходит
    assert panel.stt_engines(1, cloud=False)["current"] == "auto"


def test_auto_keeps_old_rule_for_global_elevenlabs(panel, monkeypatch):
    monkeypatch.setattr(panel, "voice_settings", lambda: {"stt": "elevenlabs", "tts": "local"})
    assert panel.stt_engine(1, cloud=True) == "elevenlabs"                   # как раньше: общая настройка владельца
    panel.people.set_prefs(1, stt="tone")
    assert panel.stt_engine(1, cloud=True) == "tone"                         # явный выбор человека сильнее


def test_whisper_choice_skips_the_fast_service(panel, monkeypatch):
    seen = []
    monkeypatch.setattr(voice, "transcribe",
                        lambda path, model, timeout: seen.append(("whisper", model)) or "точный текст.")
    monkeypatch.setattr(voice.asr, "transcribe", lambda *a, **k: seen.append(("tone",)) or "быстрый текст")
    panel.set_stt_engine(1, "whisper", cloud=False)
    assert panel.stt(b"audio", "audio/webm", cloud=False, uid=1) == "точный текст."
    assert seen == [("whisper", panel.cfg.whisper_model)]                    # служба T-one не трогалась
    panel.people.set_prefs(1, stt="tone")
    assert panel.stt(b"audio", "audio/webm", cloud=False, uid=1) == "быстрый текст"


def test_live_stream_only_for_fast_choices(panel):
    assert panel.stt_live(1, cloud=False)                                    # по умолчанию — как раньше
    panel.set_stt_engine(1, "whisper", cloud=False)
    assert not panel.stt_live(1, cloud=False)                                # Whisper — файлом после «Стоп»
    panel.people.set_prefs(1, stt="tone")
    assert panel.stt_live(1, cloud=False)


# ---------- GigaAM-v4: итог после «Стоп» (asr/giga.py) ----------

def test_gigaam_row_appears_only_when_installed_and_auto_uses_it(panel, monkeypatch):
    from gas_pult.asr import giga
    monkeypatch.setattr(giga, "installed", lambda: False)
    assert "gigaam" not in ids(panel.stt_engines(1, cloud=False))
    assert panel.stt_engine(1, cloud=False) == "tone"                        # не установлен — как раньше
    monkeypatch.setattr(giga, "installed", lambda: True)
    assert ids(panel.stt_engines(1, cloud=False)) == ["auto", "gigaam", "tone", "whisper"]
    assert panel.stt_engine(1, cloud=False) == "gigaam"                      # «Автоматически» = рекомендуемый
    panel.people.set_prefs(1, stt="tone")
    assert panel.stt_engine(1, cloud=False) == "tone"                        # «Быстрый» — без пересчёта


def test_refine_uses_gigaam_or_returns_none_for_fallback(panel, monkeypatch):
    from gas_pult.asr import giga
    monkeypatch.setattr(giga, "installed", lambda: True)
    calls = []
    monkeypatch.setattr(giga, "recognize", lambda pcm, rate=16000, deadline=None, data=None:
                        calls.append(len(pcm)) or "Привет, мир.")
    assert panel.stt_refine(b"\0\0" * 16000, 1, cloud=False) == "Привет, мир." and calls == [32000]
    panel.people.set_prefs(1, stt="whisper")
    assert panel.stt_refine(b"\0\0" * 16000, 1, cloud=False) is None         # выбрал другой движок — пересчёта нет

    def late(*a, **k):
        raise webapp.asr.Unavailable("GigaAM не успел")
    monkeypatch.setattr(giga, "recognize", late)
    panel.people.set_prefs(1, stt="gigaam")
    assert panel.stt_refine(b"\0\0" * 16000, 1, cloud=False) is None         # не успел — пульт отдаст текст T-one
    assert panel.stt_refine(b"", 1, cloud=False) is None


def test_file_route_falls_back_to_fast_text_when_gigaam_is_late(panel, monkeypatch, tmp_path):
    from gas_pult.asr import giga
    monkeypatch.setattr(giga, "installed", lambda: True)
    monkeypatch.setattr(webapp.asr, "decode", lambda *a, **k: b"\0\0" * 16000)

    def late(*a, **k):
        raise webapp.asr.Unavailable("GigaAM не успел")
    monkeypatch.setattr(giga, "recognize", late)
    monkeypatch.setattr(voice.asr, "transcribe", lambda *a, **k: "быстрый текст")
    assert panel.stt(b"audio", "audio/webm", cloud=False, uid=1) == "быстрый текст"
    monkeypatch.setattr(giga, "recognize", lambda *a, **k: "Точный текст.")
    assert panel.stt(b"audio", "audio/webm", cloud=False, uid=1) == "Точный текст."
