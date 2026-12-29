"""Подключение почты за 1–2 шага (#987): адрес → сервис и серверы IMAP/SMTP находятся сами → пароль приложения →
раздельная проверка «получение» и «отправка» → ящик сохраняется для ``connectors/mail_mcp.py``.

Пароль приложения (а не пароль от почты) — способ, который поддерживают Gmail, Яндекс, Mail.ru, iCloud и Yahoo.
Outlook/Microsoft 365 больше не принимает пароли приложений по IMAP у личных и рабочих ящиков (нужен OAuth Microsoft) —
такой ящик помечается ``oauth``, пока вход через Microsoft не сделан. Свои домены: ``autodetect`` пробует
``imap.<домен>``, ``mail.<домен>``, ``<домен>``; не нашлось — ручная настройка (host, порты).

Пароль нигде не возвращается и не пишется в журнал: ящик — файл 0600 (формат — ``mail_mcp``), состояние последней
проверки — ``mailstatus-<ящик>.json`` (без пароля). Проверка отправки входит в SMTP, письмо не отправляется.
"""

from __future__ import annotations

import imaplib
import json
import os
import re
import smtplib
import socket
import ssl
import time
from pathlib import Path

from gas_pult.connectors import _core

TIMEOUT = 12
_BOX = re.compile(r"^[a-z0-9_-]{1,32}$")
_MAIL = re.compile(r"^[^@\s<>,;\"]+@([^@\s<>,;\"]+\.[^@\s<>,;\"]+)$")

# id → сервис. ``pw`` — где взять пароль приложения; ``oauth`` — только OAuth (пароль по IMAP не примут).
PRESETS = {
    "gmail": {"title": "Gmail", "domains": ["gmail.com", "googlemail.com"], "imap": "imap.gmail.com",
              "smtp": "smtp.gmail.com", "smtp_port": 465,
              "pw": "https://myaccount.google.com/apppasswords", "note": "Нужна двухэтапная проверка Google."},
    "yandex": {"title": "Яндекс Почта", "domains": ["yandex.ru", "yandex.com", "ya.ru", "yandex.by", "yandex.kz"],
               "imap": "imap.yandex.ru", "smtp": "smtp.yandex.ru", "smtp_port": 465,
               "pw": "https://id.yandex.ru/security/app-passwords",
               "note": "В настройках почты включите «Почтовые программы» (IMAP)."},
    "mailru": {"title": "Mail.ru", "domains": ["mail.ru", "inbox.ru", "list.ru", "bk.ru", "internet.ru"],
               "imap": "imap.mail.ru", "smtp": "smtp.mail.ru", "smtp_port": 465,
               "pw": "https://account.mail.ru/user/2-step-auth/passwords", "note": ""},
    "icloud": {"title": "iCloud Почта", "domains": ["icloud.com", "me.com", "mac.com"], "imap": "imap.mail.me.com",
               "smtp": "smtp.mail.me.com", "smtp_port": 587, "starttls": True,
               "pw": "https://account.apple.com/account/manage",
               "note": "Пароль для приложений — в разделе «Вход и безопасность»."},
    "yahoo": {"title": "Yahoo Mail", "domains": ["yahoo.com", "ymail.com", "yahoo.co.uk"],
              "imap": "imap.mail.yahoo.com", "smtp": "smtp.mail.yahoo.com", "smtp_port": 465,
              "pw": "https://login.yahoo.com/account/security", "note": "Раздел «Создать пароль приложения»."},
    "outlook": {"title": "Outlook / Microsoft 365", "domains": ["outlook.com", "hotmail.com", "live.com", "msn.com"],
                "imap": "outlook.office365.com", "smtp": "smtp.office365.com", "smtp_port": 587, "starttls": True,
                "oauth": True, "pw": "",
                "note": "Microsoft не принимает пароли по IMAP — нужен вход через Microsoft (OAuth)."},
}
# Почта на своём домене (владелец 28.12: человек отмечает поставщика, а не вводит серверы и порты). ``mx`` — по какой
# записи MX домена поставщик узнаётся сам; ``plain`` — пароль самого ящика, отдельного пароля приложения у хостинга нет.
# Серверы проверены соединением 28.12.
_HOST = "Пароль — тот же, с которым вы входите в этот ящик."
OWN = {
    "gmail": {"title": "Google Workspace", "mx": ("google.com", "googlemail.com")},
    "yandex": {"title": "Яндекс 360", "mx": ("yandex.net", "yandex.ru")},
    "mailru": {"title": "Mail.ru / VK WorkSpace", "mx": ("mail.ru",)},
    "outlook": {"title": "Microsoft 365", "mx": ("outlook.com",)},
    "beget": {"title": "Beget", "mx": ("beget.com", "beget.ru"), "imap": "imap.beget.com", "smtp": "smtp.beget.com",
              "smtp_port": 465, "pw": "", "note": _HOST, "plain": True},
    "timeweb": {"title": "Timeweb", "mx": ("timeweb.ru",), "imap": "imap.timeweb.ru", "smtp": "smtp.timeweb.ru",
                "smtp_port": 465, "pw": "", "note": _HOST, "plain": True},
    "regru": {"title": "REG.RU", "mx": ("hosting.reg.ru",), "imap": "mail.hosting.reg.ru",
              "smtp": "mail.hosting.reg.ru", "smtp_port": 465, "pw": "", "note": _HOST, "plain": True},
}
DOMAIN = {d: k for k, v in PRESETS.items() for d in v["domains"]}


def key_dir() -> Path:
    """Ящики: у человека (внутри ``messengers.person``) — ``people/<uid>/mailbox`` (0700); у владельца — как раньше."""
    from gas_pult import messengers as M
    if (who := M.person_base()) is not None:
        d = who / "mailbox"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        d.chmod(0o700)
        return d
    return Path(os.environ.get("GAS_MAIL_KEY_DIR") or _core.SECRETS_DIR).expanduser()


def _domain(addr: str) -> str:
    m = _MAIL.match(str(addr or "").strip().lower())
    if not m:
        raise ValueError("адрес — вида имя@домен")
    return m.group(1)


def public_host(host: str) -> bool:
    """Адрес почты из пространства — только в интернете: иначе формой почты можно ощупать сеть сервера."""
    return not _core.PUBLIC_ONLY.get() or bool(_core.public_ips(host))


def _open(host: str, port: int) -> bool:
    if not public_host(host):
        return False
    try:
        with socket.create_connection((host, port), timeout=4):
            return True
    except OSError:
        return False


def _skip(b: bytes, i: int) -> int:
    while b[i]:
        if b[i] & 0xC0 == 0xC0:
            return i + 2
        i += b[i] + 1
    return i + 1


def _dname(b: bytes, i: int) -> str:
    out, hops = [], 0
    while b[i] and hops < 20:
        if b[i] & 0xC0 == 0xC0:
            i, hops = ((b[i] & 0x3F) << 8) | b[i + 1], hops + 1
            continue
        out.append(b[i + 1:i + 1 + b[i]].decode("ascii", "replace"))
        i += b[i] + 1
    return ".".join(out).lower()


def mx_hosts(dom: str, timeout: float = 3.0) -> list[str]:
    """Почтовые серверы домена (запись MX) — запрос к серверу имён этой машины, без внешних служб. Нет ответа — []."""
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as f:
            ns = next((x.split()[1] for x in f if x.startswith("nameserver") and len(x.split()) > 1), "127.0.0.53")
        qid = os.urandom(2)
        name = b"".join(bytes([len(p)]) + p for p in dom.encode("idna").split(b".") if p) + b"\0"
        with socket.socket(socket.AF_INET6 if ":" in ns else socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.connect((ns, 53))
            s.send(qid + b"\1\0\0\1\0\0\0\0\0\0" + name + b"\0\x0f\0\1")
            b = s.recv(4096)
        if b[:2] != qid:
            return []
        i, out = _skip(b, 12) + 4, []
        for _ in range(int.from_bytes(b[6:8])):
            i = _skip(b, i)
            kind, size = int.from_bytes(b[i:i + 2]), int.from_bytes(b[i + 8:i + 10])
            i += 10
            if kind == 15:
                out.append((int.from_bytes(b[i:i + 2]), _dname(b, i + 2)))
            i += size
        return [h for _, h in sorted(out) if h]
    except (OSError, UnicodeError, IndexError, ValueError):
        return []


def guess(dom: str) -> str:
    """Поставщик своего домена по MX (id из ``OWN``) или пусто."""
    for h in mx_hosts(dom):
        for k, v in OWN.items():
            if any(h == m or h.endswith("." + m) for m in v["mx"]):
                return k
    return ""


def _own(dom: str, key: str) -> dict:
    """Настройки ящика на своём домене у поставщика, которого отметил человек."""
    p = {**PRESETS.get(key, {}), **OWN[key]}
    return {"service": key, "title": p["title"], "imap": p["imap"], "imap_port": 993, "smtp": p["smtp"],
            "smtp_port": p["smtp_port"], "starttls": bool(p.get("starttls")), "pw_url": p["pw"], "note": p["note"],
            "oauth": bool(p.get("oauth")), "manual": False, "plain": bool(p.get("plain")), "own": True}


def detect(addr: str, probe: bool = True, service: str = "") -> dict:
    """Адрес → {service, title, imap, smtp, ports, pw (где взять пароль), oauth, manual}. Известный сервис — по домену;
    свой домен — по подбору имён (``probe``); не нашлось — ``manual``: человек вводит серверы сам."""
    dom = _domain(addr)
    key = DOMAIN.get(dom)
    if key:
        p = PRESETS[key]
        return {"service": key, "title": p["title"], "imap": p["imap"], "imap_port": 993, "smtp": p["smtp"],
                "smtp_port": p["smtp_port"], "starttls": bool(p.get("starttls")), "pw_url": p["pw"],
                "note": p["note"], "oauth": bool(p.get("oauth")), "manual": False}
    if service in OWN:                                   # человек отметил поставщика: серверы и порты уже известны
        return _own(dom, service)
    if service != "other" and probe:                     # свой домен: сначала спросить поставщика, а не порты
        return {"service": "custom", "title": dom, "ask": True, "guess": guess(dom), "oauth": False, "manual": False,
                "choices": [{"id": k, "title": v["title"]} for k, v in OWN.items()]}
    out = {"service": "custom", "title": dom, "imap": "", "imap_port": 993, "smtp": "", "smtp_port": 465,
           "starttls": False, "pw_url": "", "oauth": False, "manual": True,
           "note": "Свой домен: пароль почты или пароль приложения — как у вашего хостинга."}
    if probe:
        for h in (f"imap.{dom}", f"mail.{dom}", dom):
            if _open(h, 993):
                out["imap"], out["manual"] = h, False
                break
        for h, port in ((f"smtp.{dom}", 465), (f"mail.{dom}", 465), (f"smtp.{dom}", 587), (f"mail.{dom}", 587)):
            if _open(h, port):
                out["smtp"], out["smtp_port"], out["starttls"] = h, port, port == 587
                break
        if out["imap"] and not out["smtp"]:
            out["smtp"] = out["imap"]
    return out


def _clean(s, *secrets: str) -> str:
    s = s.decode("utf-8", "replace") if isinstance(s, bytes) else str(s)
    for x in secrets:
        if x:
            s = s.replace(x, "•••")
    return s[:300]


def _net(e) -> str:
    """Сбой связи с почтовым сервером — по-русски и с действием (T576), без сырого английского текста исключения."""
    import socket
    if isinstance(e, (TimeoutError, socket.timeout)):
        return "сервер долго не отвечает — проверьте интернет и адрес сервера, потом повторите"
    if isinstance(e, socket.gaierror):
        return "адрес сервера не найден — проверьте, как он написан"
    if isinstance(e, ConnectionRefusedError):
        return "сервер не принимает подключение — проверьте адрес и порт"
    if isinstance(e, ssl.SSLError):
        return "защищённое соединение не удалось — проверьте адрес и порт (IMAP — 993, SMTP — 465 или 587)"
    return "нет связи с сервером — проверьте интернет и повторите"


def check_receive(cfg: dict) -> dict:
    """Получение: вход по IMAP и число писем во «Входящих» (папка открывается только на чтение)."""
    if not public_host(cfg["imap"]):
        return {"ok": False, "why": f"сервер {cfg['imap']} не найден в интернете"}
    try:
        ctx = ssl.create_default_context()
        m = _core.guarded(imaplib.IMAP4_SSL)(cfg["imap"], int(cfg.get("imap_port") or 993), ssl_context=ctx,
                                             timeout=TIMEOUT)
    except (OSError, imaplib.IMAP4.error) as e:
        return {"ok": False, "why": f"сервер {cfg['imap']} недоступен: {_net(e)}"}
    try:
        m.login(cfg["user"], cfg["app_password"])
        typ, data = m.select("INBOX", readonly=True)
        n = int(data[0]) if typ == "OK" and data and data[0] else 0
        return {"ok": True, "inbox": n}
    except imaplib.IMAP4.error as e:
        return {"ok": False, "why": "вход не удался — проверьте пароль приложения и что IMAP включён ("
                + _clean(e.args[0] if e.args else e, cfg["app_password"]) + ")"}
    except OSError as e:
        return {"ok": False, "why": f"сервер {cfg['imap']}: {_net(e)}"}
    finally:
        try:
            m.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


def check_send(cfg: dict) -> dict:
    """Отправка: вход по SMTP. Письмо НЕ отправляется — ответ «ок» значит, что сервер принял пароль."""
    host, port = cfg["smtp"], int(cfg.get("smtp_port") or 465)
    if not public_host(host):
        return {"ok": False, "why": f"сервер {host} не найден в интернете"}
    try:
        ctx = ssl.create_default_context()
        s = (_core.guarded(smtplib.SMTP)(host, port, timeout=TIMEOUT) if cfg.get("starttls") or port == 587
             else _core.guarded(smtplib.SMTP_SSL)(host, port, timeout=TIMEOUT, context=ctx))
        with s:
            if cfg.get("starttls") or port == 587:
                s.starttls(context=ctx)
            s.login(cfg["user"], cfg["app_password"])
        return {"ok": True}
    except smtplib.SMTPAuthenticationError:
        return {"ok": False, "why": "SMTP не принял пароль приложения"}
    except (smtplib.SMTPException, OSError) as e:
        why = _net(e) if isinstance(e, OSError) else "отказ сервера — проверьте адрес, порт и пароль приложения"
        return {"ok": False, "why": f"сервер {host} не ответил: {why}"}


def _name(addr: str) -> str:
    svc = DOMAIN.get(_domain(addr), _domain(addr).split(".")[0])
    return re.sub(r"[^a-z0-9_-]+", "-", addr.lower().split("@")[0] + "-" + svc)[:32].strip("-")


def _status_file(name: str, kdir: Path | None = None) -> Path:
    return (kdir or key_dir()) / f"mailstatus-{name}.json"


def connect(addr: str, password: str, host: str = "", smtp_host: str = "", imap_port: int = 993,
            smtp_port: int = 0, check=True, kdir: Path | None = None, service: str = "") -> dict:
    """Подключить ящик: серверы — сами (или руками для исключений), проверка приёма и отправки по отдельности;
    ящик сохраняется, если вход по IMAP прошёл (отправка — отдельным флагом в ответе)."""
    addr = str(addr or "").strip().lower()
    det = detect(addr, probe=not host, service=str(service or "") or "other")
    if det["oauth"]:
        return {"ok": False, "state": "oauth", "title": det["title"], "why": det["note"]}
    cfg = {"user": addr, "app_password": str(password or "").strip(), "imap": host or det["imap"],
           "imap_port": int(imap_port or 993), "smtp": smtp_host or det["smtp"] or host or det["imap"],
           "smtp_port": int(smtp_port or det["smtp_port"]), "starttls": det["starttls"]}
    if not cfg["app_password"]:
        raise ValueError("нужен пароль приложения" + (f" — создать: {det['pw_url']}" if det["pw_url"] else ""))
    for h in (cfg["imap"], cfg["smtp"]):                  # из пространства — и отправка: сохраняется весь ящик
        if h and not public_host(h):
            why = f"сервер {h} не найден в интернете"
            return {"ok": False, "state": "error", "title": det["title"], "manual": det["manual"],
                    "receive": {"ok": False, "why": why}, "send": {"ok": False, "why": why}}
    if not cfg["imap"]:
        return {"ok": False, "state": "manual", "why": "Не нашёл сервер почты — укажите адреса IMAP и SMTP вручную."}
    rcv, snd = (check_receive(cfg), check_send(cfg)) if check else ({"ok": True}, {"ok": True})
    out = {"ok": rcv["ok"], "title": det["title"], "receive": rcv, "send": snd, "manual": det["manual"]}
    if not rcv["ok"]:
        return {**out, "state": "error"}
    name = _name(addr)
    box = {"host": cfg["imap"], "imap_port": cfg["imap_port"], "smtp_host": cfg["smtp"], "smtp_port": cfg["smtp_port"],
           "user": addr, "app_password": cfg["app_password"]}
    if cfg["starttls"]:
        box["smtp_security"] = "starttls"
    d = kdir or key_dir()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    _write(d / f"mail-{name}.json", json.dumps(box, ensure_ascii=False))
    _write(_status_file(name, kdir), json.dumps({"at": int(time.time()), "receive": rcv["ok"], "send": snd["ok"],
                                           "inbox": rcv.get("inbox", 0)}))
    return {**out, "state": "connected", "box": name, "who": mask(addr)}


def _write(path: Path, text: str):
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def mask(addr: str) -> str:
    u, _, d = addr.partition("@")
    return (u[:2] + "***@" + d) if u else addr


def boxes() -> list[dict]:
    """Карточки ящиков: адрес (маска), состояние последней проверки и когда она была. Пароль не возвращается."""
    out = []
    for p in sorted(key_dir().glob("mail-*.json")):
        name = p.name[5:-5]
        if not _BOX.match(name):
            continue
        try:
            cfg = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        st = {}
        try:
            st = json.loads(_status_file(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        out.append({"box": name, "who": mask(str(cfg.get("user", ""))), "host": cfg.get("host") or cfg.get("imap_host"),
                    "last_sync": int(st.get("at") or 0), "receive": st.get("receive"), "send": st.get("send"),
                    "state": "connected" if st.get("receive") else "error" if st else "unknown"})
    return out


def recheck(name: str) -> dict:
    """«Переподключить» / «Проверить»: те же два шага по сохранённому ящику; состояние обновляется."""
    if not _BOX.match(str(name)):
        raise ValueError("неверное имя ящика")
    try:
        c = json.loads((key_dir() / f"mail-{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise LookupError("такого ящика нет") from None
    cfg = {"user": c["user"], "app_password": c["app_password"], "imap": c.get("imap_host") or c["host"],
           "imap_port": c.get("imap_port") or 993, "smtp": c.get("smtp_host") or c.get("host", ""),
           "smtp_port": c.get("smtp_port") or 465, "starttls": c.get("smtp_security") == "starttls"}
    rcv, snd = check_receive(cfg), check_send(cfg)
    ok = rcv["ok"]
    old = {}
    try:
        old = json.loads(_status_file(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    at = int(time.time()) if ok else int(old.get("at") or 0)             # «последняя удачная» — не затираем сбоем
    _write(_status_file(name), json.dumps({"at": at, "receive": rcv["ok"], "send": snd["ok"],
                                           "inbox": rcv.get("inbox", 0)}))
    return {"box": name, "receive": rcv, "send": snd, "state": "connected" if ok else "error"}


def revoke(name: str) -> dict:
    """«Отозвать»: ящик и его состояние стираются с сервера; пароль приложения у почты человек отзывает сам."""
    if not _BOX.match(str(name)):
        raise ValueError("неверное имя ящика")
    for f in (key_dir() / f"mail-{name}.json", _status_file(name)):
        f.unlink(missing_ok=True)
    return {"ok": True, "hint": "Пароль приложения можно отозвать и в настройках самой почты."}


def _unseen_box(p, since: str, limit: int) -> list[dict]:
    """Непрочитанные одного ящика (файл ``mail-<имя>.json``); ошибка ящика — пусто."""
    import email.header
    import email.utils
    out = []
    name = p.name[5:-5]
    try:
        c = json.loads(p.read_text(encoding="utf-8"))
        cfg = {"user": c["user"], "app_password": c["app_password"], "imap": c.get("imap_host") or c["host"],
               "imap_port": c.get("imap_port") or 993}
        m = _core.guarded(imaplib.IMAP4_SSL)(cfg["imap"], int(cfg["imap_port"]), timeout=TIMEOUT,
                                             ssl_context=ssl.create_default_context())
    except (OSError, ValueError, KeyError, imaplib.IMAP4.error):
        return out
    try:
        m.login(cfg["user"], cfg["app_password"])
        m.select("INBOX", readonly=True)
        typ, data = m.uid("SEARCH", None, "UNSEEN", "SINCE", since)
        uids = (data[0].split() if typ == "OK" and data and data[0] else [])[-limit:]
        for uid in reversed(uids):
            typ, rows = m.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            raw = next((r[1] for r in rows or [] if isinstance(r, tuple)), b"")
            msg = email.message_from_bytes(raw)

            def dec(v):
                return str(email.header.make_header(email.header.decode_header(v or ""))).strip()
            who, addr = email.utils.parseaddr(dec(msg.get("From")))
            when = email.utils.parsedate_to_datetime(msg["Date"]).timestamp() if msg.get("Date") else 0
            out.append({"id": uid.decode(), "box": name, "from": who or addr, "addr": addr,
                        "subject": dec(msg.get("Subject")),
                        "ts": when, "to": cfg["user"]})
    except (imaplib.IMAP4.error, OSError, ValueError, TypeError):
        pass
    finally:
        try:
            m.logout()
        except (imaplib.IMAP4.error, OSError):
            pass
    return out


def unseen(limit: int = 20, days: int = 14) -> list[dict]:
    """Непрочитанные письма за ``days`` дней по всем ящикам: от кого, тема, время. Только чтение: папка открыта
    ``readonly``, письма берутся ``BODY.PEEK`` — отметку «прочитано» в почте не ставим. Ошибка ящика — пропуск.
    Ящики опрашиваются одновременно (26.12: по очереди выходило 8 с на запрос «Входящих»)."""
    import contextvars
    from concurrent.futures import ThreadPoolExecutor
    since = time.strftime("%d-%b-%Y", time.gmtime(time.time() - days * 86400))
    paths = sorted(key_dir().glob("mail-*.json"))
    if not paths:
        return []
    with ThreadPoolExecutor(max_workers=min(len(paths), 8)) as ex:
        runs = [ex.submit(contextvars.copy_context().run, _unseen_box, p, since, limit) for p in paths]
        out = [x for r in runs for x in r.result()]
    return sorted(out, key=lambda x: -x["ts"])
