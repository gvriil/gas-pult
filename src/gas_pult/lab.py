"""Режим владельца: свои тестовые профили на своих подписках (владелец 17.12, docs/OWNER-LAB.md).

Владелец сам пишет от лица «сотрудника», «руководителя», «клиента» — с разных аккаунтов, браузеров и устройств. Человек
за всеми профилями один: роль профиля не меняет того, кто платит за подписку и отвечает за действия. Профиль — это имя,
роль и то, что ему открыто (``WHAT``). Войти под ним — по его ссылке (браузер, Telegram) или с его аккаунта в группе.

Настоящим другим людям — обычные фокус-ссылки, пространства и роли: этот режим их прав не меняет.

Хранение — ``<data>/lab.json`` (0600): ``{"on", "by", "at", "profiles": {id: {name, role, open, tg, until, at, off}}}``.
Включает и выключает владелец: ``gas-pult lab on|off`` или «Настройки» → «Тестовые профили». Запрет на весь сервер —
``owner_lab_mode = false`` в config.toml. Права считаются на каждый запрос: выключили или отозвали — действует сразу,
переписка остаётся.
"""

from __future__ import annotations

import secrets
import time
from pathlib import Path

from gas_pult import chatmcp, fallback, store

FILE, CHAT_MCP = "lab.json", "chat-mcp.json"
SUBS = ("claude", "codex", "antigravity")             # подписки владельца
WHAT = {"claude": "Claude", "codex": "Codex", "antigravity": "Antigravity",
        "auto": "Авто", "more": "Другие модели", "groups": "Группы Telegram", "tools": "Инструменты"}
ABOUT = {"claude": "Claude Code на вашей подписке", "codex": "Codex на вашей подписке ChatGPT",
         "antigravity": "Antigravity под вашим входом Google",
         "auto": "Пульт сам берёт доступную модель, а когда у Claude или Codex кончился лимит — продолжает на другой",
         "more": "Модели по ключу API: OpenRouter, GLM и другие. Они платные — только по выбору в чате",
         "groups": "На вопросы с аккаунтов профиля бот в группе отвечает по подписке",
         "tools": "Поиск в интернете и документация — для новых и перезапущенных чатов. Ваши почта, Диск и Telegram "
                  "профилю не видны никогда"}
DEFAULT = ("claude", "codex", "antigravity", "auto", "groups", "tools")       # платное — только явно
NAME_MAX, ROLE_MAX, TG_MAX, MAX = 60, 60, 5, 50
DEVICES = 10                                          # устройств на ссылку профиля: все — владельца


def _clean(s, limit: int) -> str:
    return " ".join(str(s or "").split())[:limit]


class Lab:
    """Режим и профили. ``allowed`` — ``owner_lab_mode`` из config.toml: ``False`` запрещает режим на сервере."""

    def __init__(self, data: Path, allowed: bool = True):
        self.file, self.allowed = Path(data) / FILE, bool(allowed)

    def read(self) -> dict:
        return store.load(self.file)

    def on(self) -> bool:
        return self.allowed and self.read().get("on") is True

    def switch(self, on: bool, by=None) -> bool:
        """Включить или выключить. Профили и переписка остаются."""
        if on and not self.allowed:
            raise ValueError("режим запрещён на этом сервере: owner_lab_mode = false в config.toml")
        with store.locked(self.file):
            d = self.read()
            d.update(on=bool(on), by=by, at=int(time.time()))
            store.save(self.file, d, ensure_ascii=False)
        return bool(on)

    # ---------- профили ----------
    @staticmethod
    def live(p: dict | None, now: float | None = None) -> bool:
        until = (p or {}).get("until") or 0
        return bool(p) and not p.get("off") and (not until or (time.time() if now is None else now) < until)

    def profiles(self) -> list[dict]:
        ps = self.read().get("profiles") or {}
        return sorted(({**p, "id": k, "live": self.live(p)} for k, p in ps.items()), key=lambda p: p.get("at") or 0)

    def profile(self, pid: str) -> dict | None:
        p = (self.read().get("profiles") or {}).get(str(pid or ""))
        return {**p, "id": str(pid)} if p else None

    def put(self, b: dict, pid: str = "") -> dict:
        """Новый профиль или правка прежнего: меняются только поля, которые пришли."""
        with store.locked(self.file):
            d = self.read()
            ps = d.setdefault("profiles", {})
            if pid and pid not in ps:
                raise LookupError("профиля нет")
            if not pid and len(ps) >= MAX:
                raise ValueError(f"профилей уже {MAX}")
            p = ps.get(pid) or {"open": list(DEFAULT), "tg": [], "role": "", "until": 0, "at": int(time.time())}
            if "name" in b or not pid:
                p["name"] = _clean(b.get("name"), NAME_MAX)
                if not p["name"]:
                    raise ValueError("дайте профилю имя")
                if any(k != pid and x["name"].casefold() == p["name"].casefold() for k, x in ps.items()):
                    raise ValueError("профиль с таким именем уже есть")
            if "role" in b:
                p["role"] = _clean(b["role"], ROLE_MAX)
            if "open" in b:
                if not isinstance(b["open"], list) or set(b["open"]) - set(WHAT):
                    raise ValueError("что открыто — список: " + ", ".join(WHAT))
                p["open"] = [x for x in WHAT if x in b["open"]]
            if "tg" in b:
                p["tg"] = self._accounts(b["tg"], pid, ps)
            if "until" in b:
                p["until"] = max(0, int(b["until"] or 0))
            if "off" in b:
                p["off"] = int(time.time()) if b["off"] else 0
            pid = pid or secrets.token_hex(4)
            ps[pid] = p
            store.save(self.file, d, ensure_ascii=False)
        return {**p, "id": pid, "live": self.live(p)}

    @staticmethod
    def _accounts(ids, pid: str, ps: dict) -> list[int]:
        """Аккаунты Telegram, с которых пишет владелец под этим профилем: у другого профиля такого быть не может."""
        if not isinstance(ids, list) or len(ids) > TG_MAX:
            raise ValueError(f"аккаунты Telegram — список, не больше {TG_MAX}")
        out = []
        for x in ids:
            if not str(x).strip().isascii() or not str(x).strip().isdigit() or not 0 < int(x) < 10 ** 15:
                raise ValueError("ID аккаунта Telegram — число")
            if int(x) not in out:
                out.append(int(x))
        for k, p in ps.items():
            if k != pid and (same := set(p.get("tg") or ()) & set(out)):
                raise ValueError(f"аккаунт {min(same)} уже у профиля «{p['name']}»")
        return out

    # ---------- права ----------
    def opened(self, p: dict | None) -> set[str]:
        """Что профилю открыто сейчас. Режим или профиль выключен — ничего: остаётся читать переписку."""
        return set(p.get("open") or ()) if self.live(p) and self.on() else set()

    def rights(self, rec: dict) -> dict:
        """Запись фокус-ссылки с правами её профиля на сейчас: ``only`` — что открыто, ``agents`` — агенты из них.
        Обычная ссылка — как есть."""
        if not rec.get("profile"):
            return rec
        p = self.profile(rec["profile"])
        have, who = self.opened(p), ", ".join(x for x in ((p or {}).get("name"), (p or {}).get("role")) if x)
        return {**rec, "only": sorted(have), "agents": sorted(have & {"codex", "antigravity"}), "who": who}

    def of_window(self, links, w: dict | None) -> dict | None:
        """Ссылка профиля, чьё это окно (метка ``@gas_pult_focus``), с правами; окно не профиля — ``None``."""
        marks = str((w or {}).get("focus") or "").split()
        recs = links._load() if marks and links is not None else {}
        rec = next((recs[m] for m in marks if (recs.get(m) or {}).get("profile")), None)
        return self.rights(rec) if rec else None

    def seal(self, rec: dict | None, sid: str):
        """Чат Claude Code профиля запускается без подключений владельца (``chatmcp.seal``) — по нынешним правам."""
        if sid and (rec or {}).get("only") is not None:
            chatmcp.seal(self.file.with_name(CHAT_MCP), sid, "tools" in rec["only"])

    def may_move(self, links, w: dict, to: str, own: bool) -> bool:
        """Можно ли пульту самому перевести чат на ``to``, когда поставщик не отвечает. Обычное окно — да, как всегда.
        Чат профиля — только на открытую ему подписку, если открыт «Авто» и человек не выбирал модель чата сам: молча
        подменённая модель испортит сравнение, а платную включает только он."""
        rec = self.of_window(links, w)
        return rec is None or ("auto" in rec["only"] and not own and to in SUBS and to in rec["only"])

    # ---------- обычные чаты владельца ----------
    @staticmethod
    def own(w: dict, owners, links=None) -> bool:
        """Чат самого владельца: окно не участника и не пространства, никому не открыто ссылкой."""
        by = str(w.get("by") or "")
        return (not by or by in {str(x) for x in owners or ()}) and not (w.get("space") or w.get("focus")) and not (
            links is not None and links.given(w))

    def mine(self, state: dict, own: bool) -> dict:
        """Настройки выбора модели для чата владельца (``own``). Режим включён — «Авто» и запасные сначала берут его
        подписки (кроме той, что учится на запросах), а модели по ключу — после них и только из его списка «Запасные»
        (ТЗ 17.12: платные API вместо подписок сами не подключаются). Чужой чат или режим выключен — как есть."""
        return fallback.subs_first(state) if own and self.on() else state

    def by_account(self, uid) -> dict | None:
        """Профиль, от имени которого владелец пишет в группу с этого аккаунта Telegram; ``None`` — не его аккаунт."""
        p = next((p for p in self.profiles() if uid in (p.get("tg") or ())), None)
        have = self.opened(p)
        return {**p, "open": sorted(have)} if p and "groups" in have and have & set(SUBS) else None


def of(cfg) -> Lab:
    return Lab(cfg.data, getattr(cfg, "owner_lab_mode", True))
