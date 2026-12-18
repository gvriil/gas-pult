"""Окно пространства не открывается с профилем, файла которого нет (18.12, alexey-354: окна с openrouter при
отсутствующем config/profiles/openrouter.json сразу выходили в пустую оболочку): запасной профиль и понятное
пояснение в окне, а если запасного нет — понятная ошибка человеку, окно не открывается."""

import subprocess

import pytest

from gas_pult import tenants

T = {"slug": "demo", "jurisdiction": "NL", "profile": "openrouter"}


def test_profile_with_file_is_kept():
    assert tenants.usable_profile(T, "", {"openrouter", "zai"}) == ("openrouter", "")
    assert tenants.usable_profile(T, "zai", {"openrouter", "zai"}) == ("zai", "")


def test_missing_file_falls_back_to_space_profile_then_others():
    p, note = tenants.usable_profile(T, "zai", {"openrouter"})
    assert p == "openrouter" and "zai" in note and "не настроен" in note
    p, note = tenants.usable_profile(T, "", {"zai"})                      # профиля пространства тоже нет — другой
    assert p == "zai" and "openrouter" in note


def test_falls_back_to_claude_only_after_owner_login():
    p, note = tenants.usable_profile({**T, "claude_login": True}, "", set())
    assert p == "claude" and "Claude" in note


def test_nothing_usable_is_clear_error_for_human():
    with pytest.raises(RuntimeError, match=r"не настроен.*запасного профиля нет"):
        tenants.usable_profile(T, "", set())
    with pytest.raises(RuntimeError, match="pult-tenant key demo openrouter"):
        tenants.usable_profile(T, "", set())


def test_russian_space_never_falls_back_to_foreign_profile():
    ru = {"slug": "ru", "jurisdiction": "RU", "profile": "gigachat", "claude_login": True}
    with pytest.raises(RuntimeError):
        tenants.usable_profile(ru, "", set())                              # Claude для RU недоступен


def test_new_window_uses_fallback_and_shows_notice(tmp_path, monkeypatch):
    root = tmp_path / "tenants"
    (root / "demo").mkdir(parents=True)
    (root / ".enabled").write_text('{"owner": "x", "tmux": "/usr/bin/tmux"}')
    (root / "demo/tenant.json").write_text(
        '{"jurisdiction": "NL", "profile": "openrouter", "persona": "business_owner"}')
    (root / "demo/budget.json").write_text('{"daily_usd": 3}')
    runs = []

    def fake(args, **kw):
        runs.append(args)
        return subprocess.CompletedProcess(args, 0, "@3\n", "")
    monkeypatch.setattr(tenants.subprocess, "run", fake)
    from gas_pult import tmux
    monkeypatch.setattr(tmux.subprocess, "run", fake)
    monkeypatch.setattr(tenants, "have_profiles", lambda slug: {"zai"})   # openrouter.json нет, есть zai
    assert tenants.new_window("demo", "w", base_root=root) == "@3"
    cmd = next(r for r in runs if "new-window" in r)[-1]
    assert "profiles/zai.json" in cmd and "profiles/openrouter.json" not in cmd and "echo " in cmd
    assert "не настроен" in cmd
    runs.clear()
    monkeypatch.setattr(tenants, "have_profiles", lambda slug: set())
    with pytest.raises(RuntimeError, match="запасного профиля нет"):
        tenants.new_window("demo", "w", base_root=root)
    assert not any("new-window" in r for r in runs)                        # окно не открыто


def test_check_failure_keeps_old_behaviour(monkeypatch):
    from gas_pult import space_models

    def boom(slug):
        raise RuntimeError("tmux недоступен")
    monkeypatch.setattr(space_models, "keys", boom)
    assert tenants.have_profiles("demo") is None
