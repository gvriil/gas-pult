"""Общее ядро ``Core``: бот (``Pult``) и панель (``Panel``) разделяют единые хранилища и tmux."""

from __future__ import annotations

import pytest

from gas_pult import spaces
from gas_pult.bot import Pult
from gas_pult.config import Config
from gas_pult.core import Core
from gas_pult.webapp import Panel


def _cfg(tmp_path, monkeypatch) -> Config:
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path))
    return Config(token="0:test", owners=[1], session="gp-core-test")


def test_panel_and_pult_share_single_core_instances(tmp_path, monkeypatch):
    """Panel и его Pult не дублируют общие хранилища и видят один и тот же Routed tmux."""
    panel = Panel(_cfg(tmp_path, monkeypatch))
    pult = panel.pult
    core = panel.core

    assert pult.core is core
    assert isinstance(core.tmux, spaces.Routed)
    assert panel.tmux is core.tmux
    assert pult.tmux is core.tmux
    assert pult.fallback.tmux is core.tmux

    for panel_attr, pult_attr, core_attr in (
        ("people", "people", "people"),
        ("logins", "logins", "logins"),
        ("email", "mail", "email"),
        ("events", "events", "events"),
        ("funnel", "funnel", "funnel"),
        ("offer_tg", "offer_tg", "offer_tg"),
        ("tasks", "tasks", "tasks"),
        ("focus", "focus", "focus"),
        ("journal", "journal", "journal"),
        ("login", "login", "login"),
    ):
        assert getattr(panel, panel_attr) is getattr(core, core_attr), panel_attr
        assert getattr(pult, pult_attr) is getattr(core, core_attr), pult_attr

    assert panel.projects is core.projects
    assert panel.people.virtual == panel.focus.person
    assert pult.people.virtual == panel.focus.person


def test_explicit_core_injection_in_pult_and_panel(tmp_path, monkeypatch):
    """Pult и Panel принимают готовый Core через конструктор (композиция без скрытого создания)."""
    cfg = _cfg(tmp_path, monkeypatch)
    fake_tmux = object()
    core = Core(cfg, tmux_client=fake_tmux, home="/tmp/custom-home")

    pult = Pult(cfg, core=core)
    panel = Panel(cfg, core=core)

    assert pult.core is core
    assert panel.core is core
    assert panel.pult.core is core
    assert pult.tmux is fake_tmux
    assert panel.tmux is fake_tmux
    assert pult.home == "/tmp/custom-home"
    assert panel.projects is core.projects


def test_pult_on_sid_change_reuses_core_projects(tmp_path, monkeypatch):
    """Смена sid запасным поставщиком обновляет общий core.projects и core.focus."""
    cfg = _cfg(tmp_path, monkeypatch)
    pult = Pult(cfg)
    calls = []
    monkeypatch.setattr(pult.core.projects, "of_path", lambda data, path: "proj-1")
    monkeypatch.setattr(pult.core.projects, "supersede", lambda old, new, pid: calls.append((old, new, pid)))
    adopted = []
    monkeypatch.setattr(pult.core.focus, "adopt_copy", lambda old, new, toks: adopted.append((old, new, toks)))

    pult._on_sid_change({"path": "/work/demo", "focus": "tok1"}, "sid-old", "sid-new")

    assert calls == [("sid-old", "sid-new", "proj-1")]
    assert adopted == [("sid-old", "sid-new", ["tok1"])]


def test_panel_rejects_raw_tmux_core(tmp_path, monkeypatch):
    """Panel требует Routed tmux: передача сырого Core(cfg) падает сразу в __init__, а не на первом запросе."""
    cfg = _cfg(tmp_path, monkeypatch)
    with pytest.raises(TypeError, match="Routed"):
        Panel(cfg, core=Core(cfg))

    panel = Panel(cfg, core=Core.for_panel(cfg))
    assert isinstance(panel.tmux, spaces.Routed)


def test_core_rejects_mismatched_data_dir(tmp_path, monkeypatch):
    """Передача Core от другого каталога данных отклоняется в Pult и Panel."""
    d1, d2 = tmp_path / "a", tmp_path / "b"
    d1.mkdir()
    d2.mkdir()
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(d1))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(d1))
    cfg1 = Config(token="0:test", owners=[1], session="s1")
    core1 = Core.for_panel(cfg1)

    class _OtherCfg(Config):
        @property
        def data(self):
            return d2

    cfg2 = _OtherCfg(token="0:test", owners=[1], session="s2")
    with pytest.raises(ValueError, match=r"core\.cfg\.data"):
        Pult(cfg2, core=core1)
    with pytest.raises(ValueError, match=r"core\.cfg\.data"):
        Panel(cfg2, core=core1)


def test_pult_focus_cached_property_reuses_core(tmp_path, monkeypatch):
    """После сброса pult.focus cached_property возвращает тот же core.focus, не создавая дубль."""
    pult = Pult(_cfg(tmp_path, monkeypatch))
    first = pult.focus
    del pult.focus
    assert pult.focus is first
    assert pult.focus is pult.core.focus
