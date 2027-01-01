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
* новая версия черновика от агента снимает прежнюю (``withdrawn``): человек подтверждает одну (``_core.choose``);
* сообщение в мессенджер — только в каналах пространства (``space_channels.py``): его отправляет мост пространства по
  черновику в папке пространства и «Да», которое живёт в памяти панели (``approvals``);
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
WITHDRAWN = "withdrawn"                # заменён новой версией: в списке нет, «Да» не подходит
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
            "box": p["box"], "created": r["created"], "error": r.get("error", ""), "svc": p.get("svc") or "mail",
            "fp": str(r.get("digest", ""))[:16], "note": r.get("note", "")}


def _rows(d: dict, p: dict, want: str) -> list[dict]:
    """Прежние черновики того же канала для ``_core.choose``: ждущие и названный — любые, остальные — за сутки."""
    from gas_pult.connectors import _core
    st = {WAIT: "wait", SENDING: "run", SENT: "done", FAILED: "failed"}
    return [{"id": i, "state": st.get(r["state"], "no"), "digest": r.get("digest"), "to": _core.recipient(r["params"]),
             "text": _core.body_of(r["params"]), "at": _core.when(r.get("since") or r["created"]), "near": True,
             "agent": r.get("agent"),
             "unknown": r["state"] == FAILED and r.get("error") == UNKNOWN}
            for i, r in sorted(d.items(), key=lambda kv: kv[1].get("created", 0), reverse=True)
            if r["params"].get("svc") == p.get("svc")
            and (r["state"] == WAIT or i == want or time.time() - r["created"] < 86400)]


def _add(p: dict) -> dict:
    from gas_pult.connectors import _core
    i, dg, want, mark = secrets.token_hex(6), _digest(p), _core.wanted(), ""
    with _LOCK:
        d = _load()
        if want is not None:                             # черновик агента: новая версия, такой же или отдельный
            old, same = _core.choose(_rows(d, p, want), want, dg, _core.recipient(p))
            if old:
                was = d[old["id"]]
                was["state"] = WITHDRAWN
                mark = _core.note("" if old["to"] == _core.recipient(p) else ", ".join(was["params"]["to"]))
            if same:
                i = same["id"]
        if want is None or not same:
            d[i] = {"state": WAIT, "params": p, "digest": dg, "created": time.time(), "agent": want is not None,
                    "note": mark}
        _save(d)
    return {"id": i, "state": WAIT, "to": p["to"], "subject": p["subject"], "text": p["body"], "box": p["box"],
            "svc": p.get("svc") or "mail"}


def target(svc: str, chat: str) -> str:
    """Куда уйдёт сообщение — словами для «Да»: имя чата из мессенджера, а не автор последнего сообщения; группа и
    канал названы прямо. Нет такого чата или мост молчит — пусто."""
    try:
        rows = M.call(svc, "chats", limit=200).get("chats") or []
    except (M.BridgeError, M.ConsentRequired, M.NotInstalled, OSError):
        return ""
    c = next((c for c in rows if str(c.get("id")) == str(chat)), None)
    if not c:
        return ""
    kind = {"group": "группа: ", "channel": "канал: "}.get(str(c.get("kind") or ""), "")
    return kind + (str(c.get("name") or "") or str(chat))


def create_message(svc: str, chat: str, name: str, text: str) -> dict:
    """Черновик сообщения в мессенджер — только в каналах пространства. Ничего не отправляет."""
    if not M.space_slug():
        raise ValueError("участник отвечает пока только на письма — на мессенджеры ответить отсюда нельзя")
    text = str(text or "").strip()
    if svc not in M.SERVICES or not chat:
        raise ValueError("нет такого чата")
    if not text:
        raise ValueError("пустой ответ")
    if len(text) > MAX_TEXT:
        raise ValueError(f"ответ длиннее {MAX_TEXT} знаков")
    return _add({"svc": svc, "chat": str(chat), "to": [" ".join(str(name or chat).split())[:80]], "subject": "",
                 "body": text, "box": ""})


def create_mail(a: dict) -> dict:
    """Черновик письма от агента пространства: ящик и адреса проверены, ``reply_to_uid`` — в ту же цепочку."""
    from gas_pult.connectors import _core, mail_mcp
    _file()
    name, cfg = mail_mcp._box(a.get("box"))
    text = str(a.get("body") or "").strip()
    if not text or len(text) > mail_mcp.MAX_BODY:
        raise _core.ToolError(f"body — от 1 до {mail_mcp.MAX_BODY} знаков")
    subj, orig = " ".join(str(a.get("subject") or "").split()), {}
    if a.get("reply_to_uid"):
        orig = mail_mcp.get_message({"box": name, "folder": a.get("folder") or "INBOX", "uid": a["reply_to_uid"],
                                     "max_chars": 200})
        was = str(orig.get("subject") or "")
        subj = subj or (was if was.lower().startswith("re:") else f"Re: {was}".strip())
    if not subj:
        raise _core.ToolError("укажите тему: subject")
    p = {"box": name, "from": cfg["user"], "to": mail_mcp._addrs(a.get("to") or orig.get("from")), "subject": subj,
         "body": text}
    if orig.get("message_id"):
        p["in_reply_to"] = p["references"] = orig["message_id"]
    return _add(p)


def has(i: str) -> bool:
    with _LOCK:
        return str(i) in _load()


def ready(i: str) -> None:
    """Можно ли нажать «Да»: отклонённый или изменённый черновик — ошибка."""
    with _LOCK:
        r = _load().get(str(i)) or {}
    if r.get("state") == REJECTED:
        raise ValueError("этот ответ вы уже отклонили")
    if r.get("state") == WITHDRAWN:
        raise ValueError(REPLACED)
    if r.get("digest") != _digest(r.get("params") or {}):
        raise ValueError("черновик изменился — создайте ответ заново")


def again(i: str) -> dict:
    """«Повторить» после «Не удалось»: черновик снова ждёт «Да», сам не уходит."""
    with _LOCK:
        d = _load()
        r = d.get(str(i))
        if not r or r["state"] != FAILED:
            raise ValueError("нечего повторять: черновик уже выполнен или снова ждёт «Да»")
        p, unknown, since = dict(r["params"]), r.get("error") == UNKNOWN, float(r.get("since") or 0)
    got = _arrived(p, since) if unknown and p.get("svc") else False       # сначала сверяемся с чатом: без дублей
    if got is None:
        raise ValueError("не могу проверить, дошло ли сообщение: мессенджер не отвечает. Попробуйте позже")
    with _LOCK:
        d = _load()
        r = d.get(str(i)) or {}
        if r.get("state") != FAILED:
            raise ValueError("нечего повторять: черновик уже выполнен или снова ждёт «Да»")
        r["state"], r["error"] = (SENT if got else WAIT), ""
        _save(d)
    return {"ok": True, **({"sent": True} if got else {})}


UNKNOWN = "не знаю, дошло ли сообщение: мост не ответил. Проверьте чат, прежде чем повторять"
REPLACED = "этот черновик заменён новой версией — обновите список"


def _arrived(p: dict, since: float) -> bool | None:
    """Ушло ли сообщение, про которое мост не ответил: ищем в чате своё с тем же текстом не раньше «Да».
    ``None`` — проверить не вышло."""
    try:
        rows = M.call(p["svc"], "messages", timeout=60, chat=p["chat"], limit=30).get("messages")
    except (M.BridgeError, M.ConsentRequired, M.NotInstalled, OSError):
        return None
    if rows is None:
        return None
    return any((x.get("me") or x.get("out") or x.get("from") == "Вы") and float(x.get("ts") or 0) >= since - 5
               and str(x.get("text") or "").strip() == p["body"] for x in rows)


def _send_message(p: dict, approvals) -> str:
    """Отправить подтверждённое сообщение мостом пространства. Возвращает причину сбоя или пусто. У моста нет операции
    «отправить текст» — только ``apply`` черновика с «Да»; кладём черновик в папку пространства и «Да» — в память."""
    from gas_pult.connectors import _core
    if approvals is None or not M.space_slug():
        return "отправка сообщений отсюда не настроена"
    svc, prm = p["svc"], {"chat": p["chat"], "text": p["body"]}
    pid, dg = secrets.token_hex(6), _core._digest("send", prm)
    M.write_private(M.confirm_dir() / svc / f"{pid}.json", json.dumps(
        {"id": pid, "svc": svc, "action": "send", "params": prm, "digest": dg}, ensure_ascii=False))
    approvals.grant("", svc, pid, dg)
    try:
        r = M.call(svc, "apply", timeout=90, id=pid)
        return "" if isinstance(r, dict) and r.get("sent") is True else UNKNOWN
    except (M.ConsentRequired, M.NotInstalled) as e:
        return str(e)
    except OSError:
        return UNKNOWN
    except M.BridgeError as e:
        return UNKNOWN if any(x in str(e) for x in ("imeout", "не отвечает", "НЕИЗВЕСТНО")) else str(e)
    finally:
        approvals.forget("", svc, pid)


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
        svc, chat = str(row.get("svc") or ""), str(row.get("chat") or "")
        if not M.space_slug():
            return create_message(svc, chat, "", text)     # участник вне пространства — понятный отказ
        return create_message(svc, chat, target(svc, chat) or f"чат {chat}", text)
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
    return _add(p)


def listing() -> list[dict]:
    """Свои черновики: ждут «Да», не ушли, недавно ушли. Чужих здесь нет — файл у каждого свой."""
    with _LOCK:
        d = _load()
    return [_view(i, r) for i, r in sorted(d.items(), key=lambda kv: kv[1].get("created", 0), reverse=True)
            if r.get("state") in (WAIT, FAILED, SENDING, SENT) and time.time() - r.get("created", 0) < 7 * 86400]


def yes(i: str, approvals=None) -> dict:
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
        if r["state"] == WITHDRAWN:
            raise ValueError(REPLACED)
        if r["state"] == FAILED and r.get("error") == UNKNOWN:
            raise ValueError(UNKNOWN + " кнопкой «Повторить»")
        if r.get("digest") != _digest(r["params"]):
            raise ValueError("черновик изменился — создайте ответ заново")
        r["state"], r["error"], r["since"] = SENDING, "", time.time()
        _save(d)
        p = dict(r["params"])
    tok = mail_mcp.KEY_DIR.set(mailsetup.key_dir())
    err = ""
    try:
        if p.get("svc"):
            err = _send_message(p, approvals)
        else:
            mail_mcp._send(p["box"], mail_mcp._build(p))
    except _core.ToolError as e:
        err = str(e)
    except Exception as e:                              # любой сбой: текст остаётся, причина — человеку
        err = f"{'сообщение не ушло' if p.get('svc') else 'письмо не ушло'}: {type(e).__name__}"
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
            raise ValueError("уже ушло или отправляется")
        r["state"] = REJECTED
        _save(d)
    return {"ok": True}
