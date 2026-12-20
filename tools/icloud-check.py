#!/usr/bin/env python3
# ruff: noqa: E501
"""Проверка входа в iCloud по паролю приложения: Календарь (CalDAV) и Контакты (CardDAV). Запускает владелец сам, в своём
терминале; пароль в чат, журнал и файлы не попадает (читается из стандартного ввода или спрашивается без эха).

    keepassxc-cli show -s -a password ~/Shared/vault/gastech.kdbx <группа>/<название> | \\
        python3 tools/icloud-check.py --user name@icloud.com
    python3 tools/icloud-check.py --user name@icloud.com        # спросит пароль

Что делает: PROPFIND на caldav.icloud.com и contacts.icloud.com → current-user-principal → home-set → список
календарей / адресных книг (RFC 4791, RFC 6352). Печатает только коды ответов и количество найденного. Календарь — контроль:
если он «ОК», а Контакты дают 401, то дело не в пароле, а в самом CardDAV Apple. Только стандартная библиотека, чтение.
Код возврата: 0 — Контакты ОК; 1 — Контакты не ответили как надо; 2 — неверные параметры.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

TIMEOUT = 20
CALDAV = "https://caldav.icloud.com/"
CARDDAV = "https://contacts.icloud.com/"
APPLE_PW = re.compile(r"^[a-z]{4}-?[a-z]{4}-?[a-z]{4}-?[a-z]{4}$")
NS = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:caldav", "cr": "urn:ietf:params:xml:ns:carddav"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def propfind(url: str, auth: str, body: str, depth: str = "0") -> tuple[int, str, str]:
    """→ (код, тело, адрес переадресации). Сеть недоступна — (0, причина, "")."""
    req = urllib.request.Request(url, data=body.encode(), method="PROPFIND", headers={
        "Authorization": "Basic " + auth, "Depth": depth, "Content-Type": "application/xml; charset=utf-8",
        "User-Agent": "gas-pult-icloud-check/1"})
    try:
        with OPENER.open(req, timeout=TIMEOUT) as r:
            return r.status, r.read(400_000).decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as e:
        return e.code, e.read(2000).decode("utf-8", "replace"), e.headers.get("Location") or ""
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return 0, str(getattr(e, "reason", e)), ""


def href(body: str, path: str) -> str:
    try:
        node = ET.fromstring(body).find(path, NS)
    except ET.ParseError:
        return ""
    h = node.find("d:href", NS) if node is not None else None
    return (h.text or "").strip() if h is not None else ""


def probe(root: str, auth: str, kind: str) -> tuple[bool, str]:
    """Один сервер: найти хозяина и домашнюю папку, посчитать календари / адресные книги. → (ок, строка для человека)."""
    ns, home_tag = ("c", "c:calendar-home-set") if kind == "caldav" else ("cr", "cr:addressbook-home-set")
    code, body, loc = propfind(root, auth, '<d:propfind xmlns:d="DAV:"><d:prop><d:current-user-principal/></d:prop></d:propfind>')
    if code == 0:
        return False, f"нет связи с сервером: {body[:120]}"
    if code in (401, 403):
        return False, f"сервер ответил {code}: вход не принят (пароль приложения, Apple ID или доступ к службе)"
    if code in (301, 302, 307, 308) and loc:
        return False, f"сервер переадресует на {urllib.parse.urlsplit(loc).netloc or loc[:60]} — пульт такие адреса не пробует"
    if code not in (200, 207):
        return False, f"неожиданный ответ {code}"
    principal = href(body, "d:response/d:propstat/d:prop/d:current-user-principal")
    if not principal:
        return False, "сервер не назвал владельца (current-user-principal)"
    code, body, _ = propfind(urllib.parse.urljoin(root, principal), auth,
                             f'<d:propfind xmlns:d="DAV:" xmlns:{ns}="{NS[ns]}"><d:prop><{home_tag.split(":")[0]}:'
                             f'{home_tag.split(":")[1]}/></d:prop></d:propfind>')
    if code not in (200, 207):
        return False, f"домашняя папка: ответ {code}"
    home = href(body, f"d:response/d:propstat/d:prop/{home_tag}")
    if not home:
        return False, "нет home-set — это не тот сервер или служба выключена"
    code, body, _ = propfind(urllib.parse.urljoin(root, home), auth,
                             '<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>', "1")
    if code not in (200, 207):
        return False, f"список: ответ {code}"
    n = len(re.findall(r"<(?:\w+:)?(?:calendar|addressbook)\b", body))
    return True, f"найдено: {n}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Проверка iCloud: календарь (CalDAV) и контакты (CardDAV)")
    ap.add_argument("--user", required=True, help="Apple ID (почта)")
    ap.add_argument("--caldav", default=CALDAV, help=argparse.SUPPRESS)       # для тестов
    ap.add_argument("--carddav", default=CARDDAV, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    pw = (sys.stdin.readline() if not sys.stdin.isatty() else getpass.getpass("Пароль приложения Apple: ")).strip()
    pw = pw.lower().replace(" ", "")
    if "@" not in a.user or not APPLE_PW.match(pw):
        print("Нужны Apple ID (почта) и пароль приложения из 16 латинских букв (abcd-efgh-ijkl-mnop). Обычный пароль Apple "
              "не подходит.", file=sys.stderr)
        return 2
    auth = base64.b64encode(f"{a.user}:{pw}".encode()).decode()
    ok_cal, cal = probe(a.caldav, auth, "caldav")
    ok_card, card = probe(a.carddav, auth, "carddav")
    print(f"Календарь (CalDAV, контроль): {'ОК' if ok_cal else 'НЕТ'} — {cal}")
    print(f"Контакты (CardDAV): {'ОК' if ok_card else 'НЕТ'} — {card}")
    if ok_cal and not ok_card:
        print("Календарь отвечает, а Контакты нет: пароль верный, дело в CardDAV iCloud — Контакты по серверу пока не берём.")
    return 0 if ok_card else 1


if __name__ == "__main__":
    sys.exit(main())
