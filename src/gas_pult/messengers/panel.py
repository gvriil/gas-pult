"""API панели «Подключения» → «Мессенджеры» (только владелец; пространства — позже, docs/MESSENGERS.md).

Ни один ответ не содержит секретов: ни api_hash, ни кода, ни сессии, ни номера целиком. Ссылка привязки Signal и
WhatsApp уходит в браузер только картинкой QR (PNG data:), сама строка — нет.
"""

from __future__ import annotations

import base64
import json
import sys

from gas_pult import messengers as M
from gas_pult import qr


def _svc(b: dict) -> str:
    svc = str(b.get("svc") or "")
    if svc not in M.SERVICES:
        raise ValueError("нет такого мессенджера")
    return svc


def mcp_config(svc: str) -> dict:
    return {"type": "stdio", "command": sys.executable or "python3",
            "args": ["-m", "gas_pult.messengers.mcp_server", svc],
            "env": {"PYTHONPATH": str(M.SRC), "GAS_MSG_DIR": str(M.root()), "GAS_MSG_PROGRAMS": str(M.shared_root())}}


def ensure_mcp(svc: str, claude=None) -> bool:
    """Подключили — модель получает инструменты: сервер ``msg-<svc>`` в настройках Claude Code владельца (один раз) и в
    остальных его harness — Codex, Antigravity, Hermes, OpenCode (``harness_mcp``, один раз; метка ``mcp-all.json``)."""
    if M.person_base() is not None:   # участник: MCP в настройки владельца не пишем
        return False
    acc = M.account(svc)
    if not acc or acc.get("shared"):  # вход общий с агентами: инструменты Telegram (tg-owner) у них уже есть
        return False
    from gas_pult import harness_mcp
    mark, allmark = M.svc_dir(svc) / "mcp.json", M.svc_dir(svc) / "mcp-all.json"
    if not allmark.is_file():
        res = harness_mcp.register(f"msg-{svc}", mcp_config(svc))
        M.write_private(allmark, json.dumps(res, ensure_ascii=False))
    if mark.is_file():
        return True
    if claude is None:
        from gas_pult.mcp import _claude as claude
    r = claude("add-json", f"msg-{svc}", json.dumps(mcp_config(svc)), "-s", "user")
    if r.returncode == 0:
        M.write_private(mark, json.dumps({"name": f"msg-{svc}"}))
        return True
    return False


def drop_mcp(svc: str, claude=None) -> None:
    if M.person_base() is not None:
        return
    from gas_pult import harness_mcp
    harness_mcp.unregister(f"msg-{svc}")                   # Codex, Antigravity, Hermes, OpenCode
    (M.svc_dir(svc) / "mcp-all.json").unlink(missing_ok=True)
    mark = M.svc_dir(svc) / "mcp.json"
    if not mark.is_file():
        return
    if claude is None:
        from gas_pult.mcp import _claude as claude
    claude("remove", f"msg-{svc}", "-s", "user")
    mark.unlink(missing_ok=True)


def qr_data(uri: str) -> str:
    return "data:image/png;base64," + base64.b64encode(qr.png_of(uri, 6)).decode()


def get() -> dict:
    out = M.states()
    for s in out["services"]:
        if s["connected"]:
            s["mcp"] = ensure_mcp(s["id"])
            f = M.svc_dir(s["id"]) / "mcp-all.json"
            if f.is_file():                                # где зарегистрирован и когда: окна старше — перезапустить
                s["mcp_harness"], s["mcp_at"] = M.read_json(f, {}), int(f.stat().st_mtime)
    return out


def post(path: str, b: dict, by) -> dict:
    """``/api/messengers/<что>``: consent, tg/api, tg/login, tg/code, tg/password, link, chats, allow, off."""
    what = path.rsplit("/api/messengers/", 1)[-1]
    svc = "telegram" if what.startswith("tg/") else _svc(b)
    if svc in M.OFF and what != "off" and not (what == "consent" and b.get("accepted") is not True):
        how = next((c["how"] for c in M.CATALOG if c["id"] == svc), "нет официального пути")
        raise ValueError(f"{M.TITLES[svc]} не поддерживается. {how}")   # только «Отключить» и «Отмена»
    if what == "consent":                                  # «Понимаю, подключить» / «Подключить» / «Отмена»
        return M.consent(svc, by, b.get("accepted") is True)
    if what == "off":
        if not M.agents_login(svc):                        # инструменты агентов остаются как были
            drop_mcp(svc)
        return M.disconnect(svc)
    if what == "history-erase":                            # переписка — отдельным действием и только с подтверждением
        if b.get("confirm") is not True:
            raise ValueError("подтвердите стирание переписки")
        return M.erase_history(svc)
    if not M.consented(svc):
        raise M.ConsentRequired("сначала выбор на экране предупреждения")
    if what.startswith("tg/") and M.agents_login(svc):
        raise ValueError("Telegram уже подключён через вход агентов — номер и код не нужны")
    if what == "tg/login":                                 # api_id/api_hash → файл 0600, номер → код в Telegram
        if b.get("api_id") or b.get("api_hash"):
            M.save_tg_api(str(b.get("api_id", "")), str(b.get("api_hash", "")))
            M.stop(svc)                                    # новые ключи — мост перечитает при запуске
        return M.call(svc, "login", phone=str(b.get("phone") or ""))
    if what == "token":                                    # VK (ключ сообщества) и MAX (токен бота)
        if svc not in ("vk", "max"):
            raise ValueError("ключ вставляют только для VK и MAX")
        return M.call(svc, "token", timeout=60, token=str(b.get("token") or ""))
    if what == "reconnect":                                # после «440» человек закрыл лишний вход
        if svc != "whatsapp":
            raise ValueError("«Переподключить» — только у WhatsApp")
        return M.call(svc, "reconnect", timeout=40)
    if what == "tg/code":
        return M.call(svc, "code", code=str(b.get("code") or ""))
    if what == "tg/password":
        return M.call(svc, "password", password=str(b.get("password") or ""))
    if what == "pair":                                     # WhatsApp на этом же телефоне: номер → код из 8 знаков
        if svc != "whatsapp":
            raise ValueError("вход по коду — только у WhatsApp")
        return M.call(svc, "pair", timeout=60, phone=str(b.get("phone") or ""))
    if what == "link":                                     # QR картинкой (+ ссылка в приложение у Signal)
        r = M.call(svc, "link", timeout=60)
        if r.get("linked"):
            return {"linked": True}
        if r.get("scanned"):                               # QR отсканирован, связываю — опрашивать link дальше
            return {"scanned": True}
        uri = str(r.get("uri") or "")
        return {"qr": qr_data(uri), **({"open": uri} if (svc == "signal" and uri.startswith("sgnl://"))
                                      or (svc == "maxweb" and uri.startswith("https://max.ru/")) else {})}
    if what == "chats":                                    # список для «Чаты для модели» (Telegram)
        got = M.call(svc, "chats", limit=60).get("chats") or []
        return {"chats": [{k: c.get(k) for k in ("id", "name", "kind", "unread")} for c in got],
                "allowed": M.allowed(svc)}
    if what == "allow":
        return {"allowed": M.set_allowed(svc, b.get("chats") or [])}
    raise LookupError("нет такого действия")
