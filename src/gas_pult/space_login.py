"""Сторож выпавшего входа в окнах пространств (штаб 19.12, GAS-127: «выпавший вход — восстанавливать самим»).

Окно пространства с Claude на подписке (профиль «claude») показывает «Login expired» / «Please run /login» — человек
остаётся без ответа. Раз в минуту (``digest_loop`` бота) сторож смотрит экраны окон каждого пространства; нашёл — то же
окно перезапускается на запасном профиле пространства с ключом API (тот же механизм, что ``tenants.usable_profile``,
#728) с ``--resume`` того же разговора. Входа нет и ключа нет — владельцу одна строка «в пространстве X выпал вход,
ключа нет», без повторов, пока окно не оправится.

Чужой вход и подписки сторож не берёт и не копирует: только профили, файл настроек которых уже лежит в пространстве
(``pult-tenant key``). Окно с профилем API (не «claude») не трогает. Без цикла: окно — не чаще раза за ``COOLDOWN``.
"""

from __future__ import annotations

import re
import shlex
import time

from gas_pult import fallback, tenants, transcripts

EXPIRED = re.compile(r"Login expired|Please run /login|Not logged in|OAuth token (?:has )?expired", re.I)
TAIL = 15                    # смотрим последние строки экрана: старое сообщение выше — не повод
COOLDOWN = 600               # окно перезапускаем не чаще раза за 10 минут


def expired(lines: list[str]) -> bool:
    return bool(EXPIRED.search("\n".join(lines[-TAIL:])))


class Watch:
    """Память сторожа (в процессе бота): что уже перезапускали и о чём уже сказали владельцу."""

    def __init__(self, say=print, clock=time.time, have=None, tmux_of=None):
        self.say, self.clock = say, clock
        self.have = have or tenants.have_profiles
        self.tmux_of = tmux_of or tenants.tmux_of
        self.done: dict[tuple, float] = {}       # (пространство, окно) → когда перезапускали
        self.told: set[tuple] = set()            # (пространство, окно) — владельцу уже сказали, пока не оправится

    def tick(self) -> list[str]:
        """Обход всех пространств. Возвращает строки, отправленные владельцу."""
        out: list[str] = []
        if not tenants.enabled():
            return out
        for slug in tenants.slugs():
            try:
                out += self.space(slug)
            except (RuntimeError, ValueError, OSError) as e:       # один сбой не мешает остальным
                print(f"вход в пространстве {slug}:", e, flush=True)
        return out

    def space(self, slug: str) -> list[str]:
        t = tenants.load(slug)
        if not t or not tenants.ready(slug):
            return []
        tm = self.tmux_of(slug)
        out, alive = [], set()
        for w in tm.windows():
            if w.get("harness") != "claude" or (w.get("profile") or "claude") != "claude":
                continue
            key = (slug, w["id"])
            alive.add(key)
            if not expired(tm.screen(w["id"])):
                self.told.discard(key)                              # оправилось — в следующий раз скажем снова
                continue
            if self.clock() - self.done.get(key, 0) < COOLDOWN or key in self.told:
                continue
            line = self.restart(slug, t, tm, w, key)
            if line:
                out.append(line)
                self.say(line)
        self.told = {k for k in self.told if k[0] != slug or k in alive}
        return out

    def restart(self, slug: str, t: dict, tm, w: dict, key: tuple) -> str | None:
        have = self.have(slug)
        if have is None:                                            # проверить не вышло — не гадаем
            return None
        title = t.get("title") or slug
        prof, notice = "", ""
        try:
            prof, notice = tenants.usable_profile(t, "", {p for p in have if p != "claude"})
        except RuntimeError:
            pass
        if not prof or prof == "claude":
            self.told.add(key)
            return (f"В пространстве {title} выпал вход Claude, ключа API для запасного профиля нет — "
                    f"окно «{w['name']}» ждёт")
        sid = w.get("sid") or ""
        cmd = (tenants.with_notice(tenants.command(t, profile=prof), notice) + transcripts.resume_args(sid)
               + " " + shlex.quote(fallback.go_note(fallback.name(prof))))
        self.done[key] = self.clock()
        tm.respawn(w["id"], w["path"], cmd, mark=prof)
        return (f"В пространстве {title} выпал вход Claude — окно «{w['name']}» переведено на {fallback.name(prof)}, "
                "разговор продолжается")
