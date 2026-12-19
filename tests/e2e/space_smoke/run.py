#!/usr/bin/env python3
"""Сквозная проверка тестового пространства (владелец 19.12: «нужен системный подход»): ночью и после каждой выкладки.

Синтетическое пространство (не человек): вход участника → новый чат Claude и Gemini → ответ виден в панели → смена
усилия → удаление → возврат → «Прослушать» → напоминание → файл. Только стандартная библиотека; ходит в API панели с
сессией участника (куки из файла, 0600). Красное — код выхода 1, JSON с номером и названием шага в stdout; ``--issue`` —
GitHub issue «Пространство сломано: шаг N — …» (повтор — комментарий в открытый issue). Адрес панели и куки
в отчёт не попадают.

  python tests/e2e/space_smoke/run.py --base https://панель:порт --cookie-file ~/.config/gas-pult/space-smoke.cookie \\
      --space e2e-smoke [--issue] [--only 2,3] [--skip 9]
Куки — строка ``имя=значение`` сессии участника тестового пространства (как её выдаёт вход по приглашению).
Выкладку не держит: запускать в фоне (``tools/space_smoke_after_deploy.sh``, таймер)."""

from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

REPLY_WAIT, POLL = 150, 4          # с: сколько ждём ответ модели и как часто смотрим переписку
WORD = "готово"


class Fail(Exception):
    pass


class Skip(Exception):
    """Шаг не настроен в пространстве (например, нет входа Gemini): не красное, прогон идёт дальше."""


def ts_epoch(v) -> float | None:
    """Время элемента переписки в секундах эпохи. В /api/history ``ts`` — строка «ГГГГ-ММ-ДД ЧЧ:ММ» (UTC, до минуты) или
    ISO; бывает число. Не разобралось (например, «ЧЧ:ММ») — None: сравнение тогда по порядку, не по времени."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v or "").strip().replace("T", " ").rstrip("Z")[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return calendar.timegm(time.strptime(t, fmt))
        except ValueError:
            continue
    return None


MINUTE = 60                            # ``ts`` в журнале — до минуты: раньше нашего вопроса на целую минуту — не ответ


class Smoke:
    def __init__(self, base: str, cookie: str, space: str = "", wait: float = REPLY_WAIT, poll: float = POLL):
        self.base, self.cookie, self.space, self.wait, self.poll = base.rstrip("/"), cookie.strip(), space, wait, poll
        self.chats: dict[str, str] = {}     # название → w созданного чата
        self.folders: dict[str, str] = {}   # название → папка проекта, которую создал чат (для уборки)
        self.ctx: dict = {}

    # ---- HTTP ----
    def call(self, method: str, path: str, body=None, raw: bytes | None = None, headers: dict | None = None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Cookie": self.cookie, "Content-Type": "application/json" if raw is None else "application/octet-stream",
            **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise Fail(f"панель не отвечает ({type(e).__name__})") from None

    def j(self, method: str, path: str, body=None, ok=(200,)):
        st, _, data = self.call(method, path, body)
        try:
            out = json.loads(data.decode() or "null")
        except ValueError:
            out = None
        if st not in ok:
            err = (out or {}).get("error") if isinstance(out, dict) else ""
            raise Fail(f"{method} {path.split('?')[0]} → {st} {str(err)[:160]}".strip())
        return out

    # ---- шаги ----
    def s_login(self):
        me = self.j("GET", "/api/meta")
        sp = (me or {}).get("space") or {}
        if not sp:
            raise Fail("вход есть, но пространства нет в /api/meta (куки не участника?)")
        if self.space and sp.get("slug") != self.space:
            raise Fail("вошли не в тестовое пространство")

    def new_chat(self, name: str, profile: str):
        out = self.j("POST", "/api/new", {"name": name, "profile": profile})
        w = (out or {}).get("w") or (out or {}).get("id")
        if not w:
            raise Fail(f"/api/new не вернул окно: {str(out)[:120]}")
        self.chats[name] = w
        if (out or {}).get("folder"):
            self.folders[name] = out["folder"]
        return w

    def say(self, w: str, text: str):
        self.j("POST", "/api/send", {"w": w, "text": text, "id": uuid.uuid4().hex[:12]})

    def wait_reply(self, w: str, needle: str, after: int = 0) -> dict:
        end = time.monotonic() + self.wait
        while time.monotonic() < end:
            h = self.j("GET", f"/api/history?w={w}") or {}
            items = h.get("items") or []
            last_user = max((n for n, x in enumerate(items) if x.get("role") == "user"), default=-1)
            for n, it in enumerate(items):
                said = str(it.get("text", "")).lower()
                if it.get("role") != "assistant" or needle not in said:
                    continue
                t = ts_epoch(it.get("ts"))
                if not after or (t + MINUTE >= after if t is not None else n > last_user):   # время или порядок
                    return it
            time.sleep(self.poll)
        raise Fail(f"ответа со словом «{needle}» нет за {int(self.wait)} с")

    def s_chat_claude(self):
        w = self.new_chat("smoke-claude", "claude")
        self.ctx["since"] = int(time.time()) - 5
        self.say(w, f"Проверка пульта. Ответь одним словом: {WORD}.")

    def s_reply_claude(self):
        self.ctx["reply_claude"] = self.wait_reply(self.chats["smoke-claude"], WORD)

    def gemini_listed(self) -> bool:
        """Есть ли Gemini среди поставщиков пространства (``/api/space/models`` — то, что человеку можно запустить).
        Список не получили — не знаем: True, пусть решает сам запуск чата."""
        try:
            d = self.j("GET", "/api/space/models") or {}
        except Fail as e:
            if "→ 403" in str(e):         # участнику список закрыт — поломка прав (проверка идёт как амбассадор)
                raise
            return True
        return any(isinstance(p, dict) and p.get("id") == "antigravity" for p in d.get("profiles") or [])

    def s_chat_gemini(self):
        if not self.gemini_listed():      # вход делает владелец своим Google; пока его нет — «не настроено», не красное
            raise Skip("не настроено: Gemini в пространстве не подключён")
        try:
            w = self.new_chat("smoke-gemini", "antigravity")
        except Fail as e:                # входа Gemini в пространстве нет — не поломка пульта, а «не настроено»
            if NO_GEMINI.search(str(e)):
                raise Skip("не настроено: вход Gemini") from None
            raise
        self.say(w, f"Проверка пульта. Ответь одним словом: {WORD}.")
        self.wait_reply(w, WORD)

    def s_effort(self):
        w = self.chats["smoke-claude"]
        self.j("POST", "/api/effort", {"w": w, "level": "low"})
        lst = self.j("GET", "/api/sessions") or {}
        wins = lst.get("sessions") if isinstance(lst, dict) else lst
        mine = next((x for x in wins or [] if x.get("id") == w), None)
        if mine is None:
            raise Fail("чата нет в списке сессий после смены усилия")
        if "effort" in mine and str(mine["effort"]).lower() not in ("low", "низкое", "низкий"):
            raise Fail(f"усилие не сменилось: {mine['effort']}")

    def s_delete(self):
        # Gemini не настроен — удаляем запасной чат, а не чат Claude (он нужен следующим шагам)
        w = self.chats.get("smoke-gemini") or self.new_chat("smoke-trash", "claude")
        self.j("POST", "/api/chat/delete", {"w": w})
        tr = self.j("GET", "/api/space/sessions") or {}
        if not (tr.get("chat_trash") or tr.get("trash")):
            raise Fail("после удаления в корзине пусто")
        self.ctx["trash"] = (tr.get("chat_trash") or tr.get("trash"))[0]

    def s_restore(self):
        t = self.ctx["trash"]
        self.j("POST", "/api/chat/restore", {"id": t.get("id") or t.get("folder")})
        tr = self.j("GET", "/api/space/sessions") or {}
        key = t.get("id") or t.get("folder")
        if any((x.get("id") or x.get("folder")) == key for x in tr.get("chat_trash") or []):
            raise Fail("чат остался в корзине после возврата")

    def s_listen(self):
        it = self.ctx.get("reply_claude") or {}
        w, msg = self.chats["smoke-claude"], it.get("id") or it.get("i") or 0
        st, _, data = self.call("GET", f"/api/tts?w={w}&msg={msg}&full=1")
        if st != 200 or len(data) < 1000:
            raise Fail(f"«Прослушать»: код {st}, звука {len(data)} байт")

    def s_remind(self):
        w = self.chats["smoke-claude"]
        self.say(w, "Напомни через 2 минуты: проверка пульта. Ответь одним словом: напоминание.")
        self.wait_reply(w, "напоминан")

    def s_file(self):
        w = self.chats["smoke-claude"]
        body = f"smoke {uuid.uuid4().hex}".encode()
        st, _, _ = self.call("POST", f"/api/space/upload?w={w}", raw=body, headers={"X-File-Name": "smoke.txt"})
        if st != 200:
            raise Fail(f"загрузка файла → {st}")
        files = self.j("GET", f"/api/space/files?w={w}") or {}
        if "smoke.txt" not in json.dumps(files, ensure_ascii=False):
            raise Fail("файл загружен, но его нет в списке")

    def cleanup(self):
        """Свои следы — в корзину теми же адресами, что у человека: проект (папка и чаты — на 30 дней), а чат без
        своей папки — отдельно. Чужого не трогаем: только то, что создал этот прогон."""
        for name, w in list(self.chats.items()):
            try:
                if folder := self.folders.get(name):
                    self.call("POST", "/api/project/delete", body={"id": f"s:{self.space}:{folder}", "mode": "all"})
                else:
                    self.call("POST", "/api/chat/delete", body={"w": w})
            except Fail:
                pass


NO_GEMINI = re.compile(r"вход|login|не открыт|не установлен|не настро|поставщик|antigravity|gemini", re.I)


STEPS = [
    ("вход участника", "s_login"), ("новый чат Claude", "s_chat_claude"),
    ("ответ Claude виден в панели", "s_reply_claude"),
    ("новый чат Gemini и ответ", "s_chat_gemini"), ("смена усилия", "s_effort"), ("удаление чата", "s_delete"),
    ("возврат чата", "s_restore"), ("«Прослушать»", "s_listen"), ("напоминание", "s_remind"), ("файл", "s_file")]


def run(sm: Smoke, only: set[int] | None = None, skip: set[int] = frozenset()) -> dict:
    results, failed = [], None
    for n, (name, fn) in enumerate(STEPS, 1):
        if (only and n not in only) or n in skip:
            results.append({"n": n, "name": name, "state": "пропущен"})
            continue
        if failed:
            results.append({"n": n, "name": name, "state": "не запускался"})
            continue
        t0 = time.monotonic()
        try:
            getattr(sm, fn)()
            results.append({"n": n, "name": name, "state": "ok", "sec": round(time.monotonic() - t0, 1)})
        except Skip as e:                # «не настроено» — не красное, следующие шаги идут
            results.append({"n": n, "name": name, "state": str(e)})
        except Fail as e:
            failed = {"n": n, "name": name, "why": str(e)}
            results.append({**failed, "state": "красный", "sec": round(time.monotonic() - t0, 1)})
        except Exception as e:           # ошибка самого прогона — тоже красное, с названием шага
            failed = {"n": n, "name": name, "why": f"сбой проверки: {type(e).__name__}: {str(e)[:120]}"}
            results.append({**failed, "state": "красный"})
    sm.cleanup()
    return {"ok": failed is None, "failed": failed, "steps": results}


def shot(base: str, cookie: str, folder: Path, name: str) -> str:
    """Снимок панели (390 px) под сессией участника при красном шаге — в папку проверки; вернёт имя файла или «».
    Нужен Playwright с Chromium (``pip install playwright``); нет — проверка не падает, снимка просто нет."""
    try:
        from playwright.sync_api import sync_playwright
        key, _, val = cookie.partition("=")
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / name
        with sync_playwright() as p:
            br = p.chromium.launch(headless=True)
            ctx = br.new_context(viewport={"width": 390, "height": 844})
            ctx.add_cookies([{"name": key.strip(), "value": val.strip(), "url": base}])
            page = ctx.new_page()
            page.goto(base + "/", wait_until="networkidle", timeout=30000)
            page.screenshot(path=str(file))
            br.close()
        return name
    except Exception:         # нет браузера, панель недоступна — снимок необязателен
        return ""


def issue(report: dict) -> str:
    """GitHub issue «Пространство сломано: шаг N — …»; повтор того же шага — комментарий в открытый issue."""
    f = report["failed"]
    label = "пространство-сломано"
    title = f"Пространство сломано: шаг {f['n']} — {f['name']}"
    lines = [f"- {s['n']}. {s['name']}: {s['state']}" + (f" ({s['why']})" if s.get("why") else "")
             for s in report["steps"]]
    body = "Ночная проверка или проверка после выкладки тестового пространства упала.\n\n" + "\n".join(lines)
    if report.get("shot"):
        body += f"\n\nСнимок экрана (390 px, сессия участника): файл `{report['shot']}` в папке проверки на сервере."
    subprocess.run(["gh", "label", "create", label, "--color", "B60205",
                    "--description", "Сквозная проверка пространства"], capture_output=True)
    found = subprocess.run(["gh", "issue", "list", "--label", label, "--state", "open", "--limit", "50", "--json",
                            "number,title", "--jq", f'[.[]|select(.title=="{title}")][0].number // empty'],
                           capture_output=True, text=True).stdout.strip()
    if found:
        subprocess.run(["gh", "issue", "comment", found, "--body", "Снова красное.\n\n" + body], check=False)
        return f"комментарий в #{found}"
    out = subprocess.run(["gh", "issue", "create", "--label", label, "--title", title, "--body", body],
                         capture_output=True, text=True)
    return out.stdout.strip() or out.stderr.strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", default=os.environ.get("GAS_SMOKE_BASE", ""))
    ap.add_argument("--cookie-file", default=os.environ.get("GAS_SMOKE_COOKIE_FILE", ""))
    ap.add_argument("--space", default=os.environ.get("GAS_SMOKE_SPACE", ""))
    ap.add_argument("--issue", action="store_true")
    ap.add_argument("--shot-dir", default=os.environ.get("GAS_SMOKE_SHOT_DIR", ""))
    ap.add_argument("--only", default="")
    ap.add_argument("--skip", default="")
    a = ap.parse_args(argv)
    if not a.base or not a.cookie_file:
        print("нужны --base и --cookie-file", file=sys.stderr)
        return 2
    cf = Path(a.cookie_file).expanduser()
    if cf.stat().st_mode & 0o077:
        print("файл с куки должен быть 0600", file=sys.stderr)
        return 2
    parse = lambda s: {int(x) for x in s.split(",") if x.strip()}      # noqa: E731
    cookie = cf.read_text().strip()
    rep = run(Smoke(a.base, cookie, a.space), parse(a.only) or None, parse(a.skip))
    if not rep["ok"] and a.shot_dir:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        rep["shot"] = shot(a.base, cookie, Path(a.shot_dir).expanduser(), f"step{rep['failed']['n']}-{stamp}.png")
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    if not rep["ok"] and a.issue:
        print(issue(rep), file=sys.stderr)
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
