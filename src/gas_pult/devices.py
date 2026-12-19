"""«Активные сеансы» человека (владелец 19.12, как в Telegram и Google): где он вошёл, когда впервые и в последний раз,
и «завершить». Один код для всех ролей: человек смотрит свои, владелец — любого, админ — участников и наблюдателей.

Показываем только то, что не секрет: хэш-идентификатор входа (не токен), «iPhone · Safari», первый и последний раз.
Город по IP не определяем (GeoIP без внешних сервисов в проекте нет, адрес не храним) — «IP скрыт». Ключи входа —
отдельная группа (это не сеансы): удаляются своим окном подтверждения через ``/api/passkeys/remove``. Mini App
Telegram сеансов не хранит (каждый запрос подписан Telegram) — строка без кнопки."""

from __future__ import annotations

from gas_pult import webauth

PLACE = "IP скрыт"


def listing(auth, keys, uid: int, token: str = "", legacy: bool = False, miniapp: bool = True) -> dict:
    """Сеансы, ключи входа и приложения человека ``uid``. ``legacy`` — вход кодом владельцу (uid −1) тоже его."""
    uids = [uid, webauth.LEGACY] if legacy else [uid]
    sessions = [{**s, "place": PLACE} for s in auth.sessions_of(uids, token)]
    try:
        found = keys.list(uid)
    except (OSError, ValueError, AttributeError):         # ключи входа не включены на пульте — группы нет
        found = []
    return {"uid": uid, "sessions": sessions,
            "keys": [{"id": k["id"], "name": k["name"], "created": k["created"], "last_used": k.get("last_used")}
                     for k in found],
            "apps": [{"kind": "miniapp", "name": "Telegram (Mini App)"}] if miniapp and uid > 0 else [],
            "others": max(0, sum(1 for s in sessions if not s["current"]))}
