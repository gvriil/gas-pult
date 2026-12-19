"""Выбор модели в НОВОМ чате пространства (Б2, 19.12): окно «Чем работать» берёт профили пространства, как
``/api/space/models`` у открытого чата, а не пустой реестр. Чужих поставщиков и поставщиков других пространств нет;
выбранное доходит до окна (поставщик и ``--model``), невыбранное из списка — отказ.

Стенд — ``world`` из tests/test_tenant_testers.py (настоящие серверы tmux, поддельный «claude»)."""

from test_space_ambassador import set_meta, with_profile
from test_tenant_testers import MEMBER, TESTER, call, world  # noqa: F401

from gas_pult import models, tenants


def give(w, slug, claude=False, keys=()):
    if claude:
        set_meta(w, slug, claude_login=True)
    d = w["root"] / slug / "config/profiles"
    d.mkdir(parents=True, exist_ok=True)
    for k in keys:
        (d / f"{k}.json").write_text("{}")


def test_member_sees_only_profiles_of_own_space(world):  # noqa: F811
    w = world
    give(w, "demo", claude=True, keys=("openrouter",))
    give(w, "other", keys=("zai",))                                   # чужое пространство: свой ключ
    code, d = call(w, "/api/executors")
    assert code == 200
    # Claude в списке нет: личная подписка владельца другому не передаётся (paid_access, GAS-84) — пунктов, которые
    # потом откажут, окно выбора не показывает; раньше реестр был пуст целиком и выбор не открывался
    assert [x["id"] for x in d["providers"]] == ["openrouter"], d
    assert [x["id"] for x in d["executors"]] == ["claude"] and d["auto"] is None
    (orouter,) = d["providers"]
    assert [m["id"] for m in orouter["models"]] == list(models.OPENROUTER_APPROVED)
    assert all(x["id"] != "zai" for x in d["providers"])              # ключ чужого пространства сюда не попал
    code, e = call(w, "/api/executors", who=MEMBER)                     # участник без пространства — обычный реестр
    assert code == 200 and "zai" in {x["id"] for x in e["providers"]}


def test_empty_space_has_nothing_to_pick(world):  # noqa: F811
    code, d = call(world, "/api/executors")
    assert code == 200 and d["providers"] == [] and d["executors"] == [] and d["auto"] is None


def test_new_chat_uses_the_chosen_provider_and_model(world, monkeypatch):  # noqa: F811
    w = world
    used = with_profile(w, monkeypatch)
    args = []
    real = tenants.new_window
    monkeypatch.setattr(tenants, "new_window", lambda *a, **kw: args.append(kw.get("args", "")) or real(*a, **kw))
    give(w, "demo", claude=True, keys=("openrouter",))
    pick = models.OPENROUTER_APPROVED[0]
    code, d = call(w, "/api/new", {"name": "Один", "profile": "openrouter", "model": pick})
    assert code == 200 and used[-1] == "openrouter" and f"--model {pick}" in args[-1], (d, used, args)
    code, d = call(w, "/api/new", {"name": "Два", "profile": "openrouter", "model": "", "effort": "high"})
    assert code == 200 and "--model" not in args[-1] and "--effort high" in args[-1], (d, args)    # по умолчанию
    n = len(args)
    for bad in ({"profile": "zai", "model": ""}, {"profile": "openrouter", "model": "gpt-5"},
                {"profile": "claude", "model": "sonnet"}):
        code, d = call(w, "/api/new", {"name": "Нет", **bad})
        assert code == 400 and "выберите из списка" in d["error"], d
    assert len(args) == n                                                   # отказ — окно не открывали
    code, d = call(w, "/api/new", {"name": "Без выбора"})                    # как раньше: профиль пространства
    assert code == 200, d
