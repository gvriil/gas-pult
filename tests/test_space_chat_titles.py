"""M2: чаты Antigravity в пространстве называются по разговору, а не «Новый чат». Связь окна с разговором — #775
(``harness.bind`` + ``agy_journal.started`` по папке пространства); здесь — что из неё получается в списке: название —
первое сообщение человека, своё («Переименовать») важнее, окно владельца не затронуто. Данные синтетические."""

import time

from test_antigravity import make_db, transcript
from test_project_chats import server as server

from gas_pult import harness, people, projects

C1 = "11111111-1111-4111-8111-111111111111"


def stamp(t):
    """Как в индексе agy: с часовым поясом (``2026-12-19 10:40:22+00:00``)."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t)) + "+00:00"


def space(tmp_path, folder="Проект"):
    root, work = tmp_path / "agy", tmp_path / "home" / "projects" / folder
    work.mkdir(parents=True)
    return root, work, f'["file://{work}"]'


def win(work, wid="@1", **kw):
    return {"id": wid, "path": str(work), "mark": "antigravity", "harness": "antigravity", "space": "demo", "sid": "",
            **kw}


def test_space_window_gets_title_from_first_message_and_own_name_wins(server, tmp_path, monkeypatch):
    p, _, _, pid, _ = server
    root, work, uri = space(tmp_path)
    now = time.time()
    make_db(root, [(C1, "IDLE", uri, "", 0, stamp(now - 5))])
    transcript(root, upto=3, name=C1)
    monkeypatch.setattr(people, "home_of", lambda w, data=None: root)     # папка Claude пространства — наш корень
    w = win(work, born=now - 120)
    sid = p.follow_sid(w, [w], root)                                                # как в p.sessions()
    assert sid == C1 and w["sid"] == C1
    pd = p.project_data()
    title = p.chat_title(pd, str(work), root, sid, harness.of(w))
    assert title.startswith("The unit tests in this folder fail") and not projects.is_status(title)
    p.projects.set_chat(sid, pid, title="Моё название")                             # «Переименовать» сохраняется
    assert p.chat_title(p.project_data(fresh=True), str(work), root, sid, harness.of(w)) == "Моё название"


def test_space_window_without_conversation_yet_has_no_title_and_owner_window_unchanged(server, tmp_path, monkeypatch):
    p, _, _, _, _ = server
    root, work, uri = space(tmp_path)
    now = time.time()
    make_db(root, [("22222222-2222-4222-8222-222222222222", "IDLE", uri, "", 0,
                    stamp(now - 3600))])      # разговор был до запуска окна
    monkeypatch.setattr(people, "home_of", lambda w, data=None: root)
    fresh = win(work, born=now - 10)
    sid = p.follow_sid(fresh, [fresh], root)
    assert sid == "" and p.chat_title(p.project_data(), str(work), root, sid, harness.of(fresh)) == ""
    owner_w = {**win(work, "@9", born=now - 10), "space": None}                       # окно владельца — не угадываем
    assert p.follow_sid(owner_w, [owner_w], root) == ""
