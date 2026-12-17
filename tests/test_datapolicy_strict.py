"""Политика данных: запрет доходит до облачного голоса; в строгом режиме неизвестное закрыто."""
import json
from types import SimpleNamespace

import pytest

from gas_pult import datapolicy
from gas_pult.panel.voice import VoicePart

STATES = {"allow": {"class": "PUBLIC"}, "blocked": {"class": "PUBLIC", "blocked": True},
          "unknown": {"class": "?"}, "missing": None, "corrupt": "{"}


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("strict", [False, True])
def test_gate(tmp_path, monkeypatch, state, strict):
    f, item = tmp_path / "policy.json", STATES[state]
    if item is not None:
        f.write_text(item if isinstance(item, str) else json.dumps({"items": {"claude": item, "elevenlabs": item}}))
    monkeypatch.setenv("GAS_PULT_PROVIDERS_POLICY", str(f))
    monkeypatch.setenv("GAS_PULT_DATA_POLICY_STRICT", "1" if strict else "")
    closed = state != "allow" if strict else state == "blocked"
    assert bool(datapolicy.blocked("claude")) is closed
    assert VoicePart.el_ok(SimpleNamespace()) is not closed
