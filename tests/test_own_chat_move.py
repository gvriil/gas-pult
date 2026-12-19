"""«Перенести в проект…» — свои чаты (владелец 19.12). Участник и админ переносят только окна со своим ``by``;
чужое окно — владельца или другого человека — «окна уже нет»: ничего не закрывается и не копируется. Стенд —
test_chat_move.py."""
import shutil

import pytest
from test_chat_move import mv as mv
from test_project_chats import OPEN, call
from test_project_chats import server as server

from gas_pult import transcripts


def test_member_cannot_move_foreign_window(mv):
    p, base, kw, _, bid, shop, _, quits = mv
    code, d = call(base, "/api/chat/move", {"w": "@1", "project": bid}, p.auth.issue(2))    # окно владельца
    assert code == 404 and "окна уже нет" in d["error"], d
    assert quits == [] and not kw.opened                                                      # ничего не тронуто
    assert (transcripts.project_dir(str(shop)) / f"{OPEN}.jsonl").is_file()
    assert call(base, "/api/chat/move", {"w": "@1", "cancel": True}, p.auth.issue(2))[0] == 404   # и отмена чужого


def test_member_cannot_move_window_of_another_member(mv):
    p, base, kw, _, bid, _, _, quits = mv
    p.people.add(4, "member", "Ольга")
    kw.wins[0]["by"] = "4"
    assert call(base, "/api/chat/move", {"w": "@1", "project": bid}, p.auth.issue(2))[0] == 404
    assert quits == [] and not kw.opened


def test_viewer_cannot_move(mv):
    p, base, *_ = mv
    assert call(base, "/api/chat/move", {"w": "@1", "project": "x"}, p.auth.issue(3))[0] == 403


@pytest.mark.parametrize("role", ["member", "admin"])
def test_person_moves_own_chat(mv, role):
    p, base, kw, _, bid, shop, _, quits = mv
    p.people.add(6, role, "Свой")
    p.people.accept(6)
    p.people.set_country(6, chosen="NL")
    kw.wins[0]["by"] = "6"
    home = p.cfg.data / "people" / "6" / "claude"
    src = transcripts.project_dir(str(shop)) / f"{OPEN}.jsonl"
    dst = transcripts.project_dir(str(shop), home)
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, dst / src.name)                      # журнал чата — в папке Claude человека, как в бою
    code, d = call(base, "/api/chat/move", {"w": "@1", "project": bid}, p.auth.issue(6))
    assert code == 200 and d.get("moved"), d
    assert quits == ["@1"]
