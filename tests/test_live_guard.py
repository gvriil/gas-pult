"""Панель на боевых данных и боевых пространствах стартует только как боевая служба (GAS_PULT_LIVE=1 в юните); копия для
разработки — на временных папках (26.12: четыре dev-копии на боевой pult.sqlite3 гоняли циклы и ≈135 sudo в минуту)."""
import pytest

from gas_pult import tenants, webapp


@pytest.fixture
def real_paths(monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))           # «боевая» папка данных — под tmp
    monkeypatch.delenv("GAS_PULT_DATA_DIR", raising=False)
    monkeypatch.delenv("GAS_PULT_TENANTS_ROOT", raising=False)
    monkeypatch.delenv("GAS_PULT_CONFIG_DIR", raising=False)
    return tmp_path


def test_live_service_is_allowed(real_paths, monkeypatch):
    monkeypatch.setattr(tenants, "enabled", lambda base_root=None: True)
    assert webapp.live_refusal({"GAS_PULT_LIVE": "1"}) is None


def test_dev_on_real_data_or_tenants_is_refused_with_how_to(real_paths, monkeypatch):
    monkeypatch.setattr(tenants, "enabled", lambda base_root=None: True)
    why = webapp.live_refusal({})
    assert "боевая папка данных" in why.lower() and "боевые пространства" in why
    assert "GAS_PULT_DATA_DIR" in why and "GAS_PULT_TENANTS_ROOT" in why and "CONTRIBUTING" in why
    assert webapp.live_refusal({"GAS_PULT_LIVE": "0"})                              # только «1» — боевая


def test_pointing_env_at_live_paths_does_not_bypass(real_paths, monkeypatch, tmp_path):
    monkeypatch.setattr(tenants, "enabled", lambda base_root=None: True)
    live = real_paths / ".local" / "share" / "gas-pult"
    why = webapp.live_refusal({"GAS_PULT_DATA_DIR": str(live), "GAS_PULT_TENANTS_ROOT": str(tenants.ROOT)})
    assert "боевая папка данных" in why.lower() and "боевые пространства" in why     # заданы, но равны боевым
    link = tmp_path / "link"
    link.symlink_to(real_paths)
    assert webapp.live_refusal({"GAS_PULT_DATA_DIR": str(link / ".local" / "share" / "gas-pult"),
                                "GAS_PULT_TENANTS_ROOT": "/tmp/t"})                  # через ссылку — тоже боевая


def test_dev_on_temp_dirs_is_allowed(real_paths, monkeypatch):
    monkeypatch.setattr(tenants, "enabled", lambda base_root=None: True)
    assert webapp.live_refusal({"GAS_PULT_DATA_DIR": "/tmp/x", "GAS_PULT_TENANTS_ROOT": "/tmp/t"}) is None


def test_serve_refuses_before_touching_anything(real_paths, monkeypatch):
    monkeypatch.setattr(tenants, "enabled", lambda base_root=None: True)
    monkeypatch.delenv("GAS_PULT_LIVE", raising=False)
    started = []
    monkeypatch.setattr(webapp, "Panel", lambda cfg: started.append(1))            # Panel — первое, что трогает данные
    with pytest.raises(SystemExit) as e:
        webapp.serve(object(), 0)
    assert "GAS_PULT_LIVE" in str(e.value) and started == []
    assert not (real_paths / ".local" / "share" / "gas-pult").exists()              # в боевую папку ничего не писали


def test_live_unit_dropin_documented():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "CONTRIBUTING.md").read_text("utf-8")
    assert "GAS_PULT_LIVE=1" in text and "mktemp -d" in text
