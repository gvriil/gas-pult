"""Мастер пространства (space_setup.py, владелец 26.12): шаблоны, предпросмотр, ход по шагам и повтор, деньги по
умолчанию выключены, секреты не утекают. Серверные команды подменены: настоящих sudo и tmux здесь нет."""
import json
import time

import pytest

from gas_pult import access, invites, space_setup, tenants
from gas_pult.people import People

OWNER = 1
KEY = "sk-or-ZQSECRETZQSECRETZQ"


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "tenants"
    root.mkdir()
    made: dict = {}
    calls: list = []
    fail: dict = {}

    def cmd(args, stdin=None):
        calls.append((list(args), stdin))
        if args[0] in fail:
            raise space_setup.StepError(fail[args[0]], "почините")
        if args[0] == "create":
            made[args[1]] = {"slug": args[1], "title": args[3], "jurisdiction": "NL", "persona": "business_owner",
                             "profile": "openrouter", "budget": {"daily": 3}}
        if args[0] == "destroy":
            made.pop(args[1])
        return "Итого: 44 попыток, ПРОВАЛ: 0" if args[0] == "check" else "Готово"

    monkeypatch.setattr(tenants, "root", lambda: root)
    monkeypatch.setattr(tenants, "enabled", lambda base_root=None: True)
    monkeypatch.setattr(tenants, "ready", lambda slug, *a, **k: True)
    monkeypatch.setattr(tenants, "slugs", lambda base_root=None: sorted(made))
    monkeypatch.setattr(tenants, "load", lambda slug, base_root=None: made.get(slug))
    monkeypatch.setattr(invites, "FILE", tmp_path / "invites.json", raising=False)
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    people = People(tmp_path / "people.json", [OWNER])
    asked, welcomed = [], []
    s = space_setup.Setup(tmp_path, people, lambda p: KEY, welcome=lambda uid, slug: welcomed.append((uid, slug)),
                          cmd=cmd, sh=lambda *a, **k: "")
    s.keys = lambda slug: {"openrouter"} if any(a[:2] == ["key", slug] for a, _ in calls) else set()
    s.ask = lambda slug, pid: asked.append(pid) or "Работает."
    s.w = {"made": made, "calls": calls, "fail": fail, "asked": asked, "welcomed": welcomed, "people": people,
           "data": tmp_path}
    return s


def wait(s, slug):
    for _ in range(300):
        j = s.job(slug)
        if not j["running"]:
            return j
        time.sleep(0.01)
    raise AssertionError("ход не закончился")


def states(j):
    return {x["id"]: x["state"] for x in j["steps"]}


def boss(**kw):
    return {"title": "Кафе Ромашка", "person": "Анна", "tools": ["claude", "bridge", "docs"],
            "providers": {"openrouter": "owner"}, "budget": 2, "level": "ambassador", **kw}


def test_full_cycle_ready_and_invite_goes_to_prepared_person(world):
    j = world.start(boss())
    assert j["slug"] == "kafe-romashka"
    j = wait(world, j["slug"])
    assert states(j) == dict.fromkeys(("env", "tools", "models", "person", "verify"), "ok") | {"isolation": "skip"}
    assert j["ready"] and not j["failed"]
    p = next(x for x in world.w["people"].list() if x.get("tenant") == "kafe-romashka")
    assert p["name"] == "Анна" and p["level"] == "ambassador" and p["paid_models"] and p["paid_daily_usd"] == 2
    assert world.w["asked"] == ["openrouter"] and world.w["welcomed"] == [(p["id"], "kafe-romashka")]
    inv = world.invite("kafe-romashka", "7d", 3, by=OWNER)
    rec = invites.check(inv["path"].rsplit("/", 1)[1], short=False)
    assert rec["uid"] == p["id"] and rec["person"] is True and rec["uses"] == 3


def test_failed_step_keeps_done_and_retry_does_not_duplicate(world):
    world.w["fail"]["bridge"] = "диск занят"
    j = wait(world, world.start(boss())["slug"])
    bad = next(x for x in j["steps"] if x["id"] == "tools")
    assert bad["state"] == "bad" and bad["text"] == "диск занят" and bad["fix"] and j["failed"]
    assert states(j)["models"] == "wait"                              # дальше ошибки не идём
    with pytest.raises(ValueError):
        world.invite(j["slug"])                                       # неготовое — без ссылки
    world.w["fail"].clear()
    world.retry(j["slug"])
    j = wait(world, j["slug"])
    assert j["ready"]
    world.retry(j["slug"], "person")
    wait(world, j["slug"])
    assert [a[0] for a, _ in world.w["calls"]].count("create") == 1
    assert len([x for x in world.w["people"].list() if x.get("tenant") == j["slug"]]) == 1


def test_free_template_never_spends(world):
    t = next(x for x in world.templates() if x["id"] == "free")
    p = world.plan({**t, "title": "Проба"})
    assert p["paid"] is False and {"k": "Платный API", "v": "выключен, расходов нет"} in p["rows"]
    j = wait(world, world.start({**t, "title": "Проба"})["slug"])
    assert states(j)["models"] == "skip" and states(j)["verify"] == "skip" and j["ready"]
    assert "key" not in [a[0] for a, _ in world.w["calls"]] and world.w["asked"] == []
    p = next(x for x in world.w["people"].list() if x.get("tenant") == j["slug"])
    assert not p.get("paid_models")


def test_plan_changes_nothing(world):
    world.plan(boss())
    assert world.w["calls"] == [] and world.jobs() == [] and not world.w["made"]


def test_own_login_is_waiting_not_ok(world, monkeypatch):
    monkeypatch.setattr(space_setup.Setup, "logged_in", staticmethod(lambda slug, pid: False))
    j = wait(world, world.start(boss(providers={"codex": "login"}))["slug"])
    assert states(j)["models"] == "login" and states(j)["verify"] == "login"
    assert j["need_login"] and j["ready"] and world.w["asked"] == []   # пригласить можно, но вход честно ждёт


def test_silent_model_is_a_failure(world):
    world.ask = lambda slug, pid: "API Error: 402"
    j = wait(world, world.start(boss())["slug"])
    assert states(j)["verify"] == "bad" and not j["ready"]


def test_owner_claude_only_in_test_phase(world):
    with pytest.raises(ValueError, match="фазе теста"):
        world.plan(boss(providers={"claude": "owner"}))
    world.test_phase = lambda: True
    assert world.plan(boss(providers={"claude": "owner"}))["opts"]["providers"] == {"claude": "owner"}


def test_secret_goes_only_to_stdin(world):
    j = wait(world, world.start(boss())["slug"])
    args = json.dumps([a for a, _ in world.w["calls"]], ensure_ascii=False)
    assert KEY not in args and any(KEY in (i or "") for _, i in world.w["calls"])
    assert KEY not in (world.w["data"] / space_setup.FILE).read_text() and KEY not in json.dumps(j)


def test_only_listed_commands_and_no_shell():
    seen = []

    class R:
        returncode, stdout, stderr = 0, "ok", ""
    space_setup.tenant_cmd(["backup", "demo"], runner=lambda a, **k: seen.append((a, k)) or R)
    assert seen[0][0] == ["sudo", "-n", space_setup.BIN, "backup", "demo"] and "shell" not in seen[0][1]
    for bad in (["purge", "x"], ["repair-sudo"], ["login", "x"], []):
        with pytest.raises(ValueError):
            space_setup.tenant_cmd(bad, runner=lambda *a, **k: pytest.fail("запустилась"))


@pytest.mark.parametrize("bad", [{"title": ""}, {"title": "--dry-run"}, {"slug": "../x"}, {"budget": 999},
                                 {"budget": True}, {"size": 500}, {"access": 8}, {"level": "admin"},
                                 {"providers": {"openrouter": "login"}}, {"providers": {"x": "owner"}},
                                 {"persona": "root"}, {"tools": []}])
def test_bad_settings_are_refused(world, bad):
    with pytest.raises(ValueError):
        world.start(boss(**bad))
    assert world.w["calls"] == []


def test_same_name_gets_number_and_existing_is_not_touched(world):
    a = wait(world, world.start(boss())["slug"])["slug"]
    assert world.plan(boss())["opts"]["slug"] == a + "-2"
    with pytest.raises(ValueError, match="уже есть"):
        world.start(boss(slug=a))


def test_template_keeps_settings_not_person(world):
    t = world.save_template("Моё кафе", boss())
    assert t["id"].startswith("own-") and "Анна" not in json.dumps(world.templates(), ensure_ascii=False)
    assert set(t) == {"id", "own", "title", "sub", *space_setup.KEEP} and not set(t) & {"person", "uid"}
    world.drop_template(t["id"])
    assert all(not x["own"] for x in world.templates())


def test_like_other_space_takes_only_settings(world):
    slug = wait(world, world.start(boss())["slug"])["slug"]
    assert set(world.like(slug)) == set(space_setup.KEEP)


def test_interrupted_run_is_shown_and_can_be_repeated(world):
    slug = wait(world, world.start(boss())["slug"])["slug"]
    world._step(slug, "tools", "run")                                  # панель перезапустили посреди шага
    j = world.job(slug)
    s = next(x for x in j["steps"] if x["id"] == "tools")
    assert s["state"] == "bad" and "перезапустили" in s["text"] and j["failed"]
    world.retry(slug)
    assert wait(world, slug)["ready"]


def test_archive_needs_exact_name(world):
    slug = wait(world, world.start(boss())["slug"])["slug"]
    with pytest.raises(ValueError):
        world.archive(slug, "да")
    assert slug in world.w["made"]
    world.archive(slug, slug)
    assert (["destroy", slug, "--yes", slug], None) in world.w["calls"] and world.job(slug) is None
    assert [x["slug"] for x in world.archived()] == [slug]


def person(w, slug):
    return next(x for x in w.w["people"].list() if x.get("tenant") == slug)


def test_pause_closes_every_door_and_resume_returns_all(world):
    slug = wait(world, world.start(boss())["slug"])["slug"]
    ppl, uid = world.w["people"], person(world, slug)["id"]
    before = person(world, slug)
    assert world.pause(slug, True) == {"paused": True, "people": 1} and world.paused(slug)
    assert ppl.role(uid) is None and ppl.tenant(uid) is None and not ppl.paid_models(uid)
    ppl.add(uid, "viewer", "Анна")                                     # смена роли паузу не снимает
    assert ppl.role(uid) is None
    ppl.add(uid, "member", "Анна")
    world.pause(slug, False)
    assert ppl.role(uid) == "member" and ppl.tenant(uid) == slug and not world.paused(slug)
    assert person(world, slug) == before


def test_archive_then_restore_brings_person_back(world, monkeypatch):
    slug = wait(world, world.start(boss())["slug"])["slug"]
    uid, saved = person(world, slug)["id"], dict(world.w["made"][slug])
    world.archive(slug, slug)
    assert world.w["people"].role(uid) is None
    old = world.cmd

    def cmd(args, stdin=None):
        if args[0] == "restore":
            world.w["made"][slug] = saved
        return old(args, stdin)
    monkeypatch.setattr(world, "cmd", cmd)
    world.restore(slug)
    assert world.w["people"].role(uid) == "member" and world.job(slug)["ready"] and world.archived() == []
    with pytest.raises(LookupError):
        world.restore(slug)


def test_failed_archive_reopens_access(world):
    slug = wait(world, world.start(boss())["slug"])["slug"]
    world.w["fail"]["destroy"] = "диск"
    with pytest.raises(space_setup.StepError):
        world.archive(slug, slug)
    assert not world.paused(slug) and world.w["people"].role(person(world, slug)["id"]) == "member"


def test_old_server_copy_is_explained():
    class R:
        returncode, stdout, stderr = 2, "", "error: argument cmd: invalid choice: 'restore'"
    with pytest.raises(space_setup.StepError) as e:
        space_setup.tenant_cmd(["restore", "demo"], runner=lambda *a, **k: R)
    assert "root-install" in e.value.fix


def test_apply_shows_changes_and_touches_only_settings(world, monkeypatch):
    slug = wait(world, world.start(boss())["slug"])["slug"]
    uid = person(world, slug)["id"]
    free = next(x for x in world.templates() if x["id"] == "free")
    n = len(world.w["calls"])
    p = world.plan_apply(slug, free)
    ch = {x["k"]: (x["was"], x["will"]) for x in p["changes"]}
    assert ch["OpenRouter"] == ("на вашем подключении", "выключен") and len(world.w["calls"]) == n
    ran = []
    monkeypatch.setattr(world, "sh", lambda s, script, **k: ran.append(script) or "")
    world.apply(slug, free)
    j = wait(world, slug)
    assert j["ready"] and any("openrouter.json" in x for x in ran)      # ключ убран, а не спрятан
    now = person(world, slug)
    assert now["id"] == uid and not now.get("paid_models") and now["name"] == "Анна"
    assert len(world.persons(slug)) == 1


def test_person_card_says_what_is_open_and_what_works(world, monkeypatch):
    from types import SimpleNamespace as NS

    from gas_pult import person_card
    slug = wait(world, world.start(boss())["slug"])["slug"]
    monkeypatch.setattr(world, "sh", lambda *a, **k: "ver=2.1 (Claude Code)\ndisk=17%\nbridge=1\nskills=0\nfree=1\n")
    monkeypatch.setattr(world, "claude_file", lambda s: False)
    monkeypatch.setattr(space_setup.Setup, "logged_in", staticmethod(lambda slug, pid: pid == "claude"))
    ppl, uid = world.w["people"], person(world, slug)["id"]
    panel = NS(people_list=ppl.list, people=ppl, space_setup=world, auth=NS(counts=lambda: {uid: 2}),
               space_windows=lambda s: [1], space_budget=lambda s: None)
    c = person_card.card(panel, uid)
    models = {x["id"]: x for x in c["models"]}
    assert set(models) == set(space_setup.SOURCES) and "Помощник Claude Code" in [x["title"] for x in c["tools"]]
    assert models["openrouter"]["allowed"] and models["openrouter"]["state"] == "ok"
    assert models["claude"]["state"] == "ok" and not models["claude"]["allowed"]      # вход есть, человеку не открыт
    assert {"k": "Устройств со входом", "v": "2"} in c["general"] and KEY not in json.dumps(c)
    with pytest.raises(LookupError):
        person_card.card(panel, 404)


def test_wizard_offers_only_what_can_be_finished(world):
    p = {x["id"]: x["sources"] for x in world.catalog()["providers"]}
    assert "login" not in p["claude"] and p["openrouter"] == ["off", "owner"]


def test_renew_extends_only_when_owner_asked(world):
    slug = wait(world, world.start(boss(access=30, renew=True))["slug"])["slug"]
    ppl, p = world.w["people"], person(world, slug)
    end = p["access_until"]
    assert p["renew_days"] == 30 and ppl.renew_due(end - 3 * 86400) == []
    assert ppl.renew_due(end - 3600)[0]["until"] == end + 30 * 86400
    ppl.set_renew(p["id"], 0)
    assert ppl.renew_due(end + 30 * 86400) == []
    ppl.set_renew(p["id"], 30)
    world.pause(slug, True)
    assert ppl.renew_due(end + 30 * 86400) == []                       # на паузе не продлеваем


def test_builtin_templates_are_valid(world):
    for t in space_setup.BUILTIN:
        assert world.plan({**t, "title": "Проба"})["opts"]["tools"]


def test_routes_are_owner_only():
    from gas_pult.routes import spaces
    paths = {p for p in (*spaces.GET, *spaces.POST) if p.startswith("/api/spaces/")}
    assert len(paths) == 12 and paths <= access.OWNER_ONLY and not paths & access.ADMIN_OK
    assert not paths & access.SPACE_OK
