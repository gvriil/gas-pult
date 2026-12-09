"""Подключает tools/sqlstore_trial.py к тестам (tools/ — не пакет)."""
import importlib.util
from pathlib import Path

_path = Path(__file__).resolve().parents[1] / "tools/sqlstore_trial.py"
_spec = importlib.util.spec_from_file_location("sqlstore_trial", _path)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
run = _mod.run
