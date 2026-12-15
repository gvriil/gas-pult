"""Голос в анкете клиента (onboarding.stt, ``"voice": true``): запись → текст на нашем сервере, файл сразу удаляется;
без флага у анкеты — метода нет; после отправки — нет; лимит записей в час; ответ голосом длиннее 2000 знаков."""

import json
import queue
import urllib.request
from pathlib import Path

import pytest
from test_asr_stream import Client
from test_people_login import server  # noqa: F401

from gas_pult import asr, onboarding

FORM = {"id": "v", "title": "Голос", "intro": "вступление", "finish": "спасибо", "voice": True, "sections": [
    {"id": "a", "title": "Раздел", "questions": [{"id": "q1", "text": "Что поручить?", "type": "text",
                                                  "required": True}]}]}


def post(base, path, data: bytes, ctype="audio/webm"):
    req = urllib.request.Request(base + path, data, {"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_stt_deletes_audio_and_checks_input(tmp_path):
    seen = []

    def fake(path, model, timeout, data):
        seen.append((Path(path), Path(path).read_bytes(), oct(Path(path).stat().st_mode & 0o777)))
        return "  напомни завтра в десять  "
    assert onboarding.stt(tmp_path, b"OPUS", "audio/webm;codecs=opus", transcribe=fake) == "напомни завтра в десять"
    path, body, mode = seen[0]
    assert body == b"OPUS" and mode == "0o600" and not path.exists()          # голос не храним
    with pytest.raises(ValueError, match="пустая"):
        onboarding.stt(tmp_path, b"", "audio/webm", transcribe=fake)
    with pytest.raises(ValueError, match="формат"):
        onboarding.stt(tmp_path, b"x", "video/mp4", transcribe=fake)
    with pytest.raises(ValueError, match="расслышал"):
        onboarding.stt(tmp_path, b"x", "audio/mp4", transcribe=lambda *a: " ")

    def boom(path, *a):
        raise RuntimeError("служба упала")
    with pytest.raises(RuntimeError):
        onboarding.stt(tmp_path, b"x", "audio/ogg", transcribe=boom)
    assert list((tmp_path / "q-voice").iterdir()) == []                      # и при сбое файла не осталось


def test_quota():
    q = onboarding.VoiceQuota(per_hour=2)
    assert q.take("r", 0) and q.take("r", 1) and not q.take("r", 2) and q.take("other", 2) and q.take("r", 3601)


def test_voice_text_longer_than_plain():
    long = "слово " * 1000
    assert len(onboarding.clean(FORM, {"q1": long})["q1"]) > 2000
    plain = {**FORM, "voice": False}
    assert len(onboarding.clean(plain, {"q1": long})["q1"]) == 2000
    assert onboarding.public(FORM)["voice"] is True and "voice" not in onboarding.public(plain)


def test_http_stt_only_for_voice_forms_and_before_submit(server, monkeypatch):  # noqa: F811
    panel, base = server
    (panel.cfg.data / "forms").mkdir(exist_ok=True)
    (panel.cfg.data / "forms" / "v.json").write_text(json.dumps(FORM, ensure_ascii=False))
    plain = json.dumps({**FORM, "id": "n", "voice": False}, ensure_ascii=False)
    (panel.cfg.data / "forms" / "n.json").write_text(plain)
    monkeypatch.setattr(panel.pult, "api", lambda m, **kw: None, raising=False)
    monkeypatch.setattr("gas_pult.voice.transcribe_any", lambda path, model, timeout, data: "голосом")
    code = panel.forms_links.new("v", "ТЕСТ Клиент")["code"]
    other = panel.forms_links.new("n", "ТЕСТ Клиент")["code"]
    assert post(base, f"/api/q/{code}/stt", b"OPUS") == (200, {"text": "голосом"})
    assert post(base, f"/api/q/{other}/stt", b"OPUS")[0] == 404               # анкета без голоса — метода нет
    assert post(base, "/api/q/" + "x" * 24 + "/stt", b"OPUS")[0] == 404
    assert post(base, f"/api/q/{code}/stt", b"OPUS", "text/plain")[0] == 400
    panel.forms_links.submit(code, {"q1": "готово"})
    assert post(base, f"/api/q/{code}/stt", b"OPUS")[0] == 404                # после отправки — нет


def test_voice_meter_pure_and_cleanup():
    """Живая диаграмма громкости (AnalyserNode), тишина > 3 с («Вас не слышно»), reduced-motion и закрытие аудио."""
    import shutil
    import subprocess

    q_html = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/q.html").read_text(encoding="utf-8")
    for token in ("createAnalyser", "getByteTimeDomainData", "Вас не слышно", "prefers-reduced-motion",
                  "r.ac.close()", "t.stop()", "lastBlob"):
        assert token in q_html, token

    node = shutil.which("node")
    if not node:
        pytest.skip("нет node")
    block = q_html[q_html.index("// meter:start"):q_html.index("// meter:end")]
    script = block + """
    const silent = new Uint8Array(128).fill(128);
    const loud = new Uint8Array(128).fill(128); loud[10] = 192;
    const quiet = new Uint8Array(128).fill(128); quiet[5] = 129;
    console.log(JSON.stringify({
      silent: audioLevel(silent),
      loud: audioLevel(loud),
      quietBelowThreshold: audioLevel(quiet) < SILENCE_LEVEL,
      silentBefore3s: isSilent(2999, 0),
      silentAt3s: isSilent(3000, 0),
    }));
    """
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, timeout=20).stdout
    res = json.loads(out)
    assert res["silent"] == 0
    assert res["loud"] == 1
    assert res["quietBelowThreshold"] is True
    assert res["silentBefore3s"] is False
    assert res["silentAt3s"] is True


def test_hint_when_browser_has_no_recorder():
    """Встроенный браузер мессенджера без записи: вместо кнопки — подсказка, а не пустое место."""
    page = (Path(onboarding.__file__).parent / "web" / "q.html").read_text(encoding="utf-8")
    assert "else if (F.voice) body +=" in page and "откройте эту ссылку в Safari или Chrome" in page


class FakeStream:
    """Служба распознавания: частичный текст растёт, по «end» — итог."""

    def __init__(self):
        self.q = queue.Queue()

    def audio(self, pcm):
        self.q.put({"partial": "напомни"})

    def end(self):
        self.q.put({"final": "напомни завтра"})

    def events(self, timeout=None):
        while True:
            ev = self.q.get(timeout=5)
            yield ev
            if "final" in ev:
                return

    def close(self):
        pass


def test_live_text_while_speaking(server, monkeypatch):  # noqa: F811
    panel, base = server
    port = int(base.rsplit(":", 1)[1])
    (panel.cfg.data / "forms").mkdir(exist_ok=True)
    (panel.cfg.data / "forms" / "v.json").write_text(json.dumps(FORM, ensure_ascii=False))
    plain = json.dumps({**FORM, "id": "n", "voice": False}, ensure_ascii=False)
    (panel.cfg.data / "forms" / "n.json").write_text(plain)
    monkeypatch.setattr(panel.pult, "api", lambda m, **kw: None, raising=False)
    monkeypatch.setattr(panel, "stt_stream", lambda rate: FakeStream())
    code = panel.forms_links.new("v", "ТЕСТ Клиент")["code"]
    path = f"/api/q/{code}/live"
    c = Client(port, origin=base, path=path)                      # без входа: только код ссылки
    assert c.status.startswith("HTTP/1.1 101") and c.recv() == {"ready": True}
    c.send(audio=b"\0" * 3200)
    assert c.recv() == {"partial": "напомни"}                    # до «Остановить»
    c.send({"end": True})
    assert c.recv() == {"final": "напомни завтра"}
    c.close()
    assert not panel.forms_links.get(code).get("draft")           # сервер сам в анкету ничего не пишет
    assert " 403" in Client(port, origin="https://evil.example", path=path).status
    other = panel.forms_links.new("n", "ТЕСТ Клиент")["code"]
    assert " 404" in Client(port, origin=base, path=f"/api/q/{other}/live").status      # анкета без голоса
    assert " 404" in Client(port, origin=base, path="/api/q/" + "x" * 24 + "/live").status

    def off(rate):
        raise asr.Unavailable("служба не запущена")
    monkeypatch.setattr(panel, "stt_stream", off)
    c = Client(port, origin=base, path=path)
    assert c.recv()["code"] == "asr_off"                         # страница распознает запись целиком
    c.close()
    panel.forms_links.submit(code, {"q1": "готово"})
    assert " 404" in Client(port, origin=base, path=path).status


def test_form_without_consent_box_records_no_consent(server, monkeypatch):  # noqa: F811
    """``"consent": false`` — без галочки; согласия не было, и в журнал согласий оно не попадает. Иначе — 409."""
    panel, base = server
    (panel.cfg.data / "forms").mkdir(exist_ok=True)
    for fid, extra in (("v", {"consent": False}), ("n", {})):
        raw = json.dumps({**FORM, "id": fid, **extra}, ensure_ascii=False)
        (panel.cfg.data / "forms" / f"{fid}.json").write_text(raw)
    monkeypatch.setattr(panel.pult, "api", lambda m, **kw: None, raising=False)
    free = panel.forms_links.new("v", "ТЕСТ Клиент")
    usual = panel.forms_links.new("n", "ТЕСТ Клиент")["code"]
    body = json.dumps({"answers": {"q1": "ответ"}}).encode()
    js = "application/json"
    assert post(base, f"/api/q/{usual}/submit", body, js)[0] == 409
    assert post(base, f"/api/q/{free['code']}/submit", body, js)[0] == 200
    assert not any(free["id"] in f.read_text(errors="ignore") for f in panel.cfg.data.glob("consents*.json"))
    assert onboarding.public({**FORM, "consent": False})["no_consent"] and "no_consent" not in onboarding.public(FORM)


def test_other_option_by_voice_is_longer():
    f = {"id": "c", "title": "x", "sections": [{"id": "a", "title": "y", "questions": [
        {"id": "q", "text": "?", "options": ["да"], "other": True}]}]}
    long = {"q": {"pick": [], "other": "слово " * 120}}
    assert len(onboarding.clean(f, long)["q"]["other"]) <= 300
    assert len(onboarding.clean({**f, "voice": True}, long)["q"]["other"]) > 600


def test_voice_flow_is_record_listen_confirm_and_restart():
    """Запись, как в мессенджере: корзина, прослушать, «Подтвердить»; «Начать заново» — со второго нажатия."""
    page = (Path(onboarding.__file__).parent / "web" / "q.html").read_text(encoding="utf-8")
    for token in ("data-mic-del", "data-mic-play", "data-mic-ok", "Подтвердить", "r.cancel", "Начать заново",
                  "Стереть все ответы?"):
        assert token in page, token
    assert "data-mic-reset" not in page and "Добавить</span>" not in page


def test_shared_link_gives_everyone_own_form(server, monkeypatch):  # noqa: F811
    """``"multi": true``: одна ссылка — своя анкета каждому, чужих ответов не видно; владельцу — время и IP."""
    panel, base = server
    (panel.cfg.data / "forms").mkdir(exist_ok=True)
    for fid, extra in (("v", {"consent": False, "multi": True}), ("n", {"consent": False})):
        raw = json.dumps({**FORM, "id": fid, **extra}, ensure_ascii=False)
        (panel.cfg.data / "forms" / f"{fid}.json").write_text(raw)
    said = []
    monkeypatch.setattr(panel.pult, "api", lambda m, **kw: said.append(kw.get("text", "")), raising=False)
    link, js = panel.forms_links.new("v", "ТЕСТ Клиент"), "application/json"

    def get(code):
        with urllib.request.urlopen(f"{base}/api/q/{code}") as r:
            return json.load(r)
    one, two = (post(base, f"/api/q/{link['code']}/open", b"{}", js)[1]["code"] for _ in range(2))
    assert one != two and get(link["code"])["shared"] is True
    body = json.dumps({"answers": {"q1": "мой ответ"}}).encode()
    assert post(base, f"/api/q/{one}/save", body, js)[0] == 200
    assert get(one)["draft"] == {"q1": "мой ответ"} and get(one)["shared"] is False        # вернулся — видит своё
    assert get(two)["draft"] == {} and get(link["code"])["draft"] == {}                    # остальные — нет
    assert post(base, f"/api/q/{one}/submit", body, js)[0] == 200
    assert get(one)["sent"] and not get(two)["sent"] and not get(link["code"])["sent"]     # ссылка работает дальше
    rec = next(r for r in panel.forms_links.listing() if r.get("sent"))
    assert rec["ip"] and rec["parent"] == link["id"]
    assert any(f"IP {rec['ip']}" in t for t in said) or not panel.cfg.owners
    assert post(base, f"/api/q/{two}/open", b"{}", js)[0] == 404
    single = panel.forms_links.new("n", "ТЕСТ Клиент")["code"]
    assert post(base, f"/api/q/{single}/open", b"{}", js)[0] == 404


def test_chat_after_submit_only_when_link_has_space(server, monkeypatch):  # noqa: F811
    panel, _ = server
    (panel.cfg.data / "forms").mkdir(exist_ok=True)
    raw = json.dumps({**FORM, "consent": False, "multi": True}, ensure_ascii=False)
    (panel.cfg.data / "forms" / "v.json").write_text(raw)
    monkeypatch.setattr(panel.pult, "api", lambda m, **kw: None, raising=False)
    asked = []
    monkeypatch.setattr(panel, "focus_space", lambda slug, *a, **kw: asked.append(slug) or {"url": "https://x/#focus=t"})
    link = panel.forms_links.new("v", "ТЕСТ Клиент")

    def send():
        return panel.anketa_submit(panel.forms_links.open(link["code"])["code"], {"q1": "ответ"})
    assert send() == {"ok": True} and not asked                          # пространство не задано — чата нет
    panel.forms_links.style(link["id"], space="beta")
    assert send()["chat"] == "https://x/#focus=t" and asked == ["beta"]
    for _ in range(onboarding.CHATS_MAX):
        last = send()
    assert "chat" not in last and len(asked) == onboarding.CHATS_MAX      # не больше нормы на одну ссылку
    panel.forms_links.style(link["id"], space="")

    def boom(*a, **kw):
        raise LookupError("пространства нет")
    other = panel.forms_links.new("v", "ТЕСТ Другой")
    panel.forms_links.style(other["id"], space="nope")
    monkeypatch.setattr(panel, "focus_space", boom)
    assert panel.anketa_submit(other["code"], {"q1": "ответ"}) == {"ok": True}
