"""Аккаунты поставщиков пространства и запуск «не тем» входом (GAS, заменяет #646 на свежем main).

Без сети, платных вызовов и tmux: проверка трёх слоёв (пользователь Пульта, вход OAuth, ключ), маршрут
``/api/provider-accounts`` (только владелец), ``home`` человека в запасном переключении и остановка смены модели
до закрытия окна, если выбран другой аккаунт или поставщик недоступен.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import fallback, provider_accounts, providers, transcripts, webapp
from gas_pult.config import Config


def _write_chat(tmp_path, monkeypatch, records, *, claude_cfg: Path | None = None) -> tuple[str, str, Path]:
    projects_dir = tmp_path / "claude" / "projects"
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", projects_dir)
    if claude_cfg is not None:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_cfg))
    else:
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    proj = tmp_path / "proj-demo"
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "CLAUDE.md").write_text("# Память проекта\nРешение: работать через OpenRouter.\n", encoding="utf-8")
    sid = str(uuid.uuid4())
    jdir = transcripts.project_dir(str(proj), home=None)
    jdir.mkdir(parents=True, exist_ok=True)
    jfile = jdir / f"{sid}.jsonl"
    jfile.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    return str(proj), sid, jfile


def _panel(tmp_path, monkeypatch, state: dict, keys: dict):
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(providers, "load_keys", lambda: dict(keys))
    p = webapp.Panel(Config(token="1:T", owners=[1], models=["opus", "sonnet", "haiku"], region="DE"))
    monkeypatch.setattr(p.pult, "state", lambda: dict(state))
    monkeypatch.setattr(p.pult, "set_state", lambda **kw: state.update(kw))
    monkeypatch.setattr(p.pult, "home_of", lambda w: None)
    monkeypatch.setattr(p, "countries", lambda uid: {"DE"})
    monkeypatch.setattr(p, "need_claude", lambda: None)
    opened: list[dict] = []
    closed_ids: list[str] = []

    def fake_new_window(name, path, cmd, **kw):
        wid = f"@{20 + len(opened)}"
        opened.append({"id": wid, "name": name, "path": path, "cmd": cmd, **kw})
        return wid

    monkeypatch.setattr(p.tmux, "new_window", fake_new_window)
    monkeypatch.setattr(p.tmux, "window", lambda wid: None)
    monkeypatch.setattr(p.tmux, "windows", list)
    monkeypatch.setattr(p, "close", lambda w: closed_ids.append(w["id"]) or "закрыто")
    monkeypatch.setattr(p, "busy_sid", lambda *a: None)
    monkeypatch.setattr(p, "mark_by", lambda *a: None)
    p._test_opened = opened
    p._test_closed = closed_ids
    return p




def test_account_guard_three_layers_new_and_old_chat(tmp_path, monkeypatch):
    """Проверка всех 3 слоёв (pult_user, oauth_session, provider_key) на новом и старом чате."""
    cfg_dir = tmp_path / "cc-home"
    cfg_dir.mkdir(parents=True)
    # Текущий OAuth Claude — second@example.com
    (cfg_dir / ".claude.json").write_text(json.dumps({
        "oauthAccount": {"accountUuid": "acc-current-222", "organizationUuid": "org-current-222",
                         "emailAddress": "current@example.com"}
    }), encoding="utf-8")

    # Старый чат начат под ЧУЖИМ OAuth-аккаунтом acc-old-111
    proj, old_sid, _ = _write_chat(tmp_path, monkeypatch, [
        {"type": "user", "accountUuid": "acc-old-111", "organizationUuid": "org-old-111",
         "message": {"role": "user", "content": "старое сообщение"}},
    ], claude_cfg=cfg_dir)

    keys_selected = {"openrouter": "sk-or-selected-1111"}
    keys_foreign = {"openrouter": "sk-or-foreign-9999"}
    state = {}
    state["provider_accounts"] = provider_accounts.select(state, "openrouter", keys=keys_selected)
    state["provider_accounts"] = provider_accounts.select(state, "claude", home=cfg_dir)

    # Слой 1: provider_key — несовпадение ключа останавливает и НОВЫЙ, и СТАРЫЙ чат
    for sid_val in ("", old_sid):
        with pytest.raises(provider_accounts.AccountMismatchError) as exc:
            provider_accounts.verify_launch("openrouter", state, path=proj, sid=sid_val, keys=keys_foreign)
        assert exc.value.layer == "provider_key"
        assert "9999" in str(exc.value) and "1111" in str(exc.value)

    # С правильным ключом — старый чат на API-поставщике работает (OAuth Claude не мешает!)
    provider_accounts.verify_launch("openrouter", state, path=proj, sid=old_sid, keys=keys_selected)

    # Слой 2: oauth_session — старый чат с чужим accountUuid останавливается при запуске на Claude
    with pytest.raises(provider_accounts.AccountMismatchError) as exc_old:
        provider_accounts.verify_launch("claude", state, path=proj, sid=old_sid)
    assert exc_old.value.layer == "oauth_session"
    assert "acc-old-" in str(exc_old.value)

    # Слой 2 (новый чат): если .claude.json подменили на другой аккаунт — остановка даже на новом чате!
    (cfg_dir / ".claude.json").write_text(json.dumps({
        "oauthAccount": {"accountUuid": "acc-stranger-333", "organizationUuid": "org-stranger-333",
                         "emailAddress": "stranger@example.com"}
    }), encoding="utf-8")
    with pytest.raises(provider_accounts.AccountMismatchError) as exc_new:
        provider_accounts.verify_launch("claude", state, path=proj, sid="")
    assert exc_new.value.layer == "oauth_session"
    assert "stranger@example.com" in str(exc_new.value)

    # Слой 3: pult_user — окно владельца не берёт другой пользователь; владелец сам перезапускает окна людей
    w_owner = {"id": "@5", "by": "1", "path": proj, "sid": old_sid}
    with pytest.raises(provider_accounts.AccountMismatchError) as exc_user:
        provider_accounts.verify_launch("openrouter", state, path=proj, sid=old_sid, w=w_owner, uid=777, owners=[1],
                                        keys=keys_selected)
    assert exc_user.value.layer == "pult_user"
    other_home = tmp_path / "people" / "777" / "claude"
    w_other = {"id": "@6", "by": "777", "path": proj, "sid": old_sid}
    provider_accounts.verify_launch("openrouter", state, path=proj, sid=old_sid, home=other_home, w=w_other, uid=1,
                                    owners=[1], keys=keys_selected)                    # владелец — не подхват

    # Свой вход человека (home) выбор владельца по Claude не касается
    provider_accounts.verify_launch("claude", state, path=proj, sid="", home=other_home)

    # Клиентское пространство (space) НЕ наследует мастер-аккаунт владельца
    provider_accounts.verify_launch("openrouter", state, path=proj, sid="", keys=keys_foreign, is_client_space=True)


def test_fallback_keeps_person_home(tmp_path, monkeypatch):
    """fallback.Switcher: передаёт home=people.home_of(w) — окно человека не подхватит ``~/.claude`` владельца."""
    proj, sid, _ = _write_chat(tmp_path, monkeypatch, [])
    user_home = tmp_path / "people" / "42" / "claude"
    user_home.mkdir(parents=True)
    monkeypatch.setattr(fallback.people, "home_of", lambda w: user_home)
    respawned: list[str] = []
    said: list[str] = []
    tmux = SimpleNamespace(respawn=lambda wid, path, cmd, **kw: respawned.append(cmd))
    keys = {"openrouter": "sk-or-1111", "zai": "sk-zai-2222"}

    st_on = {"fallback_chain": ["openrouter", "zai"]}
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(providers, "load_keys", lambda: dict(keys))
    w = {"id": "@1", "name": "demo", "path": proj, "sid": sid, "profile": "openrouter"}
    sw_on = fallback.Switcher(tmux, lambda: st_on, "claude", "DE", say=said.append, keys=lambda: keys)
    sw_on.act(w, "rate", 429)
    assert len(respawned) == 1
    assert f"CLAUDE_CONFIG_DIR={user_home}" in respawned[0]


def test_restart_stops_on_other_account_and_lists_alternatives(tmp_path, monkeypatch):
    """Смена модели с чужим ключом или без баланса останавливается ДО закрытия окна, с причиной и вариантами."""
    proj, sid, _ = _write_chat(tmp_path, monkeypatch, [])
    keys = {"openrouter": "sk-or-foreign-9999", "zai": "sk-zai-3333"}
    state: dict = {"provider_accounts": provider_accounts.select({}, "openrouter", keys={"openrouter": "sk-or-1111"})}
    panel = _panel(tmp_path, monkeypatch, state, keys)
    w = {"id": "@10", "name": "pilot", "path": proj, "sid": sid, "profile": "deepseek", "mark": "deepseek",
         "harness": "claude", "by": "1"}
    with pytest.raises(provider_accounts.AccountMismatchError) as exc:
        panel.restart(w, "openrouter", keep=True, uid=1)
    assert exc.value.layer == "provider_key" and "9999" in str(exc.value)
    assert panel._test_closed == [] and panel._test_opened == []

    state.pop("provider_accounts")
    state["no_balance"] = {"zai": time.time()}                       # Z.ai без баланса — причина и другой поставщик
    with pytest.raises(ValueError) as exc2:
        panel.restart(w, "zai", keep=True, uid=1)
    assert "баланс" in str(exc2.value).lower() and "OpenRouter" in str(exc2.value) and "Claude" not in str(exc2.value)
    assert panel._test_closed == [] and panel._test_opened == []


def test_provider_accounts_api_owner_only(tmp_path, monkeypatch):
    """GET/POST /api/provider-accounts: фиксирует и снимает выбор аккаунта для рабочего пространства."""
    from gas_pult import access
    from gas_pult.routes import model_keys

    assert "/api/provider-accounts" in access.OWNER_ONLY
    keys = {"openrouter": "sk-or-1234", "zai": "sk-zai-5678"}
    monkeypatch.setattr(providers, "load_keys", lambda: dict(keys))
    state: dict = {}
    handler = SimpleNamespace(panel=SimpleNamespace(pult=SimpleNamespace(
        state=lambda: dict(state), set_state=lambda **kw: state.update(kw),
    )))

    res = model_keys.provider_accounts_set(handler, {"provider": "openrouter", "action": "select"})
    or_row = next(x for x in res["providers"] if x["provider"] == "openrouter")
    assert or_row["match"] is True and or_row["selected"]["tail"] == "…1234"
    assert or_row["selected"]["scope"] == "workspace"

    # Подменяем ключ → GET показывает несовпадение на слое provider_key
    monkeypatch.setattr(providers, "load_keys", lambda: {"openrouter": "sk-or-9999"})
    res2 = model_keys.provider_accounts_get(handler, {})
    or_row2 = next(x for x in res2["providers"] if x["provider"] == "openrouter")
    assert or_row2["match"] is False and or_row2["mismatch"]["layer"] == "provider_key"

    # Снимаем фиксацию
    res3 = model_keys.provider_accounts_set(handler, {"provider": "openrouter", "action": "clear"})
    or_row3 = next(x for x in res3["providers"] if x["provider"] == "openrouter")
    assert or_row3["selected"] is None and or_row3["match"] is True


