"""Памятка агенту в CLAUDE.md пространства (персона business_owner, штаб 19.12): язык, роль, имя помощника, правило
«людям ничего без «да» владельца»; блок napomni и чужой текст не трогаем."""

import json
import os

import pytest

from gas_pult import space_claudemd as sc
from gas_pult import space_remind, tenant_admin, tenants

T = {"slug": "demo", "persona": "business_owner"}


def test_block_has_language_role_name_and_no_send_rule():
    b = sc.block(T)
    assert b.startswith(sc.BEGIN) and b.endswith(sc.END)
    assert "Тебя зовут Лагода" in b and "помощник владельца бизнеса" in b and "по-русски" in b
    assert "ничего не пиши и ничего не отправляй" in b and "«да»" in b
    assert "Тебя зовут Мира" in sc.block({**T, "assistant": "Мира"})


@pytest.mark.parametrize("bad", ["", "  ", "x" * 31, "A`B", "<b>", "[x]", "a\x00b"])
def test_assistant_name_is_checked(bad):
    with pytest.raises(ValueError):
        sc.check_name(bad)


def test_merge_appends_replaces_and_keeps_other_blocks():
    own = f"# Мои правила\nтекст\n\n{space_remind.HINT}\n"
    one = sc.merge(own, sc.block(T))
    assert one.startswith("# Мои правила") and space_remind.HINT in one and sc.BEGIN in one
    renamed = sc.merge(one, sc.block({**T, "assistant": "Мира"}))
    assert renamed.count(sc.BEGIN) == 1 and "Мира" in renamed and "Лагода" not in renamed.split(sc.BEGIN)[1]
    assert space_remind.HINT in renamed and renamed.startswith("# Мои правила")
    assert sc.merge(renamed, sc.block({**T, "assistant": "Мира"})) == renamed        # повтор — без изменений
    assert sc.merge("", sc.block(T)) == sc.block(T) + "\n"


def _space(tmp_path, monkeypatch, persona="business_owner", **extra):
    lay = tenant_admin.Layout(tmp_path / "srv", tmp_path / "etc")
    base = lay.tenants / "demo"
    (base / "config/claude").mkdir(parents=True)
    (base / "tenant.json").write_text(json.dumps({"title": "Д", "persona": persona, "profile": "openrouter", **extra}))
    (base / "budget.json").write_text('{"daily_usd": 3}')
    monkeypatch.setattr(tenant_admin, "_uid", lambda u: None)
    monkeypatch.setattr(tenant_admin, "_gid", lambda g: None)
    monkeypatch.setattr(tenant_admin.shutil, "chown", lambda *a, **k: None)
    return lay, base / "config/claude/CLAUDE.md"


def test_install_persona_writes_keeps_existing_and_is_idempotent(tmp_path, monkeypatch):
    lay, md = _space(tmp_path, monkeypatch, assistant="Мира")
    md.write_text(f"Свои заметки клиента\n\n{space_remind.HINT}\n")
    s = tenant_admin.Sys(out=lambda *_: None)
    tenant_admin.install_persona(lay, s, "demo")
    text = md.read_text()
    assert text.startswith("Свои заметки клиента") and space_remind.HINT in text and "Тебя зовут Мира" in text
    assert os.stat(md).st_mode & 0o777 == 0o600
    tenant_admin.install_persona(lay, s, "demo")
    assert md.read_text() == text


def test_install_persona_only_for_business_owner(tmp_path, monkeypatch):
    lay, md = _space(tmp_path, monkeypatch, persona="developer")
    tenant_admin.install_persona(lay, tenant_admin.Sys(out=lambda *_: None), "demo")
    assert not md.exists()


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    lay, md = _space(tmp_path, monkeypatch)
    out = []
    tenant_admin.install_persona(lay, tenant_admin.Sys(dry=True, out=out.append), "demo")
    assert not md.exists() and any("CLAUDE.md" in x for x in out)


def test_meta_keeps_assistant_name_between_updates():
    m = tenant_admin.meta_of(None, "demo", assistant="Мира")
    assert m["assistant"] == "Мира"
    assert tenant_admin.meta_of(m, "demo")["assistant"] == "Мира"                  # create без --assistant — прежнее
    assert "assistant" not in tenant_admin.meta_of(None, "demo")
    assert tenants.check_persona("business_owner") == "business_owner"


# --- часовой пояс нового пространства (штаб 19.12): из страны, ключ --tz важнее ---------------------------------------

def test_tz_table_and_override():
    assert tenants.tz_of({"jurisdiction": "RU"}) == "Europe/Moscow"
    assert tenants.tz_of({"jurisdiction": "ae"}) == "Asia/Dubai"
    assert tenants.tz_of({"jurisdiction": "RU", "tz": "Asia/Yekaterinburg"}) == "Asia/Yekaterinburg"   # --tz важнее
    assert tenants.tz_of({"jurisdiction": "XX"}) == "" and tenants.tz_of({}) == ""
    assert tenants.check_tz("Europe/Berlin") == "Europe/Berlin" and tenants.check_tz("") == ""
    with pytest.raises(ValueError, match="часового пояса"):
        tenants.check_tz("Mars/Olympus")


def test_meta_keeps_tz():
    m = tenant_admin.meta_of(None, "demo", tz="Europe/Madrid")
    assert m["tz"] == "Europe/Madrid" and tenant_admin.meta_of(m, "demo")["tz"] == "Europe/Madrid"
    with pytest.raises(ValueError):
        tenant_admin.meta_of(None, "demo", tz="nope")


def test_install_tz_writes_once_and_never_overwrites_choice(tmp_path, monkeypatch):
    lay, _ = _space(tmp_path, monkeypatch, jurisdiction="DE")
    s = tenant_admin.Sys(out=lambda *_: None)
    f = tenants.paths("demo", lay.tenants)["home"] / ".lagoda/settings.json"
    tenant_admin.install_tz(lay, s, "demo")
    assert json.loads(f.read_text()) == {"tz": "Europe/Berlin"} and os.stat(f).st_mode & 0o777 == 0o600
    f.write_text(json.dumps({"tz": "Asia/Tokyo", "x": 1}))                    # человек выбрал сам
    tenant_admin.install_tz(lay, s, "demo")
    assert json.loads(f.read_text()) == {"tz": "Asia/Tokyo", "x": 1}


def test_install_tz_without_country_or_dry_run_writes_nothing(tmp_path, monkeypatch):
    lay, _ = _space(tmp_path, monkeypatch)                                   # страны нет
    f = tenants.paths("demo", lay.tenants)["home"] / ".lagoda/settings.json"
    tenant_admin.install_tz(lay, tenant_admin.Sys(out=lambda *_: None), "demo")
    assert not f.exists()
    lay2, _ = _space(tmp_path / "b", monkeypatch, jurisdiction="NL")
    tenant_admin.install_tz(lay2, tenant_admin.Sys(dry=True, out=lambda *_: None), "demo")
    assert not (tenants.paths("demo", lay2.tenants)["home"] / ".lagoda").exists()
