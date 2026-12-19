"""«В напоминание…» у сообщения для человека пространства (GAS-122 PR3b): ``space_remind.add`` ставит напоминание той же
командой ``napomni``, что и агент; пояс — из настроек человека (только из справочника); отказы — понятным текстом;
маршрут открыт человеку в своём пространстве и закрыт без него. Режимы хранения: ``GAS_PULT_TEST_STORAGE``."""

import shlex

import pytest

from gas_pult import access, routes, space_remind, space_sessions


@pytest.fixture
def sh(monkeypatch):
    calls = []

    def fake(slug, script, timeout=30):
        calls.append(script)
        if "echo OK || echo NO" in script:
            return "OK\n"
        return "напомню: завтра, 10:00 · id ab12cd\n"
    monkeypatch.setattr(space_sessions, "sh", fake)
    monkeypatch.setattr(space_remind, "install", lambda slug, timeout=30: calls.append("INSTALL"))
    return calls


def test_add_runs_the_same_napomni_command_with_the_persons_zone(sh):
    out = space_remind.add("demo-1", "  Позвонить   поставщику  ", "2099-01-01T10:00", "Europe/Moscow", personal=True)
    assert out.startswith("напомню:")
    cmd = sh[-1]
    parts = shlex.split(cmd)
    assert parts[0].endswith("napomni") and parts[1] == "Позвонить поставщику"
    assert parts[parts.index("--at") + 1] == "2099-01-01 10:00" and parts[parts.index("--tz") + 1] == "Europe/Moscow"
    assert "--personal" in parts and "INSTALL" not in sh


def test_no_zone_unknown_zone_and_work_scope(sh):
    space_remind.add("demo-1", "Позвонить", "2099-01-01 10:00")
    assert "--tz" not in sh[-1] and "--personal" not in sh[-1]
    n = len(sh)
    with pytest.raises(ValueError, match="часового пояса"):                  # пояс — только из справочника
        space_remind.add("demo-1", "Позвонить", "2099-01-01 10:00", "Не/Зона; rm -rf /")
    assert len(sh) == n                                                      # до пространства дело не дошло


def test_installs_napomni_when_it_is_missing(monkeypatch):
    calls = []
    monkeypatch.setattr(space_sessions, "sh",
                        lambda slug, script, timeout=30: "NO\n" if "echo NO" in script else "ok\n")
    monkeypatch.setattr(space_remind, "install", lambda slug, timeout=30: calls.append(slug))
    space_remind.add("demo-1", "Позвонить", "2099-01-01 10:00")
    assert calls == ["demo-1"]


@pytest.mark.parametrize("title,at,why", [("", "2099-01-01 10:00", "нет текста"), ("x", "", "когда напомнить"),
                                          ("x", "завтра", "когда напомнить")])
def test_bad_input_is_refused_before_touching_the_space(sh, title, at, why):
    with pytest.raises(ValueError, match=why):
        space_remind.add("demo-1", title, at)
    assert sh == []


def test_napomni_refusal_becomes_a_clear_error(monkeypatch):
    def fake(slug, script, timeout=30):
        if "echo NO" in script:
            return "OK\n"
        raise RuntimeError("не записал: это время уже прошло: 2000-01-01 10:00 — уточните дату и время")
    monkeypatch.setattr(space_sessions, "sh", fake)
    with pytest.raises(ValueError, match="время уже прошло"):
        space_remind.add("demo-1", "x", "2000-01-01 10:00")


def test_route_is_open_to_the_person_in_the_space_and_declared():
    assert "/api/space/remind" in routes.POST and "/api/space/remind" in access.SPACE_OK
    assert "/api/space/remind" not in access.OWNER_ONLY and "/api/space/remind" not in access.SPACE_CLOSED
