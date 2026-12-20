"""Напоминания в пространстве клиента (продолжение ``reminders.py``, 15.12): «Напомни завтра в десять …» —
агент пространства ставит напоминание, пульт присылает его в срок людям этого пространства.

Пространство — отдельный пользователь Linux в песочнице (docs/TENANTS.md): задачи пульта ему не видны, а пульт не
может писать в его папку. Поэтому:

- **В пространстве** — команда ``napomni`` (``~/.local/bin/napomni``, только стандартная библиотека): это текст
  ``reminders.py`` и маленький разбор команд ниже (``CLI``). Напоминания — в ``~/.lagoda/reminders.json`` (0600) внутри
  пространства, под файловым замком. Агент ставит, переносит, отменяет и смотрит их сам — и в новом диалоге:
  «Что у меня по террасе?» → ``napomni list терраса``. Подсказка агенту — блок в ``CLAUDE.md`` папки Claude.
- **Пульт** (бот, раз в минуту): одна команда от имени пространства (``tmux run-shell``, как ``space_sessions``) —
  ``napomni due``: та внутри пространства под замком отмечает наступившие напоминания отправленными и печатает их.
  Пульт шлёт их людям этого пространства (``people.json``, поле ``tenant``) — каждому по его каналам. Отметка ставится
  до отправки: напоминание не придёт дважды. Команды ещё нет или она старая — пульт ставит её сам и повторяет.

Другим людям напоминание ничего не отправляет; владельцу пульта — тоже нет (это личное пространство человека).
"""

from __future__ import annotations

import json
import re
import secrets
import shlex
import subprocess
from pathlib import Path

from gas_pult import reminders, space_sessions, tenants

VERSION = 2
TAG = "GPREM:"
BIN = "$HOME/.local/bin/napomni"
HINT_BEGIN, HINT_END = "<!-- lagoda:napomni -->", "<!-- /lagoda:napomni -->"
HINT = f"""{HINT_BEGIN}
## Напоминания (Лагода)
- «Напомни …» — команда `napomni "что сделать" --at "ГГГГ-ММ-ДД ЧЧ:ММ"` (личное — ещё `--personal`). Время — по поясу
  человека: не знаешь пояс — спроси один раз и запиши `napomni tz Europe/Moscow`.
- Неясно время («утром», «на днях») или о ком речь (два Саши) — сначала уточни. Людям ничего не пиши: напоминание
  приходит только самому человеку.
- После постановки повтори точную дату и время из ответа команды.
- «Что у меня по …?» — `napomni list <слово>`; перенести — `napomni move <id> --at "…"`;
  отменить — `napomni cancel <id>`.
{HINT_END}"""

# Разбор команд — дописывается к тексту reminders.py: вместе это и есть ``napomni`` в пространстве.
CLI = r'''

# ---------- napomni: команда пространства (space_remind.py) ----------
import argparse as _ap
import fcntl as _fcntl
import json as _json
import os as _os
import secrets as _secrets
import sys as _sys
import time as _time

VERSION = __VERSION__
HOME = _os.path.expanduser("~/.lagoda")
FILE, SETTINGS = _os.path.join(HOME, "reminders.json"), _os.path.join(HOME, "settings.json")


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            d = _json.load(f)
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(path, data):
    _os.makedirs(HOME, mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = _os.open(tmp, _os.O_WRONLY | _os.O_CREAT | _os.O_TRUNC, 0o600)
    with _os.fdopen(fd, "w", encoding="utf-8") as f:
        _json.dump(data, f, ensure_ascii=False, indent=1)
    _os.replace(tmp, path)


class _Lock:
    def __enter__(self):
        _os.makedirs(HOME, mode=0o700, exist_ok=True)
        self.f = open(_os.path.join(HOME, ".lock"), "a")
        _fcntl.flock(self.f, _fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        _fcntl.flock(self.f, _fcntl.LOCK_UN)
        self.f.close()


def _tz(arg):
    name = arg or _read(SETTINGS, {}).get("tz") or ""
    zone(name)                                     # неизвестный пояс — ValueError
    return name or server_tz_name()


def _line(t):
    mark = " · не доставлено" if t.get("delivery") == "failed" else " · отправлено" if t.get("reminded_at") else ""
    return f"{t['id']}  {short(t)}  {t['title']}" + (" · личное" if t.get("scope") == "personal" else "") + mark


def _find(items, tid):
    t = next((x for x in items if x["id"] == tid and x.get("status") != "done"), None)
    if not t:
        raise ValueError(f"напоминания {tid} нет — посмотрите napomni list")
    return t


def main(argv=None):
    p = _ap.ArgumentParser(prog="napomni", description="Напоминания Лагоды: приходят человеку в срок.")
    p.add_argument("args", nargs="*", help="что напомнить | list [слово] | move <id> | cancel <id> | tz <пояс>")
    p.add_argument("--at", default="", help="ГГГГ-ММ-ДД ЧЧ:ММ по поясу человека")
    p.add_argument("--tz", default="", help="пояс, например Europe/Moscow (по умолчанию — napomni tz)")
    p.add_argument("--personal", action="store_true", help="личное")
    p.add_argument("--work", action="store_true", help="рабочее")
    a = p.parse_args(argv)
    cmd = a.args[0] if a.args else "list"
    try:
        if cmd == "due":                           # для пульта: отметить наступившие и отдать их
            with _Lock():
                items, now = _read(FILE, []), datetime.now().astimezone()
                ready = {t["id"] for t in due(items, now)}
                for t in items:
                    if t["id"] in ready:
                        t["reminded_at"] = _time.time()
                if ready:
                    _write(FILE, items)
            sent = [{"id": t["id"], "text": message(t, now)} for t in items if t["id"] in ready]
            print("GPREM:" + _json.dumps({"v": VERSION, "sent": sent}, ensure_ascii=False))
            return 0
        if cmd == "undelivered":                   # пульт: ни один канал не донёс — не «отправлено», а «не доставлено»
            with _Lock():
                items, ids = _read(FILE, []), set(a.args[1:])
                for t in items:
                    if t["id"] in ids:
                        t["delivery"] = "failed"
                _write(FILE, items)
            print("GPREM:" + _json.dumps({"ok": True, "n": len(ids)}))
            return 0
        if cmd == "version":
            print("GPREM:" + _json.dumps({"v": VERSION}))
            return 0
        if cmd == "tz":
            if len(a.args) < 2:
                print("пояс: " + _tz(""))
                return 0
            zone(a.args[1])
            with _Lock():
                _write(SETTINGS, {**_read(SETTINGS, {}), "tz": a.args[1]})
            print("пояс записан: " + a.args[1])
            return 0
        if cmd == "list":
            word = " ".join(a.args[1:]).lower()
            stems = [w[:max(4, len(w) - 2)] for w in word.split()]   # «терраса» найдёт «по летней террасе»
            live = [t for t in _read(FILE, []) if t.get("status") != "done"
                    and all(x in t["title"].lower() for x in stems)]
            live.sort(key=lambda t: when(t))
            print("\n".join(_line(t) for t in live) or ("ничего не найдено" if word else "напоминаний нет"))
            return 0
        if cmd in ("move", "cancel"):
            if len(a.args) < 2:
                raise ValueError(f"нужен id: napomni {cmd} <id>")
            with _Lock():
                items = _read(FILE, [])
                t = _find(items, a.args[1])
                if cmd == "cancel":
                    t["status"] = "done"
                else:
                    if not a.at:
                        raise ValueError("новое время: --at \"ГГГГ-ММ-ДД ЧЧ:ММ\"")
                    t.update(remind_at=normalize(a.at), tz=_tz(a.tz or t.get("tz")))
                    if not in_future(t):
                        raise ValueError(f"это время уже прошло: {human(t)} — уточните дату и время")
                    t.pop("reminded_at", None)
                _write(FILE, items)
            print(("отменено: " if cmd == "cancel" else "перенесено, напомню: ") +
                  (t["title"] if cmd == "cancel" else human(t)))
            return 0
        title = " ".join(" ".join(a.args).split())
        if not a.at:
            raise ValueError("когда напомнить: --at \"ГГГГ-ММ-ДД ЧЧ:ММ\"")
        t = {"title": title[:200], "remind_at": normalize(a.at), "tz": _tz(a.tz), "status": "todo",
             "scope": "personal" if a.personal else "work" if a.work else ""}
        if not t["scope"]:
            t.pop("scope")
        check(t)
        if not in_future(t):
            raise ValueError(f"это время уже прошло: {human(t)} — уточните дату и время")
        with _Lock():
            items = _read(FILE, [])
            old = next((x for x in items if same(x, t)), None)
            if not old:
                t.update(id=_secrets.token_hex(3), created=_time.time())
                items.append(t)
                _write(FILE, items)
        x = old or t
        print(("уже стоит, новое не создал: " if old else "напомню: ") + human(x) +
              (" · личное" if x.get("scope") == "personal" else "") + f" · id {x['id']}")
        return 0
    except ValueError as e:
        print("не записал: " + str(e), file=_sys.stderr)
        return 2


if __name__ == "__main__":
    _sys.exit(main())
'''


def source() -> str:
    """Текст ``napomni``: ``reminders.py`` целиком + разбор команд (одна правда о времени и дублях)."""
    base = Path(reminders.__file__).read_text(encoding="utf-8")
    return "#!/usr/bin/env python3\n" + base + CLI.replace("__VERSION__", str(VERSION))


# Установка внутри пространства: файл команды и блок подсказки в CLAUDE.md его папки Claude (без дублей блока).
INSTALL = r"""
import json, os, sys
p = json.load(sys.stdin)
b = os.path.expanduser("~/.local/bin")
os.makedirs(b, mode=0o700, exist_ok=True)
tmp = os.path.join(b, ".napomni.tmp")
with open(tmp, "w", encoding="utf-8") as f:
    f.write(p["src"])
os.chmod(tmp, 0o700)
os.replace(tmp, os.path.join(b, "napomni"))
cfg = os.environ.get("CLAUDE_CONFIG_DIR") or p["claude"]
md = os.path.join(cfg, "CLAUDE.md")
try:
    text = open(md, encoding="utf-8").read()
except OSError:
    text = ""
a, z = p["begin"], p["end"]
if a in text and z in text:
    text = text[:text.index(a)] + p["hint"] + text[text.index(z) + len(z):]
else:
    text = (text.rstrip() + "\n\n" if text.strip() else "") + p["hint"] + "\n"
with open(md + ".tmp", "w", encoding="utf-8") as f:
    f.write(text)
os.chmod(md + ".tmp", 0o600)
os.replace(md + ".tmp", md)
print("GPREM:" + json.dumps({"ok": True}))
"""


# Часовой пояс человека → настройка napomni его пространства (``~/.lagoda/settings.json``): то же, что ``napomni tz``.
SET_TZ = r"""
import json, os, sys
f = os.path.expanduser("~/.lagoda/settings.json")
os.makedirs(os.path.dirname(f), mode=0o700, exist_ok=True)
try:
    d = json.load(open(f, encoding="utf-8"))
    d = d if isinstance(d, dict) else {}
except (OSError, ValueError):
    d = {}
d["tz"] = sys.argv[1]
tmp = f + ".tmp"
with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
    json.dump(d, fh, ensure_ascii=False)
os.replace(tmp, f)
print("GPREM:" + json.dumps({"ok": True}))
"""


def set_tz(slug: str, tz: str, timeout: int = 30) -> bool:
    """Поставить часовой пояс в napomni пространства (от имени его пользователя). Пояс — только из справочника."""
    from gas_pult.people import check_zone
    tz = check_zone(tz)
    if not tz:
        return False
    out = space_sessions.sh(slug, f"python3 -c {shlex.quote(SET_TZ)} {shlex.quote(tz)}", timeout=timeout)
    return bool(_parse(out).get("ok"))


AT = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}")


def add(slug: str, title: str, at: str, tz: str = "", personal: bool = False, timeout: int = 30) -> str:
    """Поставить напоминание в ``napomni`` пространства (кнопка «В напоминание…» у сообщения; та же команда, что у
    агента, — один путь на людей и агента). ``at`` — «ГГГГ-ММ-ДД ЧЧ:ММ» по поясу человека, ``tz`` — его пояс из настроек
    (только из справочника; пусто — пояс, записанный в пространстве). Команды нет — ставим сами. Время прошло и прочие
    отказы ``napomni`` — ``ValueError`` с его текстом. Возвращает его ответ («напомню: …»)."""
    from gas_pult.people import check_zone
    title = " ".join(str(title or "").split())[:200]
    at = str(at or "").strip().replace("T", " ")
    if not title:
        raise ValueError("нечего напоминать — в сообщении нет текста")
    if not AT.fullmatch(at):
        raise ValueError("когда напомнить: ГГГГ-ММ-ДД ЧЧ:ММ")
    zone = check_zone(tz) if tz else ""
    if "NO" in space_sessions.sh(slug, f'[ -x "{BIN}" ] && echo OK || echo NO', timeout=timeout).split():
        install(slug, timeout)
    cmd = f'"{BIN}" {shlex.quote(title)} --at {shlex.quote(at)}' + (f" --tz {shlex.quote(zone)}" if zone else "") \
        + (" --personal" if personal else "")
    try:
        out = space_sessions.sh(slug, cmd, timeout=timeout)
    except RuntimeError as e:
        raise ValueError(str(e).removeprefix("не записал: ")) from None
    return out.strip().splitlines()[-1] if out.strip() else "напомню"


def _parse(out: str) -> dict:
    line = next((x for x in reversed(out.splitlines()) if x.startswith(TAG)), "")
    try:
        return json.loads(line[len(TAG):]) if line else {}
    except ValueError:
        return {}


def install(slug: str, timeout: int = 30) -> dict:
    """Поставить ``napomni`` и подсказку агенту в пространство: данные — через буфер tmux, не в строке команды."""
    from gas_pult import space_mcp
    tm = tenants.tmux_of(slug)
    tm.ensure_session()
    buf = "gp-rem-" + secrets.token_hex(8)
    data = json.dumps({"src": source(), "hint": HINT, "begin": HINT_BEGIN, "end": HINT_END,
                       "claude": str(tenants.paths(slug)["claude"])}, ensure_ascii=False)
    try:
        r = subprocess.run([*tm.tmux, "load-buffer", "-b", buf, "-"], input=data, capture_output=True, text=True,
                           timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError("пространство не ответило")
        t = " ".join(shlex.quote(x) for x in space_mcp._inner(tm))
        b = shlex.quote(buf)
        out = space_sessions.sh(slug, f"{t} save-buffer -b {b} - | python3 -c {shlex.quote(INSTALL)}; r=$?; "
                                      f"{t} delete-buffer -b {b} 2>/dev/null; exit $r", timeout=timeout)
    finally:
        subprocess.run([*tm.tmux, "delete-buffer", "-b", buf], capture_output=True, timeout=10)
    res = _parse(out)
    if not res.get("ok"):
        raise RuntimeError("napomni не встал в пространство")
    return res


def collect(slug: str, timeout: int = 30) -> list[dict]:
    """Наступившие напоминания пространства — уже отмеченные отправленными внутри него. Команды нет или она старая —
    поставить и спросить ещё раз (один раз)."""
    for attempt in (0, 1):
        out = space_sessions.sh(slug, f'if [ -x "{BIN}" ]; then "{BIN}" due; else echo \'{TAG}{{"v": 0}}\'; fi',
                                timeout=timeout)
        res = _parse(out)
        if int(res.get("v") or 0) >= VERSION:
            return [x for x in res.get("sent") or [] if isinstance(x, dict) and x.get("text")]
        if attempt == 0:
            install(slug, timeout)
    raise RuntimeError("napomni в пространстве не отвечает")


def mark_undelivered(slug: str, ids: list[str], timeout: int = 30) -> bool:
    """Ни один канал (Telegram, телефон) не донёс напоминания ``ids``: в ``napomni`` пространства это «не доставлено», а
    не «отправлено» (``napomni list`` покажет честно). Старая команда (версия 1) — переустановить и повторить раз."""
    ids = [i for i in ids if re.fullmatch(r"[0-9a-f]{4,12}", str(i))]
    if not ids:
        return False
    for attempt in (0, 1):
        out = space_sessions.sh(slug, f'"{BIN}" undelivered ' + " ".join(ids), timeout=timeout)
        if _parse(out).get("ok"):
            return True
        if attempt == 0:
            install(slug, timeout)
    return False


def people_of(ppl) -> dict[str, list[dict]]:
    """Пространство → его люди (любая роль, поле ``tenant``): им и приходят напоминания пространства."""
    out: dict[str, list[dict]] = {}
    for p in ppl.list():
        if p.get("tenant") and p.get("id"):
            out.setdefault(p["tenant"], []).append(p)
    return out
