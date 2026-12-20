"""Тесты PR 5 («Лагода» v2): логотипы в подменю, 1–2 шага подключений без терминала, setup/logout, codex/login, i18n."""

import types
from pathlib import Path

from gas_pult import access
from gas_pult.routes import model_keys

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
INDEX = (
    (WEB / "index.html").read_text(encoding="utf-8")
    + (WEB / "index.html").with_name("js").joinpath("sheets.js").read_text(encoding="utf-8")
    + "".join((WEB / "js" / f"{n}.js").read_text(encoding="utf-8") for n in ("connviews", "setupviews", "accountviews"))
)
EXEC = (WEB / "js/executors.js").read_text(encoding="utf-8")
PICK = (WEB / "js/picker.js").read_text(encoding="utf-8")
CONN = (WEB / "js/connections.js").read_text(encoding="utf-8")
LOGOS = (WEB / "js/logos.js").read_text(encoding="utf-8")
TC = (WEB / "js/toolcard.js").read_text(encoding="utf-8")
CSS = (WEB / "css/components.css").read_text(encoding="utf-8")


def test_brand_logos_and_balanced_submenu_styles():
    for slug in ("claude", "openai", "google", "openrouter", "deepseek", "zai", "nvidia", "yandex", "gigachat"):
        assert f"{slug}:" in LOGOS, slug
    assert 'claude: "claude"' in LOGOS and 'codex: "openai"' in LOGOS and 'antigravity: "google"' in LOGOS
    assert "brandBadge(" in EXEC and "loadLogos" in EXEC
    assert "pLogo(" in PICK and "loadPickLogos" in PICK
    assert "var(--bg-app)" not in CONN and "var(--bg-canvas)" in CONN
    assert 'class="tl-head"' in CONN
    for tok in (".mono", ".brand-ic", ".tiles", ".tile", ".hero", ".pop", ".xp-cli"):
        assert tok in CSS, tok


def test_native_1_2_step_connections_and_zero_terminal_auth_ui():
    assert "в терминале сервера — codex login" not in INDEX
    assert 'id="cxLoginBtn"' in INDEX and "/api/codex/login" in INDEX
    assert "mcpAutoLogin" in INDEX and "Подключить и войти" in INDEX
    assert "/api/setup/logout" in INDEX and "Выйти везде и войти заново" in INDEX
    assert "data-codex-login" in EXEC and "data-agy-open" in EXEC and 'class="xp-cli"' in EXEC
    assert "AGY_EFFORTS" in PICK and "командой <code>/model</code>" not in PICK
    assert 'o.note_ru ? `<small>' in TC and 'Напишите ${tcWho()}' in TC


def test_language_consistency_and_info_icon():
    assert "info: '<circle" in INDEX
    assert 'LL("s.help", "Подсказать")' in INDEX
    assert '$("helpBtn").innerHTML = ic("help") + "<span>Подсказать</span>";' not in INDEX


def test_setup_logout_and_codex_login_routes_owner_only(tmp_path, monkeypatch):
    assert "/api/setup/logout" in access.OWNER_ONLY
    assert "/api/codex/login" in access.OWNER_ONLY
    assert "/api/setup/logout" in model_keys.POST
    assert "/api/codex/login" in model_keys.POST

    exited = []

    class FakeTmux:
        def scope(self, _):
            class _Ctx:
                def __enter__(self_inner):
                    return None

                def __exit__(self_inner, *a):
                    return False

            return _Ctx()

        def windows(self):
            return [
                {"id": "@111", "harness": "claude", "profile": "", "mark": "claude", "sleep": False},
                {"id": "@92", "harness": "claude", "profile": "openrouter", "mark": "openrouter", "sleep": False},
                {"id": "@38", "harness": "claude", "profile": "", "mark": "", "sleep": True},
                {"id": "@6", "harness": "antigravity", "profile": "", "mark": "antigravity", "sleep": False},
            ]

        def keys(self, wid, *ks):
            pass

        def paste(self, wid, text):
            exited.append((wid, text))

    called = []
    monkeypatch.setattr(
        model_keys.subprocess, "run",
        lambda cmd, **kw: (called.append(cmd), types.SimpleNamespace(returncode=0, stdout="", stderr=""))[1],
    )
    panel = types.SimpleNamespace(
        cfg=types.SimpleNamespace(data=tmp_path, claude="claude"),
        tmux=FakeTmux(),
        _setup=(123.0, {"ready": True}),
    )
    req = types.SimpleNamespace(panel=panel)
    res = model_keys.setup_logout(req, {})
    assert res["ok"] is True and res["exited"] == 1
    assert exited == [("@111", "/exit")]
    assert called == [["claude", "auth", "logout"]]
    assert panel._setup == (0, {})
