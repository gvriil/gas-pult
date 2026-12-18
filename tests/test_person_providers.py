"""«Поставщики» человека (владелец 18.12): «для каждого пользователя список доступных к использованию провайдеров —
OpenRouter / Claude / Gemini… доступ к моделям ограничивается на уровне веб-панели».

Проверяем: нет записи — открыты все (как было); владельцу — всегда все; назначает только владелец
(``/api/people/providers``); закрытое не проходит единую проверку (``Panel.check``: новый чат, смена модели,
«Продолжить»), не попадает в списки (``/api/meta``, ``/api/executors``), в выбор амбассадора и в новые чаты
пространства (там — первый открытый поставщик пространства; открытого нет — отказ без новой папки); запасные не
переводят чат человека на закрытое (``Bot.may_move``); ``country_check = false`` — страна только сервера.

Стенд — ``world`` из tests/test_tenant_testers.py: настоящие серверы tmux по коротким сокетам, поддельный «claude».
"""

import json
from types import SimpleNamespace

import pytest
from test_tenant_testers import MEMBER, OWNER, TESTER, call, open_tester_session, q, world  # noqa: F401

from gas_pult import bot, people, spaces, tenants
from gas_pult.config import Config

ADMIN = 7119


def test_store_default_set_and_kept(tmp_path):
    p = people.People(tmp_path / "people.json", [1])
    p.add(5, "member", "Тест")
    assert p.providers(5) is None and p.providers(1) is None and p.provider_ok(5, "antigravity")
    assert p.set_providers(5, ["gemini", "claude"]) == ["claude", "gemini"]      # порядок — как в списке пульта
    assert p.providers(5) == {"claude", "gemini"}
    assert not p.provider_ok(5, "openrouter") and p.provider_ok(5, "claude") and p.provider_ok(5, "antigravity")
    assert p.provider_ok(5, "zai") and p.provider_ok(5, "codex")         # не из трёх пунктов — как было
    p.add(5, "viewer", "Тест")                                               # смена роли — не сброс
    assert p.providers(5) == {"claude", "gemini"}
    p.set_providers(5, [])
    assert p.providers(5) == set() and not p.provider_ok(5, "claude")
    p.set_providers(5, list(people.PROVIDERS))                               # все три — поля нет: как без настройки
    assert "providers" not in p._get(5) and p.providers(5) is None
    for bad in (["gpt"], "claude", None):
        with pytest.raises(ValueError):
            p.set_providers(5, bad)
    with pytest.raises(ValueError):
        p.set_providers(99, ["claude"])
    assert p.provider_ok(1, "openrouter")                                    # владелец — всегда


def test_fallback_skips_closed_provider(tmp_path):
    p = people.People(tmp_path / "people.json", [1])
    p.add(5, "member", "Тест")
    p.set_providers(5, ["claude"])
    me = SimpleNamespace(people=p)
    assert bot.Pult.may_move(me, {"by": "5", "id": "@1"}, "openrouter") is False
    assert bot.Pult.may_move(me, {"by": "5", "id": "@1"}, "antigravity") is False


def test_country_switch(world):  # noqa: F811
    p = world["p"]
    p.people.set_country(MEMBER, chosen="RU")
    assert "RU" in p.countries(MEMBER)
    with pytest.raises(ValueError):
        p.check("claude", MEMBER)                                             # Claude — не для RU
    p.cfg.country_check = False                                               # config.toml: country_check = false
    assert p.countries(MEMBER) == {"NL"}
    p.check("claude", MEMBER)                                                 # время тестов: страна — только сервера
    assert Config(token="1:T", owners=[1]).country_check is True              # по умолчанию — как было


def test_registry_hides_closed():
    import subprocess

    from gas_pult import executors

    def run(*a, **k):
        return subprocess.CompletedProcess(a[0] if a else [], 1, "", "")
    r = executors.registry(state={}, countries={"NL"}, owner=True, keys={}, closed={"openrouter", "antigravity"},
                           run=run)
    assert "openrouter" not in {x["id"] for x in r["providers"]} and "claude" in {x["id"] for x in r["providers"]}
    assert "antigravity" not in {x["id"] for x in r["executors"]} and "claude" in {x["id"] for x in r["executors"]}
    full = executors.registry(state={}, countries={"NL"}, owner=True, keys={}, run=run)
    assert "antigravity" in {x["id"] for x in full["executors"]}
    assert "openrouter" in {x["id"] for x in full["providers"]}


def owner_sets(w, uid, items):
    return call(w, "/api/people/providers", {"id": uid, "providers": items}, who=OWNER)


def test_only_owner_sets_and_list_shows(world):  # noqa: F811
    w, p = world, world["p"]
    p.people.add(ADMIN, "admin", "Админ")
    p.people.accept(ADMIN)
    p.people.set_country(ADMIN, chosen="NL")
    w["tok"][ADMIN] = p.auth.issue(ADMIN)
    rows = {x["id"]: x for x in call(w, "/api/people", who=OWNER)[1]["people"]}
    assert rows[MEMBER]["providers"] == list(people.PROVIDERS) and rows[OWNER]["providers"] == list(people.PROVIDERS)
    for who in (ADMIN, MEMBER, TESTER):
        assert call(w, "/api/people/providers", {"id": MEMBER, "providers": ["claude"]}, who=who)[0] == 403
    code, d = owner_sets(w, MEMBER, ["claude"])
    assert code == 200 and {x["id"]: x for x in d["people"]}[MEMBER]["providers"] == ["claude"]
    assert owner_sets(w, MEMBER, ["gpt"])[0] == 400
    assert owner_sets(w, OWNER, ["claude"])[0] == 400                        # владельцу не ограничить


def test_closed_provider_not_offered_nor_started(world, monkeypatch):  # noqa: F811
    w, p = world, world["p"]
    owner_sets(w, MEMBER, ["claude"])
    with pytest.raises(ValueError, match="не открыт"):
        p.check("openrouter", MEMBER)
    with pytest.raises(ValueError, match="не открыт"):
        p.check("antigravity", MEMBER)
    p.check("claude", MEMBER)
    meta = call(w, "/api/meta", who=MEMBER)[1]
    assert "openrouter" not in {x["id"] for x in meta["profiles"]} and "claude" in {x["id"] for x in meta["profiles"]}
    assert "antigravity" not in {x["id"] for x in meta.get("agents", [])}
    reg = call(w, "/api/executors", who=MEMBER)[1]
    assert "openrouter" not in {x["id"] for x in reg["providers"]}
    assert "antigravity" not in {x["id"] for x in reg["executors"]}
    own = call(w, "/api/meta", who=OWNER)[1]                                  # владелец видит всё, как раньше
    assert "openrouter" in {x["id"] for x in own["profiles"]}


def space_keys(w, *ids):
    d = w["root"] / "demo/config/profiles"
    d.mkdir(parents=True, exist_ok=True)
    for i in ids:
        (d / f"{i}.json").write_text("{}")


def set_meta(w, **kw):
    f = w["root"] / "demo" / tenants.META
    f.write_text(json.dumps({**json.loads(f.read_text()), **kw}))


def test_space_new_chat_uses_open_provider(world, monkeypatch):  # noqa: F811
    w, p = world, world["p"]
    used = []
    fake = p.cfg.claude
    monkeypatch.setattr(tenants, "command", lambda t, base="claude", base_root=None, profile="":
                        used.append(profile) or str(fake))
    set_meta(w, claude_login=True, profile="claude")
    space_keys(w, "openrouter")
    owner_sets(w, TESTER, ["openrouter"])                                     # Claude тестировщику закрыт
    wid = open_tester_session(w)
    assert used[-1] == "openrouter"                                           # первый открытый в пространстве
    win = next(x for x in tenants.tmux_of("demo").windows() if x["id"] == spaces.split(wid)[1])
    assert win["mark"] == "openrouter"
    p.people.set_level(TESTER, "ambassador")
    d = call(w, f"/api/space/models?w={q(wid)}")[1]
    assert [x["id"] for x in d["profiles"]] == ["openrouter"]                # Claude в выборе нет
    code, d = call(w, "/api/space/model", {"w": wid, "profile": "claude", "model": ""})
    assert code == 400 and "выберите из списка" in d["error"]
    owner_sets(w, TESTER, ["gemini"])                                         # в пространстве нет ни одного открытого
    before = sorted(x.name for x in (w["root"] / "demo/home/projects").iterdir())
    code, d = call(w, "/api/new", {"i": 0})
    assert code == 400 and "не открыт" in d["error"]
    assert sorted(x.name for x in (w["root"] / "demo/home/projects").iterdir()) == before   # папки не осталось
