"""Ответ участника и администратора на письмо из «Входящих» — только почта и только с его собственного ящика (T466).

Не путать с ответом владельца (``inbox.reply`` → папка подтверждений коннекторов, «Ждут вашего Да»): эта папка
лежит у пользователя сервера, то есть у владельца. Черновик участника хранится в его папке
``people/<uid>/inbox_replies.json`` (0600): владелец и другие его не читают, «Да» подтверждает только тот, чей он.

Границы держит сервер:
* чей черновик — по входу человека (``messengers.person_base()``), а не по полю запроса;
* ящик — только из его папки ``mailbox`` (``mailsetup.key_dir()``): ящик владельца недоступен ни при каком ``box``;
* получатель — отправитель письма, на которое отвечают (``row["addr"]``); тему и цепочку берём из исходного письма;
* текст после создания не меняется: «Да» сверяет отпечаток (как ``digest`` в ``drafts.py``);
* повторное «Да» второе письмо не шлёт: состояние ``sending``/``sent`` под замком;
* не отправилось — черновик остаётся (``failed``) с причиной по-русски, «Да» можно нажать снова.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time

from gas_pult import messengers as M

FILE = "inbox_replies.json"
MAX_TEXT = 4000
KEEP = 50
WAIT, SENDING, SENT, FAILED, REJECTED = "wait", "sending", "sent", "failed", "rejected"
_LOCK = threading.Lock()


def _file():
    base = M.person_base()
    if base is None:
        raise ValueError("ответ из «Входящих» с вашего ящика — только у участника и администратора")
    return base / FILE


def _load() -> dict:
    d = M.read_json(_file(), {})
    return d if isinstance(d, dict) else {}


def _save(d: dict) -> None:
    keep = dict(sorted(d.items(), key=lambda kv: kv[1].get("created", 0))[-KEEP:])
    M.write_private(_file(), json.dumps(keep, ensure_ascii=False))


def _digest(p: dict) -> str:
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _view(i: str, r: dict) -> dict:
    p = r["params"]
    return {"id": i, "state": r["state"], "to": p["to"], "subject": p["subject"], "text": p["body"],
            "box": p["box"], "created": r["created"], "error": r.get("error", "")}


def create(row: dict, text: str) -> dict:
    """Черновик ответа на строку ленты (письмо). Ничего не отправляет."""
    from gas_pult import mailsetup
    from gas_pult.connectors import _core, mail_mcp
    _file()                                            # не участник — отказ
    text = str(text or "").strip()
    if not text:
        raise ValueError("пустой ответ")
    if len(text) > MAX_TEXT:
        raise ValueError(f"ответ длиннее {MAX_TEXT} знаков")
    if row.get("svc") != "mail":
        raise ValueError("участник отвечает пока только на письма — на мессенджеры ответить отсюда нельзя")
    addr = str(row.get("addr") or "").strip()
    if not addr:
        raise ValueError("у письма нет адреса отправителя — ответить нельзя")
    box, _, uid = str(row.get("chat") or "").partition(":")
    tok = mail_mcp.KEY_DIR.set(mailsetup.key_dir())     # только ящики этого человека
    try:
        name, cfg = mail_mcp._box(box)
        orig = mail_mcp.get_message({"box": name, "uid": uid, "max_chars": 200})
        to = mail_mcp._addrs([addr])
    except _core.ToolError as e:
        raise ValueError(str(e)) from None
    finally:
        mail_mcp.KEY_DIR.reset(tok)
    subj = " ".join(str(orig.get("subject") or "").split())
    p = {"box": name, "from": cfg["user"], "to": to,
         "subject": subj if subj.lower().startswith("re:") else f"Re: {subj}".strip(), "body": text}
    if orig.get("message_id"):
        p["in_reply_to"] = p["references"] = orig["message_id"]
    i = secrets.token_hex(6)
    with _LOCK:
        d = _load()
        d[i] = {"state": WAIT, "params": p, "digest": _digest(p), "created": time.time()}
        _save(d)
    return {"id": i, "state": WAIT, "to": to, "subject": p["subject"], "text": text, "box": name}


def listing() -> list[dict]:
    """Свои черновики: ждут «Да», не ушли, недавно ушли. Чужих здесь нет — файл у каждого свой."""
    with _LOCK:
        d = _load()
    return [_view(i, r) for i, r in sorted(d.items(), key=lambda kv: kv[1].get("created", 0), reverse=True)
            if r.get("state") in (WAIT, FAILED, SENDING, SENT) and time.time() - r.get("created", 0) < 7 * 86400]


def yes(i: str) -> dict:
    """«Да»: отправить письмо с ящика человека. Повторное «Да» на ушедшее письмо — без второй отправки."""
    from gas_pult import mailsetup
    from gas_pult.connectors import _core, mail_mcp
    with _LOCK:
        d = _load()
        r = d.get(str(i))
        if not r:
            raise LookupError("черновика нет — обновите список")
        if r["state"] == SENT:
            return {"ok": True, "state": SENT, "again": True}
        if r["state"] == SENDING and time.time() - r.get("since", 0) < 180:
            return {"ok": True, "state": SENDING, "again": True}
        if r["state"] == REJECTED:
            raise ValueError("этот ответ вы уже отклонили")
        if r.get("digest") != _digest(r["params"]):
            raise ValueError("черновик изменился — создайте ответ заново")
        r["state"], r["error"], r["since"] = SENDING, "", time.time()
        _save(d)
        p = dict(r["params"])
    tok = mail_mcp.KEY_DIR.set(mailsetup.key_dir())
    err = ""
    try:
        mail_mcp._send(p["box"], mail_mcp._build(p))
    except _core.ToolError as e:
        err = str(e)
    except Exception as e:                              # любой сбой: текст остаётся, причина — человеку
        err = f"письмо не ушло: {type(e).__name__}"
    finally:
        mail_mcp.KEY_DIR.reset(tok)
    with _LOCK:
        d = _load()
        if str(i) in d:
            d[str(i)]["state"], d[str(i)]["error"] = (FAILED, err[:300]) if err else (SENT, "")
            _save(d)
    if err:
        return {"ok": False, "state": FAILED, "error": err[:300]}
    return {"ok": True, "state": SENT}


def no(i: str) -> dict:
    """«Нет»: черновик отклонён, отправить его уже нельзя."""
    with _LOCK:
        d = _load()
        r = d.get(str(i))
        if not r:
            raise LookupError("черновика нет — обновите список")
        if r["state"] in (SENT, SENDING):
            raise ValueError("письмо уже ушло")
        r["state"] = REJECTED
        _save(d)
    return {"ok": True}
