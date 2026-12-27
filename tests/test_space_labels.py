"""Паритет «владелец / участник пространства» (владелец 19.12: «при каждом новом пространстве заново всё
прорабатываем — бред; нужен системный подход»). Корень: пространство — отдельная ветка прав, и новый адрес молча
получал 403. Теперь у каждого адреса API обязательная метка для пространства (access.py): участник в своих границах
(SPACE_OK), пусто (SPACE_EMPTY) или владельцу (OWNER_ONLY, SPACE_CLOSED). Нет метки — красная проверка rules.
Здесь: метки полны и не противоречат; адрес без метки ловится; каждый адрес «участника» работает в двух режимах —
у владельца и у человека пространства — и не отвечает «это только владельцу»."""

import subprocess
import sys

from test_space_isolation import NOT_CHECKED, cookie_of, iso, request  # noqa: F401
from test_tenant_testers import OWNER, world  # noqa: F401

from gas_pult import access, api_spec, webauth


def test_every_route_has_a_space_label():
    assert api_spec.unlabeled() == []


def test_unlabeled_and_contradicting_routes_are_caught():
    spec = dict(api_spec.scan())
    spec["/api/brand-new"] = {"methods": ["GET"]}
    assert any("/api/brand-new" in x and "нет метки" in x for x in api_spec.unlabeled(spec))
    # адрес участника без общей метки: «/api/project/delete» намеренно и в OWNER_ONLY, и в SPACE_SHARED;
    # next(iter(set)) мог взять его (25.12, CI 3.11) — первая проверка падала
    both = next(a for a in sorted(access.SPACE_OK) if a not in access.SPACE_SHARED and a not in access.OWNER_ONLY)
    assert both not in access.SPACE_CLOSED and both not in access.OWNER_ONLY
    # противоречие: адрес и открыт участнику, и закрыт
    try:
        access.SPACE_CLOSED |= {both}                                    # SPACE_CLOSED — frozenset: |= даёт новый
        assert any(both in x and "и открыт участнику, и закрыт" in x for x in api_spec.unlabeled())
    finally:
        access.SPACE_CLOSED = frozenset(access.SPACE_CLOSED - {both})


def test_rules_check_fails_on_unlabeled_route():
    r = subprocess.run([sys.executable, "-m", "gas_pult.api_spec", "--space-labels"], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == ""


def test_denial_text_is_human():
    assert "демо" not in access.SPACE_DENIED and "владельцу" in access.SPACE_DENIED


SLOW = {"/api/executors": "опрос исполнителей ходит по сети, быстро не отвечает; права — в test_space_isolation",
        "/api/logout": "выключил бы вход"}


def owner_headers(w) -> dict:
    return {"Cookie": f"{webauth.COOKIE}={w['tok'][OWNER]}"}


def test_member_routes_work_in_both_modes(iso):  # noqa: F811
    """Каждый адрес «участник в своих границах» отвечает и владельцу, и человеку пространства: не 403 «только
    владельцу» и не 5xx. (Чужие данные — отдельно, test_space_isolation.)"""
    w, spec = iso, api_spec.scan()
    w["p"].cfg.assistant_spaces = ["demo"]                      # адреса «по пространствам» проверяем во включённом
    bad, slow = [], set()
    for path in sorted(access.SPACE_OK - set(NOT_CHECKED) - set(SLOW)):
        for method in sorted(spec[path]["methods"]):
            for who, headers in (("owner", owner_headers(w)), ("space", cookie_of(w))):
                try:
                    code, body = request(w, method, path, {}, headers)
                except TimeoutError:                                      # долгий путь (голос, сеть) — не про права
                    slow.add(path)
                    continue
                if code >= 500 or (code == 403 and isinstance(body, dict) and body.get("code") == "space"):
                    bad.append((who, method, path, code, body))
    assert not bad, "\n".join(map(repr, bad[:20]))


def test_closed_routes_answer_with_clear_refusal(iso):  # noqa: F811
    w = iso
    code, body = request(w, "GET", "/api/people", {}, cookie_of(w))
    assert code == 403 and body.get("code") == "space" and body["error"] == access.SPACE_DENIED


def test_own_window_actions_open_to_space_member(world):  # noqa: F811
    """Усилие, «сообщить, когда готово», уровень уведомлений — у человека пространства на его окне, как у владельца;
    чужое окно (владельца, другого пространства) — 404."""
    from test_tenant_testers import call, open_tester_session, q  # noqa: F401
    w = world
    mine = open_tester_session(w)
    assert call(w, "/api/effort", {"w": mine, "level": "high"})[0] == 200
    assert call(w, "/api/notify-done", {"w": mine})[0] == 200
    for foreign in (w["owner_w"], w["other_w"]):
        for path, body in (("/api/effort", {"level": "high"}), ("/api/notify-done", {}),
                           ("/api/notify/level", {"level": "all"})):
            assert call(w, path, {"w": foreign, **body})[0] == 404, (path, foreign)
