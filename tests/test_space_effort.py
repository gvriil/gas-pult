"""Единый выбор модели в пространстве (19.12): у поставщика — группа («Подписки» → ключи API) и усилие; выбранное усилие
доходит до окна (``--effort``), чужое поставщику — отказ. Стенд — ``world`` (настоящие tmux, поддельный «claude»)."""

import json

from test_space_ambassador import SID, set_meta, with_profile
from test_tenant_testers import TESTER, call, open_tester_session, q, world  # noqa: F401

from gas_pult import models, space_models, tenants, transcripts


def give_keys(w, *keys):
    d = w["root"] / "demo/config/profiles"
    d.mkdir(parents=True, exist_ok=True)
    for k in keys:
        (d / f"{k}.json").write_text("{}")


def test_choices_have_groups_efforts_and_subscriptions_first(world):  # noqa: F811
    w = world
    wid = open_tester_session(w)
    w["p"].people.set_level(TESTER, "ambassador")
    set_meta(w, "demo", claude_login=True)
    give_keys(w, "openrouter")
    code, d = call(w, f"/api/space/models?w={q(wid)}")
    assert code == 200
    assert [(p["id"], p["group"]) for p in d["profiles"]] == [("claude", "subscription"), ("openrouter", "api")]
    by = {p["id"]: p for p in d["profiles"]}
    assert by["claude"]["efforts"] == space_models.EFFORTS["claude"] and by["openrouter"]["efforts"] == []
    # без w — выбор для нового чата: то же, но только то, что человеку можно запустить, «сейчас» пусто
    code, n = call(w, "/api/space/models")
    assert code == 200 and n["profile"] == "" and n["model"] == "" and [p["id"] for p in n["profiles"]]


def test_effort_reaches_the_window_and_foreign_effort_is_refused(world, monkeypatch):  # noqa: F811
    w = world
    used = with_profile(w, monkeypatch)
    args = []
    real = tenants.new_window
    monkeypatch.setattr(tenants, "new_window", lambda *a, **kw: args.append(kw.get("args", "")) or real(*a, **kw))
    wid = open_tester_session(w)
    w["p"].people.set_level(TESTER, "ambassador")
    set_meta(w, "demo", claude_login=True)
    give_keys(w, "openrouter")
    from test_space_ambassador import raw_win
    win = raw_win(wid)
    tenants.tmux_of("demo").set_sid(win["id"], SID)
    j = transcripts.project_dir(win["path"], w["root"] / "demo/config/claude")
    j.mkdir(parents=True, exist_ok=True)
    said = {"type": "user", "message": {"role": "user", "content": "привет"}}
    (j / f"{SID}.jsonl").write_text(json.dumps(said) + "\n")
    for bad in ({"profile": "openrouter", "model": models.OPENROUTER_APPROVED[0], "effort": "high"},
                {"profile": "claude", "model": "opus", "effort": "turbo"}):
        code, d = call(w, "/api/space/model", {"w": wid, **bad})
        assert code == 400 and "усилия" in d["error"], d
    assert raw_win(wid)                                                       # отказ — окно цело
    code, d = call(w, "/api/space/model", {"w": wid, "profile": "claude", "model": "opus", "effort": "high"})
    assert code == 200 and used[-1] == "claude", d
    assert "--model opus" in args[-1] and "--effort high" in args[-1], args
    code, d = call(w, "/api/space/model", {"w": d["id"], "profile": "claude", "model": "opus", "effort": "auto"})
    assert code == 200 and "--effort" not in args[-1], args                    # «авто» — без флага
