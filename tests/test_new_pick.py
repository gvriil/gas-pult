"""«Новый чат»: выбор с чипов (модель, интеграции, усилие) доходит до окна — и в «Без проекта» тоже (штаб 21.12, T372).
Проверки те же, что у «Новой сессии в проекте»: имя модели, страна/поставщик; «Без проекта» — только владельцу."""

import pytest

from gas_pult import webapp
from gas_pult.config import Config


@pytest.fixture
def panel(monkeypatch):
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    seen = []
    def open_in(path, profile, person, uid, **kw):
        seen.append((path, profile, person, kw))
        return {"id": "@9"}
    monkeypatch.setattr(p, "open_in", open_in)
    monkeypatch.setattr(p.pult, "projects", lambda: ["/tmp/shop"])
    monkeypatch.setattr(p.pult, "project_window", lambda path: None)
    p.seen = seen
    return p


def test_without_project_goes_to_home_with_the_choice(panel):
    d = panel.new(-1, "claude", None, None, model="claude-sonnet-5-5", mcp_off=["notion"], effort="high")
    path, profile, person, kw = panel.seen[-1]
    assert d == {"id": "@9"} and path == panel.pult.home and profile == "claude" and person is None
    assert kw["model"] == "claude-sonnet-5-5" and kw["effort"] == "high" and kw["mcp_off"]


def test_choice_reaches_project_folder_too_and_junk_is_dropped(panel):
    panel.new(0, "claude", None, None, model="", mcp_off=[], effort="ultra-turbo")
    kw = panel.seen[-1][3]
    assert kw["model"] == "" and kw["mcp_off"] is None and kw["effort"] == ""          # нет выбора / неизвестное усилие


def test_bad_model_name_is_refused_and_member_cannot_use_home(panel):
    with pytest.raises(ValueError, match="модел"):
        panel.new(-1, "claude", None, None, model="rm -rf /")
    with pytest.raises(ValueError):
        panel.new(-1, "claude", 555, None)  # участнику — нет
