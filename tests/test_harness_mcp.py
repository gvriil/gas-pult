"""Каналы во все harness владельца (21.12): Codex, Antigravity, Hermes, OpenCode — регистрация и снятие без порчи
чужого, с копией; повтор безопасен; в конфигах секретов нет."""

import json
import tomllib

import pytest

from gas_pult import harness_mcp as H
from gas_pult import messengers as M
from gas_pult.messengers import panel

CFG = {"type": "stdio", "command": "/srv/venv/bin/python", "args": ["-m", "gas_pult.messengers.mcp_server", "whatsapp"],
       "env": {"PYTHONPATH": "/srv/src", "GAS_MSG_DIR": "/srv/data/messengers"}}


@pytest.fixture
def cfgs(tmp_path, monkeypatch):
    codex, agy, herm, oc = (tmp_path / "config.toml", tmp_path / "mcp_config.json", tmp_path / "config.yaml",
                            tmp_path / "opencode.json")
    codex.write_text('model = "gpt"\n\n[mcp_servers."github"]\nurl = "http://127.0.0.1:8940/github/mcp"\n')
    agy.write_text(json.dumps({"mcpServers": {"github": {"serverUrl": "http://127.0.0.1:8940/github/mcp"}}}, indent=2))
    herm.write_text("model: x\nmcp_servers:\n  github:\n    url: http://127.0.0.1:8940/github/mcp\nother: 1\n")
    oc.write_text(json.dumps({"$schema": "s", "mcp": {"github": {"type": "remote", "url": "u", "enabled": True}}},
                             indent=2))
    for k, f in (("GAS_CODEX_CONFIG", codex), ("GAS_AGY_MCP", agy), ("GAS_HERMES_CONFIG", herm),
                 ("GAS_OPENCODE_CONFIG", oc)):
        monkeypatch.setenv(k, str(f))
    return codex, agy, herm, oc


def test_register_and_unregister_in_all_four_harnesses(cfgs):
    codex, agy, herm, oc = cfgs
    res = H.register("msg-whatsapp", CFG)
    assert set(res.values()) == {"добавлено"}
    t = tomllib.loads(codex.read_text())
    assert t["mcp_servers"]["msg-whatsapp"]["command"] == CFG["command"] and "github" in t["mcp_servers"]
    assert t["mcp_servers"]["msg-whatsapp"]["env"]["GAS_MSG_DIR"] == "/srv/data/messengers"
    a = json.loads(agy.read_text())["mcpServers"]
    assert a["msg-whatsapp"]["args"][-1] == "whatsapp" and "github" in a
    o = json.loads(oc.read_text())["mcp"]
    assert o["msg-whatsapp"]["type"] == "local" and o["msg-whatsapp"]["command"][0] == CFG["command"] and "github" in o
    y = herm.read_text()
    assert "msg-whatsapp:" in y and "github:" in y and "other: 1" in y and "model: x" in y
    assert list(codex.parent.glob("*.bak-*-gas-pult"))                                   # копия до первой правки
    assert set(H.register("msg-whatsapp", CFG).values()) == {"без изменений"}             # повтор безопасен
    assert set(H.unregister("msg-whatsapp").values()) == {"снято"}
    assert "msg-whatsapp" not in codex.read_text() and "msg-whatsapp" not in herm.read_text()
    assert "msg-whatsapp" not in agy.read_text() and "msg-whatsapp" not in oc.read_text()
    assert "github" in codex.read_text() and "github" in agy.read_text() and "github" in oc.read_text()
    assert "github:" in herm.read_text() and tomllib.loads(codex.read_text())["model"] == "gpt"


def test_missing_harness_is_skipped_and_bad_name_rejected(tmp_path, monkeypatch):
    for k in ("GAS_CODEX_CONFIG", "GAS_AGY_MCP", "GAS_HERMES_CONFIG", "GAS_OPENCODE_CONFIG"):
        monkeypatch.setenv(k, str(tmp_path / "нет" / k))
    assert set(H.register("msg-max", CFG).values()) == {"нет harness"}
    with pytest.raises(ValueError):
        H.register("github", CFG)
    with pytest.raises(ValueError):
        H.register("msg-max", {"command": ""})


def test_hermes_without_section_gets_one_and_no_secret_in_configs(cfgs):
    _, _, herm, _ = cfgs
    herm.write_text("model: x\n")
    H.register("msg-max", {**CFG, "env": {"GAS_MSG_DIR": "/d"}})
    assert herm.read_text().count("mcp_servers:") == 1 and "msg-max:" in herm.read_text()
    for f in cfgs:
        assert "token" not in f.read_text().lower().replace("tokens", "")


def test_panel_ensure_registers_once_and_drop_removes(cfgs, monkeypatch):
    M.consent("whatsapp", 1, True)
    M.write_private(M.svc_dir("whatsapp") / "account.json", json.dumps({"connected": True, "who": "***"}))
    calls = []

    class R:
        returncode = 0
    claude = lambda *a, **k: calls.append(a) or R()                                     # noqa: E731
    assert panel.ensure_mcp("whatsapp", claude=claude) is True and calls and calls[0][0] == "add-json"
    assert "msg-whatsapp" in cfgs[1].read_text()
    n = len(calls)
    assert panel.ensure_mcp("whatsapp", claude=claude) is True and len(calls) == n       # второй раз — без правок
    assert (M.svc_dir("whatsapp") / "mcp-all.json").is_file()
    panel.drop_mcp("whatsapp", claude=claude)
    assert "msg-whatsapp" not in cfgs[1].read_text() and not (M.svc_dir("whatsapp") / "mcp-all.json").exists()
