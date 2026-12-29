"""Маршруты области «голос» (MONOLITH-PLAN §3.2, шаг 7): озвучка, распознавание, запись по кускам, выбор голоса.

Ветки перенесены из ``webapp.H.get``/``H.post`` как есть: ``self`` — обработчик запроса (``webapp.H``), ``panel`` —
его ``Panel``. Права (``access.py``: ``SPACE_OK``, ``FOCUS_*``, ``OWNER_ONLY`` для ``/api/voice/choose``) проверены
до вызова — ``H.permit`` или ``H.focus_call``. Таблицы и подписи — ``routes/__init__.py``.
"""

import urllib.parse

from gas_pult.uploads import KEEP_CAP, MAX_VOICE


def personal(self) -> bool:
    """Некоммерческие голоса Silero (CC BY-NC-SA): владельцу при ``personal_voices``; в фазе теста
    (``test_phase``, decisions/0014, владелец 19.12) — и людям пространств. Людям вне пространств — нет."""
    cfg = self.panel.cfg
    return bool(cfg.personal_voices and (self.who()[1] == "owner" or (getattr(cfg, "test_phase", False)
                                                                       and self.space())))


def _sp(self) -> dict:
    """``space=True`` — только людям пространства (голос по умолчанию — Ксения); остальным вызов как раньше."""
    return {"space": True} if self.space() else {}


def tts_about(self, q: dict):
    """GET /api/tts/about — «Что здесь умеет» — голосом (текст из карты помощника)"""
    panel = self.panel
    return ("audio/mpeg", panel.tts_text(panel.about_text(q.get("screen", "")),
                                         personal(self), cloud=not self.space(), **_sp(self)))


def rec_status(self, q: dict):
    """GET /api/rec/status — запись по кускам: что уже на сервере (после обрыва)"""
    panel = self.panel
    return panel.recparts.status(self.rec_owner(), str(q.get("id", "")))


def stt_job(self, q: dict):
    """GET /api/stt/job — фоновое распознавание: состояние и текст (GAS-34)"""
    panel = self.panel
    return panel.stt_job_get(q.get("id", ""), self.terms_uid())


def voice_recent(self, q: dict):
    """GET /api/voice/recent — свои последние расшифровки: вернуть потерянный текст"""
    panel = self.panel
    limit = int(q["limit"]) if str(q.get("limit") or "").isdigit() else 20
    return {"items": panel.voice_recent(self.terms_uid(), max(1, min(limit, 100)))}


def voice_cards(self, q: dict):
    """GET /api/voice/cards"""
    panel = self.panel
    return panel.voice_cards(self.who()[1] == "owner", cloud=not self.space())


def voice_preview(self, q: dict):
    """GET /api/voice/preview"""
    panel = self.panel
    return ("audio/mpeg", panel.voice_preview(q.get("id", ""), self.who()[1] == "owner"))


def tts(self, q: dict, w: dict):
    """GET_W /api/tts"""
    panel = self.panel
    msg = int(q["msg"]) if q.get("msg", "").isdigit() else None
    return ("audio/mpeg", panel.tts(w, q.get("full") == "1", msg,
                                     personal(self), cloud=not self.space(),
                                     head=int(q["head"]) if q.get("head") in ("1", "2", "3") else 0,
                                     key=str(q.get("k") or "")[:200], given=str(q.get("t") or "")[:8000], **_sp(self)))


def tts_warm(self, q: dict, w: dict):
    """GET_W /api/tts/warm — открыли сессию — голос загрузится заранее (#190)"""
    panel = self.panel
    return panel.tts_warm(personal(self), **_sp(self))


def rec_chunk(self):
    """POST_RAW /api/rec/chunk — кусок записи (~10 с): не теряется при блокировке"""
    panel = self.panel
    rq = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
    try:
        seg, seq = int(rq.get("seg", 0)), int(rq.get("seq", -1))
    except ValueError:
        raise ValueError("неверный номер куска") from None
    return panel.recparts.add(self.rec_owner(), str(rq.get("id", "")), seg, seq, self.body(),
                              self.headers.get("Content-Type", ""))


def stt(self):
    """POST_RAW /api/stt — запись голоса → текст: сразу или фоново (``?job=1``, GAS-34)"""
    panel = self.panel
    query = urllib.parse.urlparse(self.path).query
    if "keep=1" in query and self.raw is None:              # «Сохранить на сервере» (в Mini App «Скачать» не работает)
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n <= 0:
            raise ValueError("пустая запись")
        return {"kept": panel.stt_keep_stream(self.rfile, min(n, KEEP_CAP), self.headers.get("Content-Type", ""))}
    if "job=1" in query:                                       # фоново, GAS-34
        n, ctype = int(self.headers.get("Content-Length", 0) or 0), self.headers.get("Content-Type", "")
        if self.raw is None and n > MAX_VOICE:                 # запись не теряем: сначала на диск, потом причина
            name = panel.stt_keep_stream(self.rfile, min(n, KEEP_CAP), ctype)
            raise ValueError(f"запись {n >> 20} МБ длиннее предела распознавания {MAX_VOICE >> 20} МБ — сохранена на "
                             f"сервере ({name}); разбейте на части или скачайте и пришлите файлом")
        return panel.stt_job(self.body(MAX_VOICE), ctype, self.terms_uid(), cloud=not self.space())
    before = panel.fallback_note()
    text = panel.stt(self.body(), self.headers.get("Content-Type", ""), cloud=not self.space(), uid=self.terms_uid())
    now = panel.fallback_note()
    return {"text": text, "fallback": now if now and now != before else ""}


def stt_engines(self, q: dict):
    """GET /api/stt/engines — чем можно распознавать диктовку этому человеку и что выбрано"""
    panel = self.panel
    return panel.stt_engines(self.terms_uid(), cloud=not self.space())


def stt_engine_set(self, b: dict):
    """POST /api/stt/engine — свой выбор движка диктовки (в пространстве тоже)"""
    panel = self.panel
    return panel.set_stt_engine(self.terms_uid(), str(b.get("id") or ""), cloud=not self.space())


def rec_finish(self, b: dict):
    """POST /api/rec/finish — «Стоп»: куски с сервера — в распознавание"""
    panel = self.panel
    return panel.rec_finish(self.rec_owner(), str(b.get("id", "")), self.terms_uid(),
                            cloud=not self.space())


def rec_drop(self, b: dict):
    """POST /api/rec/drop — «Отменить запись»: куски — прочь"""
    panel = self.panel
    return {"ok": panel.recparts.drop(self.rec_owner(), str(b.get("id", "")))}


def stt_retry(self, b: dict):
    """POST /api/stt/retry — повтор нераспознанной записи — с сервера (GAS-34)"""
    panel = self.panel
    return panel.stt_retry(str(b.get("id", "")), self.terms_uid())


def voice_choose(self, b: dict):
    """POST /api/voice/choose"""
    panel = self.panel
    panel.choose_voice(str(b.get("id", "")))
    return panel.voice_cards(True)


GET = {"/api/tts/about": tts_about, "/api/rec/status": rec_status, "/api/stt/job": stt_job,
       "/api/voice/cards": voice_cards, "/api/voice/preview": voice_preview, "/api/voice/recent": voice_recent,
       "/api/stt/engines": stt_engines}
GET_W = {"/api/tts": tts, "/api/tts/warm": tts_warm}
POST_RAW = {"/api/rec/chunk": rec_chunk, "/api/stt": stt}
POST = {"/api/rec/finish": rec_finish, "/api/rec/drop": rec_drop, "/api/stt/retry": stt_retry,
        "/api/voice/choose": voice_choose, "/api/stt/engine": stt_engine_set}
