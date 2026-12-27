"""Задачи и «одна кнопка» у человека пространства (0015, T607 PR 1): те же адреса, что у владельца, у каждого свои
данные. Мир — ``iso`` из test_space_isolation (пространства demo и other, владелец, его задача с меткой ZQ~)."""

import types

import pytest
from test_space_isolation import OTHER, iso, leaks  # noqa: F401
from test_tenant_testers import OWNER, TESTER, call, world  # noqa: F401

from gas_pult import access, place


@pytest.fixture(autouse=True)
def opened(iso):  # noqa: F811
    """Включено в demo и other (``assistant_spaces``); в остальных — выключено по умолчанию."""
    iso["p"].cfg.assistant_spaces = ["demo", "other"]


def add(w, who, title, **kw):
    code, body = call(w, "/api/tasks/add", {"title": title, "next": "сделать", **kw}, who=who)
    assert code == 200, body
    return body


def titles(w, who):
    code, body = call(w, "/api/tasks", who=who)
    assert code == 200, body
    return [t["title"] for t in body["tasks"]]


def test_each_space_person_has_a_private_list_and_the_owner_list_is_untouched(iso):  # noqa: F811
    w = iso
    w["tok"][OTHER] = w["p"].auth.issue(OTHER)
    add(w, TESTER, "Позвонить поставщику")
    add(w, OTHER, "Задача соседнего пространства")
    assert titles(w, TESTER) == ["Позвонить поставщику"]                      # своя; задачи владельца (ZQ~) нет
    assert titles(w, OTHER) == ["Задача соседнего пространства"]
    assert "Позвонить поставщику" not in titles(w, OWNER)                     # у владельца — его список
    assert all("Позвонить" not in t["title"] for t in w["p"].tasks.list())     # и общий файл задач не тронут
    data = w["p"].cfg.data / "tasks"
    assert (data / f"{TESTER}.json").is_file() and (data / f"{OTHER}.json").is_file()


def test_foreign_task_id_is_not_found_for_update_and_remove(iso):  # noqa: F811
    w = iso
    w["tok"][OTHER] = w["p"].auth.issue(OTHER)
    mine = add(w, TESTER, "Только моя")
    for path, body in (("/api/tasks/update", {"id": mine["id"], "status": "done"}),
                       ("/api/tasks/remove", {"id": mine["id"]})):
        code, out = call(w, path, body, who=OTHER)
        assert code in (404, 400), (path, code, out)
    code, out = call(w, "/api/tasks/update", {"id": w["task"]["id"], "status": "done"}, who=TESTER)   # задача владельца
    assert code in (404, 400), out
    assert titles(w, TESTER) == ["Только моя"] and w["p"].tasks.get(w["task"]["id"])["status"] != "done"


def test_space_person_cannot_run_commands_or_attach_to_owner_windows(iso):  # noqa: F811
    w = iso
    code, out = call(w, "/api/tasks/add", {"title": "x", "kind": "command", "cmd": "id", "next": "y"}, who=TESTER)
    assert code != 200 or (out.get("kind") != "command" and "cmd" not in out)   # команды в личный список не попадают
    code, out = call(w, "/api/tasks/run", {"id": "x"}, who=TESTER)
    assert code in (403, 404)                                                       # запуск — владельцу


def test_voice_card_in_space_parses_by_words_and_never_calls_the_owner_model(iso, monkeypatch):  # noqa: F811
    w = iso

    def boom(*a, **k):
        raise AssertionError("речь человека пространства ушла в модель владельца")
    monkeypatch.setattr(place, "ask", boom)
    code, card = call(w, "/api/voice/card", {"text": "поручи Ивану подготовить смету до пятницы"}, who=TESTER)
    assert code == 200 and card["by"] == "words" and card["kind"] == "task" and "смету" in card["title"]
    assert not leaks(card)


def test_labels_for_the_new_open_paths():
    assert access.PERSONAL_TASKS <= access.SPACE_OK and "/api/voice/card" in access.SPACE_OK
    assert not (access.PERSONAL_TASKS & access.SPACE_CLOSED) and "/api/voice/card" not in access.OWNER_ONLY
    assert "/api/tasks/run" in access.OWNER_ONLY or "/api/tasks/run" in access.SPACE_CLOSED


def test_off_by_default_and_only_in_listed_spaces(iso):  # noqa: F811
    """«в alexey-354 не включать»: без записи в ``assistant_spaces`` — понятный отказ, у остальных — работает."""
    w = iso
    w["tok"][OTHER] = w["p"].auth.issue(OTHER)
    w["p"].cfg.assistant_spaces = ["other"]                                    # только other; demo (TESTER) — выключен
    for path, body in (("/api/tasks", None), ("/api/tasks/add", {"title": "x", "next": "y"}),
                       ("/api/voice/card", {"text": "позвонить"})):
        code, out = call(w, path, body, who=TESTER)
        assert code == 403 and out["code"] == "space" and "не включена" in out["error"], (path, code, out)
    assert titles(w, OTHER) == []                                              # в other — открыто
    w["p"].cfg.assistant_spaces = []
    assert call(w, "/api/tasks", who=OTHER)[0] == 403                          # пусто — выключено везде
    assert call(w, "/api/tasks", who=OWNER)[0] == 200                          # владельца не касается


# ---------- ревью Codex #1251: версия при изменении и удалении, гости ссылки ----------

def test_change_and_delete_need_the_version_the_person_saw_and_stale_is_409(iso):  # noqa: F811
    w = iso
    t = add(w, TESTER, "Версия")
    code, out = call(w, "/api/tasks/update", {"id": t["id"], "status": "doing"}, who=TESTER)
    assert code == 400 and "rev" in out["error"]                                   # без версии — нельзя
    code, out = call(w, "/api/tasks/remove", {"id": t["id"]}, who=TESTER)
    assert code == 400 and "rev" in out["error"] and titles(w, TESTER) == ["Версия"]
    code, upd = call(w, "/api/tasks/update", {"id": t["id"], "status": "doing", "rev": t.get("rev", 0)}, who=TESTER)
    assert code == 200 and upd["rev"] == 1
    code, out = call(w, "/api/tasks/update", {"id": t["id"], "status": "done", "rev": 0}, who=TESTER)   # вторая вкладка
    assert code == 409 and out["code"] == "stale"
    code, out = call(w, "/api/tasks/remove", {"id": t["id"], "rev": 0}, who=TESTER)
    assert code == 409 and out["code"] == "stale" and titles(w, TESTER) == ["Версия"]
    code, out = call(w, "/api/tasks/remove", {"id": t["id"], "rev": 1}, who=TESTER)
    assert code == 200 and titles(w, TESTER) == []


def test_guests_of_one_space_link_have_no_personal_tasks():
    """Гости одной ссылки делят виртуальный uid: личный список у них был бы общим."""
    assert access.PERSONAL_TASKS <= access.SLINK_NO
    from gas_pult.routes import tasks as r
    guest = types.SimpleNamespace(who=lambda: ("slink", "member", 7), via=lambda: "slink", panel=None,
                                  terms_uid=lambda: 7)
    with pytest.raises(PermissionError, match="после входа"):
        r.book(guest)
    focus = types.SimpleNamespace(who=lambda: ("focus", "member", 7), via=lambda: "focus", panel=None,
                                  terms_uid=lambda: 7)
    with pytest.raises(PermissionError):
        r.book(focus)
