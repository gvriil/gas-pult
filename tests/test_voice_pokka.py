"""Голос Kyutai 3973 (Pokka, GAS-133): карточка, выбор, язык по фразам, честный отказ вместо подмены, установка."""

import hashlib

import pytest

from gas_pult import bot, providers, speech, voice, webapp
from gas_pult.config import Config
from gas_pult.voice import catalog, service
from gas_pult.voice.text import by_language

VID = "pokka-3973"


@pytest.fixture
def said(monkeypatch, tmp_path):
    """Установлены Piper «Ирина», Silero и Pokka; синтез подменён."""
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(catalog, "has", lambda m: True)
    monkeypatch.setattr(catalog, "piper_model", lambda n: tmp_path / f"{n}.onnx")
    monkeypatch.setattr(catalog, "silero_model", lambda: tmp_path / "silero.pt")
    for f in ("irina.onnx", "silero.pt"):
        (tmp_path / f).write_bytes(b"x")
    ready(True)
    calls = []

    def synth(v, text, out, timeout=300):
        calls.append((v, text))
        out.write_bytes(v.encode())
    monkeypatch.setattr(voice, "synth", synth)
    return calls


def ready(on: bool):
    f = catalog.pokka_dir() / ".ready"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(catalog.POKKA_REV if on else "другая версия")


def panel(chosen: str, own: bool = True) -> webapp.Panel:
    p = webapp.Panel(Config(token="1:T", owners=[1], personal_voices=own))
    p.pult.set_state(voice=chosen)
    return p


def test_card_choose_and_back(said):
    p = panel("xenia")
    d = p.voice_cards(owner=True)
    card = d["cards"][-1]
    assert d["current"] == "xenia"                                  # установка выбор не меняет
    assert (card["id"], card["name"], card["kind"]) == (VID, "Kyutai 3973", "Женский · RU / EN · Локально")
    assert card["ok"] and not card["demo"] and [c["id"] for c in d["cards"]].count(VID) == 1
    p.voice_preview(VID, owner=True)
    assert p.pult.state()["voice"] == "xenia"                       # «Послушать» выбор не меняет
    assert said == [(VID, catalog.PREVIEW_TWO)] and (p.cfg.data / "voice-preview" / f"{VID}-ru-en.mp3").exists()
    p.choose_voice(VID)
    assert p.voice_cards(owner=True)["current"] == VID
    assert p.tts_text("Встреча в Google Meet в 15:30.", personal=True) == VID.encode()
    p.choose_voice("xenia")
    assert p.tts_text("Встреча в Google Meet в 15:30.", personal=True) == b"xenia"
    assert "Google Meet" in said[-2][1] and "гугл" in said[-1][1]   # прежнему голосу — прежняя обработка


def test_after_elevenlabs_text_stays_on_server(said, monkeypatch):
    p = panel("xenia")
    providers.save_key("elevenlabs", "k" * 24)
    monkeypatch.setattr(providers, "el_voices", lambda key: [{"id": "e1", "name": "Rachel"}])
    monkeypatch.setattr(providers, "el_tts", lambda *a: pytest.fail("текст ушёл в облако"))
    p.choose_voice("elevenlabs")
    p.choose_voice(VID)
    assert p.pult.state()["tts_provider"] == "local" and p.tts_text("Готово.", personal=True) == VID.encode()


def test_defaults_do_not_move(said):
    assert catalog.installed()[0] == "irina" and catalog.installed()[-1] == VID
    assert panel("xenia").voice(personal=False) == "irina"          # участнику вместо Silero — Piper, как раньше
    assert panel(VID).voice(personal=True, space=True) == "xenia"   # пространство — «Ксения»
    d = panel(VID).voice_cards(owner=False)
    assert d["can_choose"] is False and [c["id"] for c in d["cards"]] == [VID]   # участник может послушать


def test_missing_model_is_said_not_replaced(said):
    p = panel(VID)
    ready(False)
    d = p.voice_cards(owner=True)
    assert d["current"] == VID and d["cards"][-1]["ok"] is False
    assert d["cards"][-1]["install"] == f"gas-pult voices install {VID}"
    with pytest.raises(ValueError, match=r"не установлен.*выберите другой голос"):
        p.tts_text("Готово.", personal=True)
    assert p.tts_warm(personal=True)["ok"] is False
    b = bot.Pult(Config(token="1:T", owners=[1], personal_voices=True))
    b.set_state(voice=VID)
    sent = []
    b.send = lambda chat, text, **kw: sent.append(text)
    b.say(1, "Готово.")
    assert "не установлен" in sent[0] and "/voice" in sent[0] and "не установлен" in b.voice_text()
    assert said == []                                               # другим голосом не прочитали
    p.choose_voice("xenia")
    assert p.tts_text("Готово.", personal=True) == b"xenia"         # остальные голоса работают


@pytest.mark.parametrize("text, lang", [
    ("Встречу в Google Meet перенесли.", "ru"), ("Shall I remind you?", "en"), ("OK, готово.", "ru"),
    ("See ссылка for details.", "en"), ("https://example.com/a", "ru"), ("15:30", "ru")])
def test_language(text, lang):
    assert speech.language(text) == lang


def test_text_for_two_languages():
    t = speech.speakable_two("Встречу в Google Meet перенесли на 15:30. Your meeting is at 3:30 PM. See https://a.io/x")
    assert t.split("\n") == ["Встречу в Google Meet перенесли на пятнадцать тридцать.", "Your meeting is at 3:30 PM.",
                             "See link"]
    assert [x[0] for x in by_language(t)] == ["ru", "en", "en"]
    assert speech.language("15:30", "en") == "en"                   # без букв — язык предыдущей фразы
    long = [x for _, x in by_language("слово " * 200)]
    assert all(len(x) <= 250 for x in long) and " ".join(long).split() == ["слово"] * 200


def test_engine_one_timbre_loads_once(monkeypatch):
    np = pytest.importorskip("numpy")                                # ядро и CI — без numpy
    loads, asked = [], []

    class Model:
        SAMPLE_RATE = 24000

        def generate(self, text, lang, voice):
            asked.append((lang, voice, text))
            return np.full(10, 2.0, np.float32), {}
    monkeypatch.setattr(service, "load_pokka", lambda: loads.append(1) or Model())
    eng = service.Engines()
    list(eng.say(VID, "Привет, это проверка."))                     # начало ответа
    out = list(eng.say(VID, "Привет, это проверка.\nThis is a check."))   # весь: первая фраза уже готова
    assert len(loads) == 1 and eng.loaded() == ["pokka"]
    assert asked == [("ru", "en-us-f", "Привет, это проверка."), ("en", "en-us-f", "This is a check.")]
    assert out[0][0] == 24000 and np.frombuffer(out[0][1], np.int16).max() == 32767   # громкое не переполняется


def test_install_checks_sums(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(catalog, "has", lambda m: True)
    good = {"a.json": b"one", "voices/b.bin": b"two"}
    monkeypatch.setattr(catalog, "POKKA_FILES", {k: hashlib.sha256(v).hexdigest() for k, v in good.items()})
    got = dict(good)

    def fetch(url, dst, log=print):
        assert catalog.POKKA_REV in url
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(got[url.split("pokka-q8/")[1]])
    monkeypatch.setattr(catalog, "_fetch", fetch)
    got["voices/b.bin"] = b"changed"
    with pytest.raises(RuntimeError, match="контрольная сумма"):
        catalog.install(VID, log=lambda *_: None)
    assert VID not in catalog.installed() and not (catalog.pokka_dir() / "voices/b.bin").exists()
    got.update(good)
    catalog.install(VID, log=lambda *_: None)
    assert VID in catalog.installed()


def test_ready_phrases_are_bounded(monkeypatch):
    np = pytest.importorskip("numpy")                                # ядро и CI — без numpy
    monkeypatch.setattr(service, "POKKA_KEEP", 60_000)

    class Model:
        SAMPLE_RATE = 24000

        def generate(self, text, lang, voice):
            return np.zeros(10_000, np.float32), {}
    eng = service.Engines()
    eng.pokka = Model()
    list(eng.say(VID, " ".join(f"Фраза номер {i}." for i in range(9))))
    assert 1 <= len(eng.ready) <= 2 and list(eng.ready)[-1][2] == "Фраза номер 8."


def test_steps_only_for_two_language_voice(said, monkeypatch):
    p = panel(VID)
    monkeypatch.setattr(voice, "warm", lambda *a: None)
    assert p.tts_warm(personal=True)["steps"] == [(2, 400), (3, 1500)]
    long = " ".join(["Проект идёт по плану, смету согласовали."] * 60)
    monkeypatch.setattr(p, "message", lambda *a: long)
    sizes = []
    for step in (1, 2, 3, 0):
        p.tts({}, True, personal=True, head=step)
        sizes.append(len(said[-1][1]))
    assert sizes[0] <= 120 < sizes[1] <= 400 < sizes[2] <= 1500 < sizes[3]
    p.choose_voice("xenia")
    assert "steps" not in p.tts_warm(personal=True) and p.voice_cards(owner=True)["steps"] == []
    p.tts({}, True, personal=True, head=1)
    assert 120 <= len(said[-1][1]) <= 240                           # прежние голоса — как раньше
