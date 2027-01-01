"""Что стало с отправленным (владелец 30.12, T696): статус пишет код, а не слова модели.

- ``recover`` — отправка оборвалась (перезапуск панели, падение): по отметке шага в ``.run`` решаем без повторной
  отправки: «до сети не дошло» → черновик снова ждёт «Да»; «принято сервером, копии нет» → дописываем копию;
  «передача письма началась, ответа нет» и всё прочее → «итог неизвестен», «Повторить» закрыто.
- ``scan`` — слежение за возвратами и ответами по Message-ID: во «Входящих» ящика ищем отчёт о недоставке или письмо,
  которое ссылается на наше. Итог — ``delivery`` в записи ``.done``. «Доставлено» не пишем: доказательство доставки —
  только ответ человека.
"""

from __future__ import annotations

import base64
import email
import email.policy
import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from gas_pult.connectors import _core

WATCH = 3 * 86400                       # следим за письмом трое суток
BOUNCE_FROM = re.compile(r"mailer-daemon|postmaster|mail delivery|mail-daemon", re.I)
BOUNCE_SUBJ = re.compile(r"undeliver|delivery status|failure notice|returned mail|не доставлен|недоставлен|"
                         r"не удалось доставить|mail delivery failed", re.I)


def classify(msg, mid: str) -> str:
    """Письмо из «Входящих» про наше письмо ``mid``: «возврат», «есть ответ» или "" (не про него)."""
    ctype = str(msg.get("Content-Type") or "").lower()
    if "multipart/report" in ctype or "delivery-status" in ctype or BOUNCE_FROM.search(str(msg.get("From") or "")) \
            or BOUNCE_SUBJ.search(str(msg.get("Subject") or "")):
        return "возврат"
    refs = f"{msg.get('In-Reply-To') or ''} {msg.get('References') or ''}"
    return "есть ответ" if mid and mid in refs else ""


def _rewrite(f: Path, rec: dict) -> None:
    tmp = f.with_name(f".{f.stem}.tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.rename(f)


def recover(older: float = 60.0, running=()) -> list[str]:
    """Разобрать оборванные ``.run``. ``running`` — «svc:pid», выполняемые в этом процессе (их не трогаем)."""
    from gas_pult.connectors import mail_mcp
    done = []
    for svc, pid, rec in _core.orphans(older):
        if f"{svc}:{pid}" in running:
            continue
        st = rec.get("stage")
        if svc == "mail" and rec.get("action") == "send" and not st:
            done.append(f"{svc}:{pid} → снова ждёт «Да»" if _core.requeue(svc, pid) else "")
        elif svc == "mail" and st == "accepted":
            try:
                copy = mail_mcp.save_copy(str(rec.get("box") or ""), str(rec.get("message_id") or ""),
                                          base64.b64decode(rec.get("raw") or ""))
            except Exception as e:                            # копия — не повод отправлять второй раз
                copy = f"не сохранена: {type(e).__name__}"
            res = {"status": "принято сервером отправки", "message_id": rec.get("message_id"),
                   "smtp_reply": rec.get("smtp_reply"), "recipients": rec.get("recipients") or [],
                   "box": rec.get("box"), "sent_copy": copy, "at": rec.get("stage_at"), "recovered": True,
                   "note": "панель перезапустилась после приёма письма сервером; письмо не отправлялось повторно"}
            _core.settle(svc, pid, result=json.dumps(res, ensure_ascii=False))
            done.append(f"{svc}:{pid} → принято, копия: {copy}")
        else:
            _core.settle(svc, pid, unknown=True, error="итог неизвестен: панель перезапустилась во время отправки — "
                                                      "проверьте в сервисе, повторять нельзя, пока не проверили")
            done.append(f"{svc}:{pid} → итог неизвестен")
    return [x for x in done if x]


def scan(now: float | None = None) -> list[str]:
    """Возвраты и ответы по принятым письмам за последние ``WATCH`` секунд."""
    from gas_pult.connectors import mail_mcp
    now = now or time.time()
    root = _core._dir("mail")
    todo: dict[str, list[tuple[Path, dict, dict]]] = {}
    for f in root.glob("*.done"):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
            res = json.loads(rec.get("result") or "{}")
        except (OSError, ValueError):
            continue
        if not res.get("message_id") or (rec.get("delivery") or {}).get("state") or now - f.stat().st_mtime > WATCH:
            continue
        todo.setdefault(str(res.get("box") or ""), []).append((f, rec, res))
    out = []
    for box, items in todo.items():
        try:
            with mail_mcp._imap(box or None) as (m, _n, _cfg):
                mail_mcp._examine(m, "INBOX")
                since = (datetime.fromtimestamp(now) - timedelta(days=4)).strftime("%d-%b-%Y")
                for f, rec, res in items:
                    mid = str(res["message_id"])
                    hits = set()
                    q = mail_mcp._q
                    for crit in (("HEADER", "References", q(mid)), ("HEADER", "In-Reply-To", q(mid)),
                                 ("TEXT", q(mid.strip("<>")))):
                        typ, data = m.uid("SEARCH", None, "SINCE", since, *crit)
                        if typ == "OK" and data and data[0]:
                            hits |= set(data[0].split())
                    for uid in sorted(hits, key=int):
                        typ, d = m.uid("FETCH", uid, "(BODY.PEEK[HEADER])")
                        raw = next((x[1] for x in d or [] if isinstance(x, tuple)), b"")
                        msg = email.message_from_bytes(raw, policy=email.policy.default)
                        kind = classify(msg, mid)
                        if kind:
                            rec["delivery"] = {"state": kind, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                               "from": str(msg.get("From") or "")[:120],
                                               "subject": str(msg.get("Subject") or "")[:120]}
                            _rewrite(f, rec)
                            out.append(f"{f.stem} → {kind}")
                            break
        except _core.ToolError:
            continue                                         # ящик недоступен — в следующий раз
    return out


_last = {"at": 0.0}


def tick(running=(), every: float = 300.0) -> list[str]:
    """Для цикла панели: разбор оборванных — каждую минуту, возвраты — раз в ``every`` секунд."""
    out = recover(running=running)
    if time.time() - _last["at"] >= every:
        _last["at"] = time.time()
        out += scan()
    return out
