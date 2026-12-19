"""Сеанс синтетического участника для ночной проверки пространства (``tests/e2e/space_smoke``, docs/TENANTS.md).

``gas-pult smoke session <пространство>`` — команда владельца на сервере: заводит в пространстве синтетического
участника (гость без Telegram и почты, пометка ``synthetic``, имя «<пространство> · проверка») и выпускает ему сеанс
панели на 90 дней в файл куки 0600. Приглашение для этого не годится: первое же открытие ссылки ботом гасит её. Куки
на экран не выводятся. Повторный запуск — тот же участник и новый сеанс; прежние сеансы синтетика гасятся (живой один).
«Завершить» в «Сеансах» (#843) гасит и этот. Пространство должно существовать (папка пользователя на сервере): чужих
не создаём."""

from __future__ import annotations

from pathlib import Path

from gas_pult import tenants, webauth
from gas_pult.config import write_private
from gas_pult.people import People

TTL = webauth.ABSOLUTE_MAX                     # 90 дней: дольше сессия жить не вправе
UA = "space-smoke (синтетический участник)"
COOKIE_FILE = "space-smoke.cookie"


def ensure_person(people: People, slug: str) -> tuple[int, bool]:
    """(id, создан ли сейчас). Пространство — только существующее: проверка папки пользователя."""
    slug = tenants.check_slug(slug)
    if not tenants.paths(slug)["home"].is_dir():
        raise ValueError(f"пространства «{slug}» на сервере нет — сначала создайте его (pult-tenant)")
    if (uid := people.synthetic_of(slug)) is not None:
        return uid, False
    return people.add_guest(f"{slug} · проверка", "member", slug, terms_by_use=True, synthetic=True), True


def issue(auth: webauth.Auth, uid: int) -> str:
    """Новый сеанс на 90 дней; прежние сеансы этого синтетика гасим."""
    auth.drop(uid)
    return auth.issue(uid, UA, ttl=TTL)


def write_cookie(path: Path, token: str) -> Path:
    """Файл ``имя=значение`` (формат ``run.py --cookie-file``), 0600."""
    write_private(path, f"{webauth.COOKIE}={token}\n")
    return path
