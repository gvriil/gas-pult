"""Явный выбор аккаунтов поставщиков рабочего пространства и защита от подхвата чужих аккаунтов.

Разделяет три независимых слоя:
1. Пользователь «Пульта» (``pult_user``) — кто вошёл в панель (``uid``, ``people.json``, ``@gas_pult_by``).
2. OAuth-сессия поставщика (``oauth_session``) — вход в Claude Code (``.claude.json`` → ``oauthAccount``),
   Codex или Antigravity; а также ``accountUuid``/``organizationUuid`` в старом журнале ``.jsonl``.
3. Ключ API поставщика (``provider_key``) — ключ в ``secrets.json`` (OpenRouter, Z.ai, DeepSeek и шлюзы).

В глобальных настройках рабочего пространства (``state["provider_accounts"]``) хранится не больше одного явно
выбранного аккаунта на каждого поставщика (``scope="workspace"`` — не общий мастер-аккаунт для будущих клиентов).
Старый чат не может переопределить этот выбор своим логином, ``@gas_pult_by`` или кэшем. При несовпадении запуск
останавливается с указанием слоя (``pult_user`` / ``oauth_session`` / ``provider_key``) и того, что переподключить.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from gas_pult import providers, transcripts

OAUTH_PROVIDERS = frozenset({"claude", "codex", "antigravity"})
KEY_PROVIDERS = frozenset({"openrouter", "zai", "deepseek", "gigachat", "yandexgpt"})
ALL_PROVIDERS = OAUTH_PROVIDERS | KEY_PROVIDERS


class AccountMismatchError(ValueError):
    """Остановка запуска: фактический или сохранённый в чате аккаунт не совпадает с выбранным."""

    def __init__(self, layer: str, provider: str, message: str, *, expected: str = "", actual: str = "",
                 reconnect: str = ""):
        super().__init__(message)
        self.layer = layer
        self.provider = provider
        self.expected = expected
        self.actual = actual
        self.reconnect = reconnect

    def to_dict(self) -> dict:
        return {"layer": self.layer, "provider": self.provider, "message": str(self),
                "expected": self.expected, "actual": self.actual, "reconnect": self.reconnect}


def key_fingerprint(key: str) -> str:
    """Короткий отпечаток ключа (SHA-256[:16]) без раскрытия самого секрета."""
    raw = str(key or "").strip()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16] if raw else ""


def key_tail(key: str) -> str:
    raw = str(key or "").strip()
    return ("…" + raw[-4:]) if len(raw) >= 4 else ("…" if raw else "")


def claude_oauth_identity(home: Path | None = None) -> dict:
    """Активный OAuth-аккаунт Claude Code из ``.claude.json`` (без чтения токенов)."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    cfg_file = (Path(home) / ".claude.json") if home else base.parent / ".claude.json"
    if home is None and os.environ.get("CLAUDE_CONFIG_DIR"):
        cand = base / ".claude.json"
        if cand.is_file():
            cfg_file = cand
    if not cfg_file.is_file():
        return {}
    try:
        data = json.loads(cfg_file.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    oa = data.get("oauthAccount") if isinstance(data, dict) else None
    if not isinstance(oa, dict):
        return {}
    account_id = str(oa.get("accountUuid") or "").strip()
    org_id = str(oa.get("organizationUuid") or oa.get("orgUuid") or "").strip()
    email = str(oa.get("emailAddress") or oa.get("email") or "").strip()
    if not (account_id or org_id or email):
        return {}
    return {"kind": "oauth", "account_id": account_id, "org_id": org_id, "email": email,
            "label": email or account_id[:8] or org_id[:8]}


def transcript_account(path: str, sid: str = "", home: Path | None = None, tail: int = 2 << 20) -> dict:
    """Последний ``accountUuid`` / ``organizationUuid``, записанный в журнале ``<sid>.jsonl``; пусто — ``{}``."""
    if not path or not sid:
        return {}
    f = transcripts.current(path, home, sid)
    if not f or not f.is_file():
        return {}
    try:
        with open(f, "rb") as fh:
            start = max(0, fh.seek(0, 2) - tail)
            fh.seek(start)
            lines = fh.read().decode("utf-8", "replace").splitlines()[1 if start else 0:]
    except OSError:
        return {}
    for line in reversed(lines):
        if "accountUuid" not in line and "organizationUuid" not in line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("isSidechain"):
            continue
        acc = str(e.get("accountUuid") or "").strip()
        org = str(e.get("organizationUuid") or "").strip()
        if acc or org:
            return {"account_id": acc, "org_id": org}
    return {}


def current_identity(provider: str, *, home: Path | None = None, keys: dict | None = None) -> dict:
    """Фактический активный аккаунт поставщика на сервере (без секретов)."""
    p = (provider or "claude").strip()
    if p == "claude":
        return claude_oauth_identity(home)
    if p in KEY_PROVIDERS:
        kmap = providers.load_keys() if keys is None else keys
        raw = str(kmap.get(p) or "").strip()
        if not raw:
            return {}
        fp, tl = key_fingerprint(raw), key_tail(raw)
        return {"kind": "api_key", "key_fp": fp, "tail": tl, "label": f"ключ {tl}"}
    return {}


def selected_map(state: dict | None) -> dict:
    raw = (state or {}).get("provider_accounts")
    return dict(raw) if isinstance(raw, dict) else {}


def select(state: dict | None, provider: str, *, home: Path | None = None, keys: dict | None = None,
           account_id: str = "", org_id: str = "", email: str = "", key_fp: str = "", tail: str = "") -> dict:
    """Фиксирует один явно выбранный аккаунт поставщика для текущего рабочего пространства."""
    p = (provider or "").strip()
    if p not in ALL_PROVIDERS:
        raise ValueError(f"неизвестный поставщик: {p}")
    cur = current_identity(p, home=home, keys=keys)
    out = selected_map(state)
    if p in KEY_PROVIDERS:
        fp = key_fp.strip() or str(cur.get("key_fp") or "")
        tl = tail.strip() or str(cur.get("tail") or "")
        if not fp:
            raise ValueError(f"нельзя зафиксировать аккаунт {p}: сначала добавьте ключ в «Подключения» → «Модели»")
        out[p] = {"scope": "workspace", "kind": "api_key", "key_fp": fp, "tail": tl, "label": f"ключ {tl}"}
    else:
        aid = account_id.strip() or str(cur.get("account_id") or "")
        oid = org_id.strip() or str(cur.get("org_id") or "")
        em = email.strip() or str(cur.get("email") or "")
        if not (aid or oid or em):
            raise ValueError(f"нельзя зафиксировать аккаунт {p}: OAuth-сессия не найдена — сначала войдите")
        out[p] = {"scope": "workspace", "kind": "oauth", "account_id": aid, "org_id": oid, "email": em,
                  "label": em or aid[:8] or oid[:8]}
    return out


def clear(state: dict | None, provider: str) -> dict:
    p = (provider or "").strip()
    if p not in ALL_PROVIDERS:
        raise ValueError(f"неизвестный поставщик: {p}")
    out = selected_map(state)
    out.pop(p, None)
    return out


def _oauth_differs(expected: dict, actual: dict) -> bool:
    if expected.get("account_id") and actual.get("account_id") and expected["account_id"] != actual["account_id"]:
        return True
    if expected.get("org_id") and actual.get("org_id") and expected["org_id"] != actual["org_id"]:
        return True
    return bool(expected.get("email") and actual.get("email")
                and expected["email"].lower() != actual["email"].lower())


def _short_id(rec: dict) -> str:
    return str(rec.get("label") or rec.get("email") or rec.get("tail")
               or (rec.get("account_id") or "")[:8] or (rec.get("org_id") or "")[:8] or "не задан")


def check_launch(provider: str, state: dict | None, *, path: str = "", sid: str = "", home: Path | None = None,
                 w: dict | None = None, uid=None, owners=(), keys: dict | None = None,
                 is_client_space: bool = False) -> AccountMismatchError | None:
    """Проверяет 3 слоя (``pult_user``, ``oauth_session``, ``provider_key``) для нового и старого чата.

    Возвращает ``AccountMismatchError`` при несовпадении, иначе ``None``. Для клиентских пространств
    (``is_client_space=True``) глобальные аккаунты владельца не применяются (нет общего мастер-аккаунта).
    """
    p = (provider or "claude").strip()
    if is_client_space or (w and w.get("space")):
        return None

    # 1. Слой пользователя «Пульта»: чужое окно не должно подхватить рабочее пространство владельца. Владелец сам
    # перезапускает окна людей (они идут под своей папкой входа ``home``) — это не подхват, его не останавливаем.
    owners_set = {int(x) for x in (owners or ()) if str(x).lstrip("-").isdigit()}
    if w is not None and uid is not None and home is None:
        by_raw = str(w.get("by") or "").strip()
        by_int = int(by_raw) if by_raw.lstrip("-").isdigit() else None
        uid_int = int(uid) if str(uid).lstrip("-").isdigit() else None
        if by_int is not None and uid_int is not None and uid_int not in owners_set and by_int in owners_set \
                and not w.get("focus"):
            return AccountMismatchError(
                "pult_user", p,
                "Остановка: это окно открыто в рабочем пространстве владельца и недоступно другому пользователю.",
                expected=f"пользователь {uid_int}", actual=f"пользователь {by_int}",
                reconnect="Откройте собственный чат под своим пользователем Пульта.",
            )

    sel = selected_map(state).get(p)

    # 2. Слой OAuth-сессии (только OAuth-поставщики, напр. Claude; API-поставщики OAuth Claude не используют).
    # Свой вход человека (``home`` — его папка Claude) выбор рабочего пространства владельца не касается.
    if p == "claude" and home is None:
        cur = current_identity("claude", home=home, keys=keys)
        if sel:
            if not cur:
                return AccountMismatchError(
                    "oauth_session", p,
                    f"Остановка: OAuth-сессия Claude не найдена, а в рабочем пространстве выбран аккаунт "
                    f"«{_short_id(sel)}». Переподключите нужный аккаунт Claude.",
                    expected=_short_id(sel), actual="нет OAuth-сессии",
                    reconnect="Переподключите нужный аккаунт Claude в «Подключения» → «ИИ-модели и агенты» → Claude.",
                )
            if _oauth_differs(sel, cur):
                return AccountMismatchError(
                    "oauth_session", p,
                    f"Остановка: активная OAuth-сессия Claude («{_short_id(cur)}») не совпадает с выбранным "
                    f"аккаунтом рабочего пространства («{_short_id(sel)}»). Переподключите нужный аккаунт Claude.",
                    expected=_short_id(sel), actual=_short_id(cur),
                    reconnect="Войдите в выбранный аккаунт Claude или обновите выбор в настройках.",
                )
        if path and sid:
            chat_acc = transcript_account(path, sid, home=home)
            target = sel or cur
            if chat_acc and target and _oauth_differs(target, chat_acc):
                return AccountMismatchError(
                    "oauth_session", p,
                    f"Остановка: в старом чате записана другая OAuth-сессия Claude ({_short_id(chat_acc)}), отличная "
                    f"от активного аккаунта рабочего пространства ({_short_id(target)}). Старый чат не может "
                    "подхватывать чужой аккаунт.",
                    expected=_short_id(target), actual=_short_id(chat_acc),
                    reconnect="Переключите чат на API-поставщика (OpenRouter / Z.ai) или начните новый чат.",
                )
        return None

    # 3. Слой ключа API поставщика (OpenRouter, Z.ai, DeepSeek…).
    if p in KEY_PROVIDERS and sel:
        cur = current_identity(p, home=home, keys=keys)
        if not cur:
            return AccountMismatchError(
                "provider_key", p,
                f"Остановка: ключ поставщика {p} отсутствует, хотя в настройках рабочего пространства выбран "
                f"{_short_id(sel)}. Переподключите ключ поставщика.",
                expected=_short_id(sel), actual="ключ не задан",
                reconnect=f"Добавьте нужный ключ в «Подключения» → «Модели» → {p}.",
            )
        if sel.get("key_fp") and cur.get("key_fp") != sel["key_fp"]:
            return AccountMismatchError(
                "provider_key", p,
                f"Остановка: активный ключ поставщика {p} ({_short_id(cur)}) не совпадает с выбранным аккаунтом "
                f"рабочего пространства ({_short_id(sel)}). Переподключите нужный ключ или подтвердите смену.",
                expected=_short_id(sel), actual=_short_id(cur),
                reconnect=f"Проверьте ключ в «Подключения» → «Модели» → {p} и зафиксируйте выбранный аккаунт.",
            )
    return None


def verify_launch(provider: str, state: dict | None, **kw) -> None:
    """То же, что ``check_launch``, но сразу бросает ``AccountMismatchError`` при несовпадении."""
    if err := check_launch(provider, state, **kw):
        raise err


def public(state: dict | None, *, home: Path | None = None, keys: dict | None = None) -> dict:
    """Срез для панели и API: выбранный и фактический аккаунт каждого поставщика рабочего пространства."""
    sel_all = selected_map(state)
    items = []
    for p in ("openrouter", "zai", "deepseek", "claude", "codex", "antigravity"):
        sel = sel_all.get(p)
        cur = current_identity(p, home=home, keys=keys)
        err = check_launch(p, state, home=home, keys=keys)
        items.append({
            "provider": p,
            "kind": "api_key" if p in KEY_PROVIDERS else "oauth",
            "scope": "workspace",
            "selected": sel,
            "current": cur or None,
            "match": err is None,
            **({"mismatch": err.to_dict()} if err else {}),
        })
    return {"scope": "workspace", "providers": items}
