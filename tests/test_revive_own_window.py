"""T207: участник будит и поднимает только свои окна (``/api/revive``), как «Закрыть» и «Удалить» своих (GAS-126, #783);
владелец и админ — любые; чужое окно участника — «окна уже нет», а не пробуждение."""
from types import SimpleNamespace

import pytest

from gas_pult.routes import sessions


def call(role, uid, wins, wid):
    got = []
    panel = SimpleNamespace(tmux=SimpleNamespace(window=lambda w: wins.get(w)),
                            revive=lambda w, u, focus_rec=None: got.append(w) or {"id": w})
    me = SimpleNamespace(panel=panel, who=lambda: ("x", role, uid), space=lambda: None, focused=None,
                         terms_uid=lambda: uid, active_focus=lambda: None)
    return got, lambda: sessions.revive(me, {"w": wid})


def test_member_wakes_only_own_window():
    wins = {"@1": {"id": "@1", "by": "7"}, "@2": {"id": "@2", "by": "8"}, "@3": {"id": "@3", "by": ""}}
    got, run = call("member", 7, wins, "@1")
    assert run() == {"id": "@1"} and got == ["@1"]
    for foreign in ("@2", "@3", "@404"):                                   # чужое, окно владельца, несуществующее
        got, run = call("member", 7, wins, foreign)
        with pytest.raises(LookupError, match="окна уже нет"):
            run()
        assert got == []                                                   # будить не пытались


def test_owner_and_admin_wake_any_window():
    wins = {"@2": {"id": "@2", "by": "8"}}
    for role in ("owner", "admin"):
        got, run = call(role, 1, wins, "@2")
        assert run() == {"id": "@2"} and got == ["@2"]
