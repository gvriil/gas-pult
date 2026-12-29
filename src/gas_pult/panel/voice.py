"""Голос панели: настройки, карточки голосов, распознавание (и фоновое), озвучка.

Часть класса ``webapp.Panel`` (модульный монолит, docs/MONOLITH-PLAN.md п.3.1): методы перенесены как есть, ``self`` —
тот же ``Panel``. Константы и помощники модуля ``webapp`` (``STT_*``, ``brief`` …) реэкспортируются оттуда.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from gas_pult import asr, datapolicy, harness, providers, speech, transcripts, voice
from gas_pult.asr import giga
from gas_pult.config import write_private
from gas_pult.voice import catalog

AUDIO_EXT = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3", "audio/wav": "wav"}
STT_TIMEOUT = 85                                          # с; панель ждёт ответа 90 с
STT_JOB_TIMEOUT = 40 * 60                                 # с: фоновое распознавание длинной записи (GAS-34)
STT_KEEP_DAYS = 7                                         # нераспознанная запись хранится, чтобы повторить
JID = re.compile(r"^[0-9a-f]{16}$")                      # id задания распознавания — он же имя файла расшифровки
STT_EMPTY = "Ничего не расслышал — попробуйте ещё раз"   # распознавание вернуло пустой текст
EL_PAUSE = 600                                            # ElevenLabs отказал — столько секунд к нему не ходим


HEAD_CHARS = 240             # начало озвучки: первые предложения, не длиннее (служба синтезирует их за ~0,3 с)
STEPS = {1: 120, 2: 400, 3: 1500}   # двуязычный голос готовит речь дольше: начало короче, затем ещё две части (GAS-133)


def head_of(text: str, limit: int = HEAD_CHARS) -> str:
    """Первые предложения текста, вместе не длиннее ``limit``; одно длинное — до пробела перед ``limit``."""
    out = ""
    for s in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()):
        s = s.strip()
        if not s:
            continue
        if out and len(out) + 1 + len(s) > limit:
            break
        out = f"{out} {s}".strip()
        if len(out) >= limit // 2:
            break
    if len(out) > limit:
        cut = out.rfind(" ", 0, limit)
        out = out[:cut if cut > 0 else limit]
    return out


def brief(text: str, limit: int = 700) -> str:
    """«Кратко» для озвучки: первые абзацы до ~700 знаков — в наших ответах там вывод.

    Сюда приходит текст после ``transcripts.clean``: пустые строки там уже схлопнуты в один перенос, поэтому делим
    по любому переносу. Раньше делили по пустой строке — весь ответ был одним «абзацем», и «кратко» звучало целиком.
    Первый абзац длиннее лимита режем по концу предложения (нет его — по пробелу)."""
    out = ""
    for para in re.split(r"\n+", text.strip()):
        if not (para := para.strip()):
            continue
        if out and len(out) + len(para) + 1 > limit:
            break
        if len(para) > limit:                        # сюда попадаем только с пустым out
            end = max(para.rfind(c, 0, limit) for c in ".!?…")
            if end < limit // 3:
                sp = para.rfind(" ", 0, limit)
                end = (sp if sp > 0 else limit) - 1
            out = para[:end + 1]
            break
        out += para + "\n"
    return out.strip()


LEAD = 60                  # сколько знаков начала сообщения панель присылает как его «отпечаток»
HISTORY_ALL = 5000


def norm(text: str) -> str:
    """Текст с одиночными пробелами: так панель и пульт сравнивают начало сообщения."""
    return " ".join(str(text or "").split())


def lead(text: str) -> str:
    """Начало сообщения (до ``LEAD`` знаков) без лишних пробелов — по нему панель и пульт узнают одно и то же сообщение.
    Пробел на границе обрезается: 20.12 каждое шестое сообщение не находилось — 60-й знак был пробелом, панель
    присылала ключ из 59 знаков, а у текста отпечаток оставался из 60."""
    return norm(text)[:LEAD].strip()


def pick_message(items: list[dict], i: int, key: str) -> dict | None:
    """Ответ ассистента, который начинается с ``key``; таких несколько или номер сдвинулся — ближайший к ``i``; нет —
    ``None``. Сравнение — по началу текста, а не по равенству отпечатков: панель режет ключ по символам JavaScript
    (эмодзи — два), пульт — по знакам Python; начало текста при этом одно и то же."""
    key = norm(key)
    ok = [x for x in items if x.get("role") == "assistant" and key and norm(x.get("text")).startswith(key)]
    return min(ok, key=lambda x: (abs(x["i"] - i), x["i"]), default=None)


# Движки диктовки «на сервере» (id, название, пояснение); ElevenLabs добавляется отдельно (``stt_engines``).
# Новый движок (например GigaAM) — ещё одна строка здесь и ветка в ``voice.transcribe_any``.
STT_LIST = (("auto", "Автоматически", "как рекомендует пульт: итог после «Стоп» — со знаками; не успел — быстрый"),
            ("tone", "Быстрый · на сервере", "текст появляется, пока вы говорите; без знаков препинания"),
            ("whisper", "Точнее · на сервере (Whisper)", "текст — после «Стоп», со знаками; ждать дольше"))


class VoicePart:
    """Голос: настройки, карточки, распознавание, озвучка (примесь к ``Panel``)."""

    def voice(self, voices: list[str] | None = None, personal: bool = False, space: bool = False) -> str | None:
        """Голос из настроек, если он доступен этому человеку; иначе — первый доступный (Silero → Piper).
        ``space`` — человек пространства: в фазе теста голос по умолчанию — Ксения (``catalog.SPACE_VOICE``,
        владелец 19.12), выбора у человека нет."""
        voices = catalog.installed(personal) if voices is None else voices
        if space and catalog.SPACE_VOICE in voices:
            return catalog.SPACE_VOICE
        v = self.pult.state().get("voice")
        if catalog.broken(v, voices):                        # Pokka пропал — скажем об этом, а не подменим голос
            return v
        return v if v in voices else (voices[0] if voices else None)

    # ---------- голос: локально или ElevenLabs ----------
    def voice_settings(self) -> dict:
        st, keys = self.pult.state(), providers.key_info()
        el, own = "elevenlabs" in keys, self.cfg.personal_voices        # настройки голоса — только владельцу
        return {"tts": st.get("tts_provider", "local") if el else "local",
                "stt": st.get("stt_provider", "local") if el else "local",
                "el_voice": st.get("el_voice"), "keys": keys,
                "local_voice": catalog.label(self.voice(personal=own) or ""),
                "fallback": self.fallback_note(), "voice": self.voice(personal=own),
                "local_voices": [{"id": v, "name": catalog.label(v)} for v in catalog.installed(own)]}

    def el_voices(self) -> list[dict]:
        key = providers.load_keys().get("elevenlabs")
        return providers.el_voices(key) if key else []

    def el_voice_name(self, vid: str | None) -> str:
        """Имя голоса ElevenLabs для карточки (список аккаунта — не чаще раза в 10 минут)."""
        t, voices = getattr(self, "_el_names", (0.0, []))
        if time.time() - t > 600:
            try:
                voices = self.el_voices()
            except providers.ProviderError:
                voices = []
            self._el_names = (time.time(), voices)
        return next((v["name"] for v in voices if v["id"] == vid), "")

    # ---------- карточки голосов: экран «Голос», шторка у ответа, /voice в боте ----------
    def voice_cards(self, owner: bool, cloud: bool = True) -> dict:
        """Голоса, доступные этому человеку: ElevenLabs первой, затем локальные (``catalog.ORDER``). Silero — только
        владельцу при ``personal_voices``; не установленные — только владельцу. Выбирает — владелец.
        ``cloud=False`` — тестировщик пространства: только локальные (ключ ElevenLabs — владельца)."""
        personal = owner and self.cfg.personal_voices
        st, key = self.pult.state(), cloud and "elevenlabs" in providers.key_info()
        out = []
        if cloud and (key or owner):
            vid = st.get("el_voice") if key else None
            out.append({"id": "elevenlabs", "name": (self.el_voice_name(vid) if vid else "") or "ElevenLabs",
                        "kind": "облачный", "ok": key, "why": "" if key else "нужен ключ ElevenLabs", "install": ""})
        out += catalog.cards(personal, owner)
        cur = "elevenlabs" if key and st.get("tts_provider") == "elevenlabs" else self.voice(personal=personal)
        # Голос без карточки (Piper: выбран раньше или запасной) — читает дальше; панель пишет, что это запасной.
        fb = catalog.label(cur) if cur and cur in catalog.FALLBACK else ""
        return {"cards": out, "current": cur, "can_choose": owner, "fallback": fb, "steps": self.steps(cur)}

    @staticmethod
    def steps(v: str | None) -> list:
        """Какими частями панели просить ответ этим голосом: [(номер, знаков)]; обычному голосу хватает начала."""
        return sorted(STEPS.items())[1:] if catalog.bilingual(v) else []

    def choose_voice(self, vid: str):
        self.pult.choose_voice(vid)                          # общее с ботом (/voice)

    def voice_preview(self, vid: str, owner: bool) -> bytes:
        return self.pult.voice_preview(vid, owner and self.cfg.personal_voices)[0]

    def set_providers(self, b: dict):
        el = "elevenlabs" in providers.key_info()
        upd = {}
        for k in ("tts", "stt"):
            if k in b:
                if b[k] not in ("local", "elevenlabs") or (b[k] == "elevenlabs" and not el):
                    raise ValueError("сначала сохраните ключ ElevenLabs")
                upd[f"{k}_provider"] = b[k]
        if b.get("el_voice"):
            upd["el_voice"] = str(b["el_voice"])
        if b.get("voice"):
            if b["voice"] not in catalog.selectable(self.cfg.personal_voices):  # настройки голоса — владельцу
                raise ValueError("этот голос не установлен: gas-pult voices install <имя>")
            upd["voice"] = str(b["voice"])
        self.pult.set_state(**upd)

    def voice_fallback(self, what: str, e: Exception):
        """ElevenLabs отказал — работаем локально и сообщаем: журнал службы и ``fallback`` в /api/providers.
        Отказ сервиса (лимит, ключ, сеть) запоминаем на ``EL_PAUSE`` с: каждая следующая запись не ждёт ответа
        ElevenLabs (до ``providers.TIMEOUT`` = 2 мин при зависшей сети), а сразу идёт локально."""
        note = f"ElevenLabs недоступен ({what}): {e} — переключился на локальный голос"
        print(note, file=sys.stderr, flush=True)
        self.last_fallback = (time.time(), note)
        if isinstance(e, providers.ProviderError):
            self.el_pause_until = time.time() + EL_PAUSE

    def el_ok(self) -> bool:
        """ElevenLabs не закрыт политикой данных и не отказывал последние ``EL_PAUSE`` с (см. ``voice_fallback``)."""
        if datapolicy.blocked("elevenlabs"):          # запрет — голос и текст остаются на сервере
            return False
        return time.time() >= getattr(self, "el_pause_until", 0.0)

    def fallback_note(self) -> str:
        t, note = getattr(self, "last_fallback", (0, ""))
        return note if time.time() - t < 3600 else ""

    # ---------- чем распознавать диктовку: выбор человека (``people.prefs()["stt"]``) ----------
    def stt_engines(self, uid, cloud: bool = True) -> dict:
        """Движки диктовки, доступные этому человеку, и его выбор. ``auto`` — как раньше (быстрый на сервере; у
        владельца — ещё общая настройка ElevenLabs). ElevenLabs — только вне пространства (``cloud``) и с ключом:
        голос уходит в чужой сервис, тестировщику пространства он закрыт."""
        has_key = "elevenlabs" in providers.key_info()
        out = [{"id": e, "name": n, "sub": sub, "ok": True, "why": ""} for e, n, sub in STT_LIST]
        if giga.installed():                                # GigaAM-v4: итог после «Стоп» со знаками (asr/giga.py)
            out.insert(1, {"id": "gigaam", "name": "Точнее · GigaAM (рекомендуем)", "ok": True, "why": "",
                           "sub": "живой текст, как сейчас; итог после «Стоп» — со знаками и заглавными буквами"})
        if cloud:
            out.append({"id": "elevenlabs", "name": "ElevenLabs Scribe", "ok": has_key,
                        "sub": "облако: голос уходит в ElevenLabs; со знаками, быстро",
                        "why": "" if has_key else "нужен ключ ElevenLabs"})
        cur = self.people.prefs(uid).get("stt", "auto") if uid is not None else "auto"
        if cur not in {e["id"] for e in out if e["ok"]}:
            cur = "auto"                                   # выбранное ушло (ключ удалён, человек в пространстве)
        return {"current": cur, "engines": out}

    def set_stt_engine(self, uid, engine: str, cloud: bool = True) -> dict:
        """Выбор человека: чем распознавать его диктовку. Недоступный ему движок — ``ValueError``."""
        if uid is None or engine not in {e["id"] for e in self.stt_engines(uid, cloud)["engines"] if e["ok"]}:
            raise ValueError("этот движок диктовки вам недоступен")
        self.people.set_prefs(uid, stt=engine)
        return self.stt_engines(uid, cloud)

    def stt_engine(self, uid, cloud: bool = True) -> str:
        """Чем распознать запись этого человека: ``tone`` (служба на сервере, при сбое — whisper), ``whisper`` или
        ``elevenlabs``, а если на сервере есть GigaAM, — ``gigaam`` (T-one живьём + пересчёт итога). ``auto`` —
        ElevenLabs, если владелец включил его для всех (прежнее правило); иначе ``gigaam`` (установлен) или ``tone``."""
        cur = self.stt_engines(uid, cloud)["current"]
        if cur == "auto":
            cur = ("elevenlabs" if self.voice_settings()["stt"] == "elevenlabs"
                   else "gigaam" if giga.installed() else "tone")
        if cur == "elevenlabs" and not (cloud and self.el_ok()):
            return "tone"                                  # закрыт политикой данных или недавно отказал — локально
        return cur

    def _transcribe(self, path: Path, timeout: int, engine: str) -> str:
        """Файл → текст на сервере: служба T-one (при сбое — whisper) или, по выбору человека, сразу whisper."""
        if engine == "whisper":
            return voice.transcribe_any(path, self.cfg.whisper_model, timeout, self.cfg.data, engine="whisper")
        if engine == "gigaam":                              # файл (запись целиком): GigaAM; не вышло — как у «Быстрого»
            try:
                pcm = asr.decode(path, 16000, min(timeout, 60))
                if text := giga.recognize(pcm, 16000, deadline=min(timeout, 30 + 0.3 * len(pcm) / 32000),
                                          data=self.cfg.data):
                    return text
            except asr.Unavailable as e:
                print(f"GigaAM: {e} — текст быстрого распознавания", file=sys.stderr, flush=True)
        return voice.transcribe_any(path, self.cfg.whisper_model, timeout, self.cfg.data)

    def stt_refine(self, pcm: bytes, uid, cloud: bool = True) -> str | None:
        """Итог диктовки потоком: GigaAM пересчитывает запись со знаками и заглавными. Не выбран, не успел или упал —
        ``None``: пульт отдаёт текст T-one, человек не ждёт дольше срока (``giga.deadline_for``)."""
        if self.stt_engine(uid, cloud) != "gigaam" or not pcm:
            return None
        try:
            return giga.recognize(pcm, 16000, data=self.cfg.data) or None
        except asr.Unavailable as e:
            print(f"GigaAM: {e} — текст быстрого распознавания", file=sys.stderr, flush=True)
            return None

    def stt_warm(self, uid, cloud: bool = True) -> None:
        """Началась запись: GigaAM грузится (~9 с), пока человек говорит, — к «Стоп» он уже готов."""
        if self.stt_engine(uid, cloud) == "gigaam":
            giga.warm(self.cfg.data)

    def stt_live(self, uid, cloud: bool = True) -> bool:
        """Нужен ли живой текст потоком (служба T-one). «Автоматически» и «Быстрый» — да, как раньше; выбрал Whisper
        или ElevenLabs — запись уйдёт файлом после «Стоп»."""
        cur = self.stt_engines(uid, cloud)["current"]
        return cur in ("auto", "tone", "gigaam") or (cur == "elevenlabs" and not (cloud and self.el_ok()))

    def stt(self, data: bytes, ctype: str, cloud: bool = True, uid=None) -> str:
        """Голос из панели → текст. Пустая запись или пустой результат — понятная ошибка (400), не пустая строка."""
        if not data:
            raise ValueError(STT_EMPTY)
        ext = AUDIO_EXT.get(ctype.split(";")[0], "webm")
        engine = self.stt_engine(uid, cloud)
        if engine == "elevenlabs":
            try:
                text = (providers.el_stt(providers.load_keys()["elevenlabs"], data, f"voice.{ext}") or "").strip()
                if not text:
                    raise ValueError(STT_EMPTY)
                self._transcript(text, uid)
                return text
            except (providers.ProviderError, KeyError) as e:     # запасной путь — локальный whisper, молча не падаем
                self.voice_fallback("распознавание", e)
        path = self.cfg.data / "inbox" / f"web-{uuid.uuid4().hex}.{ext}"
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_bytes(data)
        try:                                             # служба T-one, нет её — whisper (voice.transcribe_any)
            text = (self._transcribe(path, STT_TIMEOUT, engine) or "").strip()
        except subprocess.TimeoutExpired:            # панель ждёт 90 с — сервер сдаётся чуть раньше и говорит почему
            raise RuntimeError(f"распознавание не уложилось в {STT_TIMEOUT} с — длинная запись или сервер занят") \
                from None
        finally:
            path.unlink(missing_ok=True)                 # голос не храним
        if not text:
            raise ValueError(STT_EMPTY)
        self._transcript(text, uid)
        return text

    # ---------- расшифровки на диске: перезапуск службы их не стирает ----------
    def _jobs_dir(self) -> Path:
        d = self.cfg.data / "voice-transcripts"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def _job_save(self, jid: str, job: dict | None = None):
        """Задание (состояние и текст) — в ``voice-transcripts/<jid>.json`` (0600). Диск не пишется — не роняем
        распознавание: текст всё равно отдадим из памяти. ``job`` — записать раньше, чем панель увидит «готово»."""
        try:
            write_private(self._jobs_dir() / f"{jid}.json",
                          json.dumps(self.stt_jobs[jid] if job is None else job, ensure_ascii=False))
        except OSError as e:
            print(f"расшифровка {jid}: {e}", file=sys.stderr, flush=True)

    def _transcript(self, text: str, uid):
        """Расшифровка без задания (короткая диктовка одним запросом) — тоже на диск: ответ мог не дойти."""
        jid = uuid.uuid4().hex[:16]
        self.stt_jobs[jid] = {"state": "done", "uid": uid, "at": time.time(), "text": text, "file": ""}
        self._job_save(jid)

    def _job(self, jid: str) -> dict | None:
        """Задание из памяти или с диска. Шло, а служба перезапустилась — распознаём сохранённую запись заново."""
        if job := self.stt_jobs.get(jid):
            return job
        if not JID.match(jid):
            return None
        try:
            job = json.loads((self._jobs_dir() / f"{jid}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        with self.stt_lock:
            if jid in self.stt_jobs:
                return self.stt_jobs[jid]
            self.stt_jobs[jid] = job
            if job.get("state") == "work":
                if all((self._keep_dir() / n).exists() for n in job.get("files") or [job.get("file") or "-"]):
                    threading.Thread(target=self._stt_run, args=(jid,), daemon=True, name=f"stt-{jid}").start()
                else:
                    job.update(state="fail", error="служба перезапустилась, записи на сервере нет", kept=False)
        return job

    def voice_recent(self, uid, limit: int = 20) -> list[dict]:
        """Свои последние расшифровки (и идущие), новые сверху — вернуть потерянный текст."""
        out = []
        for f in self._jobs_dir().glob("*.json"):
            try:
                job = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if job.get("uid") != uid:
                continue
            names = job.get("files") or [job.get("file") or "-"]
            out.append({"id": f.stem, "at": round(job.get("at") or 0), "state": job.get("state"),
                        "text": job.get("text", ""), "audio": all((self._keep_dir() / n).is_file() for n in names)})
        return sorted(out, key=lambda x: -x["at"])[:limit]

    def voice_prune(self):
        """Записи: распознанные — ``voice_keep_days`` дней и не больше ``voice_keep_mb`` МБ (старейшие прочь);
        нераспознанные — ``STT_KEEP_DAYS`` дней (по размеру не трогаем: текста от них нет). Расшифровки —
        ``outbox_days`` дней."""
        now, jobs = time.time(), {}
        for f in self._jobs_dir().glob("*.json"):
            try:
                age = now - f.stat().st_mtime
                if self.cfg.outbox_days > 0 and age > self.cfg.outbox_days * 86400:
                    f.unlink(missing_ok=True)
                    continue
                jobs[f.stem] = json.loads(f.read_text(encoding="utf-8")).get("state")
            except (OSError, ValueError):
                continue
        kept = []                                   # распознанные — кандидаты на освобождение по размеру
        total = 0
        for f in self._keep_dir().iterdir():
            try:
                st = f.stat()
                state = jobs.get(f.stem.split("-")[0])
                if state == "work":
                    continue
                ttl = self.cfg.voice_keep_days if state == "done" else STT_KEEP_DAYS
                if now - st.st_mtime > ttl * 86400:
                    f.unlink(missing_ok=True)
                    continue
                total += st.st_size
                if state == "done":
                    kept.append((st.st_mtime, st.st_size, f))
            except OSError:
                continue
        for _, size, f in sorted(kept):
            if total <= self.cfg.voice_keep_mb << 20:
                break
            f.unlink(missing_ok=True)
            total -= size

    # ---------- фоновое распознавание: запись не теряется (GAS-34, владелец 18.11) ----------
    # Запись сначала ложится на сервер (``voice-keep``, 0600), потом распознаётся в фоне без лимита 90 с; панель
    # опрашивает ``/api/stt/job``. Готово — текст на диске, запись хранится ``voice_keep_days`` дней (``voice_prune``);
    # не вышло — ``STT_KEEP_DAYS`` дней для повтора.
    def _keep_dir(self) -> Path:
        d = self.cfg.data / "voice-keep"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def stt_keep_stream(self, src, n: int, ctype: str) -> str:
        """Запись больше предела распознавания — на диск по кускам (не в память), чтобы не пропала. Имя файла."""
        f = self._keep_dir() / f"big-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}." \
            f"{AUDIO_EXT.get(ctype.split(';')[0], 'webm')}"
        with f.open("wb") as out:
            f.chmod(0o600)
            left = n
            while left > 0 and (chunk := src.read(min(left, 1 << 20))):
                out.write(chunk)
                left -= len(chunk)
        self.events.event("stt_keep_big", "stt:" + f.stem, bytes=n - left)
        return f.name

    def stt_job(self, data: bytes | list[bytes], ctype: str, uid, cloud: bool = True) -> dict:
        """``data`` — запись или её отрезки (запись по кускам после обрыва: у отрезка свой заголовок файла —
        распознаём по отдельности, текст склеиваем)."""
        segs = [x for x in (data if isinstance(data, list) else [data]) if x]
        if not segs:
            raise ValueError(STT_EMPTY)
        ext = AUDIO_EXT.get(ctype.split(";")[0], "webm")
        d, jid = self._keep_dir(), uuid.uuid4().hex[:16]
        self.voice_prune()                                # старые записи и расшифровки — прочь
        names = []
        for i, x in enumerate(segs):
            f = d / (f"{jid}.{ext}" if not i else f"{jid}-{i}.{ext}")
            f.write_bytes(x)
            f.chmod(0o600)
            names.append(f.name)
        self.stt_jobs[jid] = {"state": "work", "uid": uid, "at": time.time(), "file": names[0], "cloud": cloud,
                              **({"files": names} if len(names) > 1 else {})}
        self._job_save(jid)
        self.events.event("stt_start", "stt:" + jid, bytes=sum(map(len, segs)))
        threading.Thread(target=self._stt_run, args=(jid,), daemon=True, name=f"stt-{jid}").start()
        return {"job": jid}

    def _stt_run(self, jid: str):
        job = self.stt_jobs[jid]
        fs = [self._keep_dir() / n for n in job.get("files") or [job["file"]]]
        f = fs[0]
        before = self.fallback_note()
        try:
            parts = []
            for x in fs:                                  # отрезки записи (после обрыва) — по отдельности
                parts.append(self._stt_file(x, job["cloud"], job.get("uid")))
            text = " ".join(t for t in parts if t).strip()
            if not text:
                raise ValueError(STT_EMPTY)
            now = self.fallback_note()
            fb = now if now and now != before else ""
            self.events.event("stt_done", "stt:" + jid, secs=round(time.time() - job["at"], 1), len=len(text),
                              fallback=bool(fb))
            done = {**job, "state": "done", "text": text, "fallback": fb}
            self._job_save(jid, done)                     # сначала на диск — потом панель увидит «готово»
            self.stt_jobs[jid] = done
        except Exception as e:                            # запись остаётся: «Повторить» возьмёт её с сервера
            job.update(state="fail", error=str(e) or type(e).__name__, kept=f.exists())
            self.events.event("stt_fail", "stt:" + jid, secs=round(time.time() - job["at"], 1), err=type(e).__name__)
            self._job_save(jid)
            print(f"распознавание {jid}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def _stt_file(self, f: Path, cloud: bool, uid=None) -> str:
        text, engine = "", self.stt_engine(uid, cloud)
        if engine == "elevenlabs":
            try:
                ext = f.suffix.lstrip(".")
                text = (providers.el_stt(providers.load_keys()["elevenlabs"], f.read_bytes(), f"voice.{ext}")
                        or "").strip()
            except (providers.ProviderError, KeyError) as e:
                self.voice_fallback("распознавание", e)
        return text or (self._transcribe(f, STT_JOB_TIMEOUT, engine) or "").strip()

    def rec_finish(self, owner: str, rid: str, uid, cloud: bool = True) -> dict:
        """«Стоп» записи по кускам: куски с сервера — в фоновое распознавание (как ``/api/stt?job=1``); сеанс — прочь.
        Не хватает куска — ``ValueError`` (панель дошлёт и повторит или отправит запись целиком)."""
        segs, ctype = self.recparts.assemble(owner, rid)
        out = self.stt_job(segs, ctype, uid, cloud)
        self.recparts.drop(owner, rid)
        return {**out, "segs": len(segs)}

    def stt_job_get(self, jid: str, uid) -> dict:
        job = self._job(str(jid))
        if not job or job["uid"] != uid:
            raise LookupError("распознавания нет — запишите ещё раз")
        out = {"state": job["state"], "sec": round(time.time() - job["at"])}
        out.update({k: job[k] for k in ("text", "error", "fallback", "kept") if k in job})
        return out

    def stt_retry(self, jid: str, uid) -> dict:
        job = self._job(str(jid))
        if not job or job["uid"] != uid or job["state"] != "fail" or not (self._keep_dir() / job["file"]).exists():
            raise LookupError("записи для повтора нет")
        job.update(state="work", at=time.time())
        for k in ("error", "kept"):
            job.pop(k, None)
        self._job_save(str(jid))
        threading.Thread(target=self._stt_run, args=(jid,), daemon=True, name=f"stt-{jid}").start()
        return {"job": jid}

    def stt_stream(self, rate: int) -> asr.Stream:
        """Поток в службу распознавания; её нет или занята — ``asr.Unavailable`` (панель уйдёт на ``/api/stt``).
        Служба ушла после простоя — поднимаем её (до ``asr.START_WAIT`` с; звук панель копит, пока нет ``ready``)."""
        asr.ensure_service(self.cfg.data)
        return asr.Stream(rate, partials=True, path=asr.socket_path(self.cfg.data))

    def message(self, w: dict, i: int | None, key: str = "") -> str:
        """Текст сообщения для озвучки. ``i`` — номер в журнале на экране, ``key`` — начало текста (``lead``). Номера
        сдвигаются (сообщение, надиктованное, пока Claude работал, встаёт в очередь и меняет порядок; сессию могли
        перезапустить), поэтому по номеру одному брать нельзя: ответ — только ассистента и только с этим началом; номер
        сдвинулся — берём ближайшее сообщение с таким началом; такого нет — понятная ошибка, а не чужой текст."""
        home, sid = self.pult.home_of(w), w.get("sid") or ""
        if i is None:
            return harness.of(w).last_answer(w["path"], home, sid)
        h = harness.of(w)
        if not key:                                    # старая панель: только номер, как раньше
            items, _ = h.history(w["path"], limit=1, before=i + 1, home=home, sid=sid)
            if not items or items[0]["i"] != i:
                raise ValueError("сообщение не найдено — обновите переписку")
            return items[0]["text"]
        items, _ = h.history(w["path"], limit=HISTORY_ALL, before=None, home=home, sid=sid)
        hit = pick_message(items, i, key)
        if not hit:
            raise ValueError("это сообщение изменилось или его уже нет — обновите переписку")
        return hit["text"]

    def tts(self, w: dict, full: bool, msg: int | None = None, personal: bool = False, cloud: bool = True,
            head: int = 0, key: str = "", space: bool = False, given: str = "") -> bytes:
        """``head`` — только начало ответа (первые предложения): панель играет его сразу, пока готовится весь
        ответ, — первый звук через доли секунды, а не после синтеза всего текста (#190). 2 и 3 — части длиннее
        (``STEPS``): их просит панель, когда выбран двуязычный голос."""
        try:
            raw = self.message(w, msg, key) if key else self.message(w, msg)
        except ValueError:
            if not given.strip():
                raise
            raw = given                  # сообщение в журнале не нашлось — читаем то, что человек видит на экране
        text = transcripts.clean(raw)
        text = (text if full else brief(text))[:3500]   # «кратко» (full=0) — для старых панелей; новая шлёт full=1
        if head:
            two = catalog.bilingual(self.voice(personal=personal, **({"space": True} if space else {})))
            text = head_of(text, STEPS.get(int(head), HEAD_CHARS) if two or head > 1 else HEAD_CHARS)
        if not text:
            raise ValueError("нечего озвучивать")
        return self.tts_text(text, personal, cloud, **({"space": True} if space else {}))

    def tts_text(self, text: str, personal: bool = False, cloud: bool = True, space: bool = False) -> bytes:
        """Озвучить готовый текст: ElevenLabs (если выбран и отвечает) или локальный голос."""
        vs = self.voice_settings()
        el = cloud and vs["tts"] == "elevenlabs" and self.el_ok()
        # Silero — владельцу лично и пространствам в фазе теста
        v, raw = self.voice(personal=personal, **({"space": True} if space else {})), text
        text = speech.speakable(raw, latin_ok=el)       # числа словами; латиница — ElevenLabs читает сам
        if el:
            voice_id = vs["el_voice"] or next(iter(self.el_voices()), {}).get("id")
            if not voice_id:
                raise ValueError("в аккаунте ElevenLabs нет голосов")
            try:
                return providers.el_tts(providers.load_keys()["elevenlabs"], voice_id, text)
            except (providers.ProviderError, KeyError) as e:     # запасной путь — локальный голос
                self.voice_fallback("озвучка", e)
        if not v:
            raise ValueError("голоса не установлены: gas-pult voices install irina")
        if why := catalog.broken(v, catalog.installed(personal)):
            raise ValueError(why)
        if catalog.bilingual(v):
            text = speech.speakable_two(raw)
        out = self.cfg.data / f"web-{uuid.uuid4().hex}.mp3"
        try:
            voice.synth(v, text, out)
            return out.read_bytes()
        finally:
            out.unlink(missing_ok=True)

    def tts_warm(self, personal: bool = False, space: bool = False) -> dict:
        """Человек открыл сессию — поднять службу озвучки и загрузить голос заранее (в фоне, ответ сразу)."""
        vs = self.voice_settings()
        if vs["tts"] == "elevenlabs" and self.el_ok():
            return {"ok": True, "voice": "elevenlabs"}
        v = self.voice(personal=personal, **({"space": True} if space else {}))
        ok = bool(v) and not catalog.broken(v, catalog.installed(personal))
        if ok:
            voice.warm(v, self.cfg.data)
        return {"ok": ok, "voice": v or "", **({"steps": st} if ok and (st := self.steps(v)) else {})}
