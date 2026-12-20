"""Часовой пояс человека (владелец 19.12: «как пользователь захочет, не привязано к региону»): настройка у каждого,
хранится у человека и важнее страны пространства; пояс по стране (TZ_BY_COUNTRY) — только начальное значение;
человеку пространства пояс доходит до его «Напомни …» (napomni), владельцу — только сохраняется."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_simple_mode import call, server  # noqa: F401
from test_tenant_testers import OWNER, world  # noqa: F401
from test_tenant_testers import call as tcall

from gas_pult import people, space_remind, tenants

JS = Path(__file__).parent.parent / "src/gas_pult/web/js/timezone.js"


def test_prefs_store_tz_and_reset(tmp_path):
    p = people.People(tmp_path / "people.json", [1])
    assert "tz" not in p.prefs(5)                                           # не выбран — ключа нет (как раньше)
    assert p.set_prefs(5, tz="Asia/Dubai")["tz"] == "Asia/Dubai" and p.prefs(5)["tz"] == "Asia/Dubai"
    assert p.set_prefs(5, lang="en")["tz"] == "Asia/Dubai"                  # другие настройки пояс не сбрасывают
    assert "tz" not in p.set_prefs(5, tz="") and "tz" not in p.prefs(5)     # «по умолчанию»
    with pytest.raises(ValueError, match="часового пояса"):
        p.set_prefs(5, tz="Mars/Olympus")


def test_prefs_api_saves_tz_for_owner_and_member_without_napomni_for_non_space(server, monkeypatch):  # noqa: F811
    panel, base, _ = server
    called = []
    monkeypatch.setattr(space_remind, "set_tz", lambda slug, tz, **k: called.append((slug, tz)) or True)
    owner, member = panel.auth.issue(1), panel.auth.issue(2)
    for tok in (owner, member):                                              # два режима: владелец и обычный участник
        st, d = call(base, "/api/prefs", {"tz": "Europe/Berlin"}, tok)
        assert st == 200 and d["tz"] == "Europe/Berlin", d
        assert call(base, "/api/meta", token=tok)[1]["prefs"]["tz"] == "Europe/Berlin"
    assert called == []                                                      # без пространства napomni нет
    assert call(base, "/api/prefs", {"tz": "Nowhere/City"}, member)[0] == 400
    assert call(base, "/api/prefs", {"tz": ""}, member)[1].get("tz") is None


def test_space_member_tz_reaches_napomni(world, monkeypatch):  # noqa: F811
    """Человек пространства: выбранный пояс сохраняется у него и уходит в napomni его пространства; владелец —
    только сохраняется (его пространство — сам пульт)."""
    w, called = world, []
    monkeypatch.setattr(space_remind, "set_tz", lambda slug, tz, **k: called.append((slug, tz)) or True)
    code, d = tcall(w, "/api/prefs", {"tz": "Asia/Dubai"})
    assert code == 200 and d["tz"] == "Asia/Dubai" and called == [("demo", "Asia/Dubai")]
    assert tcall(w, "/api/meta")[1]["prefs"]["tz"] == "Asia/Dubai"                  # хранится у человека
    assert tcall(w, "/api/prefs", {"tz": "Nowhere/City"})[0] == 400 and len(called) == 1
    code, d = tcall(w, "/api/prefs", {"tz": "Europe/Madrid"}, who=OWNER)
    assert code == 200 and d["tz"] == "Europe/Madrid" and len(called) == 1             # владельцу napomni не трогаем


def test_set_tz_script_writes_settings_json(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".lagoda").mkdir()
    (home / ".lagoda/settings.json").write_text(json.dumps({"x": 1}))
    r = subprocess.run([sys.executable, "-c", space_remind.SET_TZ, "Asia/Dubai"], capture_output=True, text=True,
                       env={**os.environ, "HOME": str(home)})
    assert r.returncode == 0 and "GPREM:" in r.stdout, r.stderr
    f = home / ".lagoda/settings.json"
    assert json.loads(f.read_text()) == {"x": 1, "tz": "Asia/Dubai"} and os.stat(f).st_mode & 0o777 == 0o600


def test_set_tz_refuses_unknown_zone():
    with pytest.raises(ValueError):
        space_remind.set_tz("demo", "Nowhere/City")
    assert space_remind.set_tz("demo", "") is False


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_city_and_country_search_in_browser_module():
    js = (f"import {{ search }} from {json.dumps(str(JS))};\n"
          "const f = (q) => search(q);\n"
          "console.log(JSON.stringify({ dubai: f('дубай'), ca: f('канада'), de: f('berlin'), ru: f('Россия'),\n"
          " all: f('').length, none: f('qqqzzz'), code: f('Tashkent') }));")
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
    d = json.loads(out.stdout)
    assert "Asia/Dubai" in d["dubai"] and "America/Toronto" in d["ca"] and "Europe/Berlin" in d["de"]
    assert "Europe/Moscow" in d["ru"] and "Asia/Yekaterinburg" in d["ru"] and d["all"] >= 10
    assert d["none"] == [] and "Asia/Tashkent" in d["code"]


# --- один порядок пояса (штаб 19.12, 0015): выбор человека → пояс пространства → браузер лишь подсказка ---------

def test_meta_gives_space_member_the_zone_of_his_space_not_the_phone(world):  # noqa: F811
    """У Алексея prefs.tz пуст, пространство в AE: человеку отдаётся tz_default (Asia/Dubai); владельцу — нет (у него
    нет пространства); свой выбор человека в prefs.tz важнее и tz_default не стирает."""
    import json
    f = world["root"] / "demo" / tenants.META
    f.write_text(json.dumps({**json.loads(f.read_text()), "jurisdiction": "AE"}))
    p = tcall(world, "/api/meta")[1]["prefs"]
    assert p.get("tz_default") == "Asia/Dubai" and "tz" not in p
    assert "tz_default" not in tcall(world, "/api/meta", who=OWNER)[1]["prefs"]
    tcall(world, "/api/prefs", {"tz": "Europe/Berlin"})
    p = tcall(world, "/api/meta")[1]["prefs"]
    assert p["tz"] == "Europe/Berlin" and p["tz_default"] == "Asia/Dubai"       # выбор — поверх, страна — под ним


@pytest.mark.skipif(not shutil.which("node"), reason="нужен node")
def test_browser_rules_reminder_and_today_use_one_order(tmp_path):
    """Лист напоминания и «Сегодня»: prefs.tz → пояс пространства → пояс телефона; «когда» — в этом поясе."""
    src = JS.parent
    js = (f"import {{ local, zoneOf }} from {json.dumps(str(src / 'msgact.js'))};\n"
          "const eff = () => globalThis.meta?.prefs?.tz || globalThis.meta?.prefs?.tz_default || '';\n"
          "globalThis.effTz = eff;\n"
          "const d = new Date('2026-12-20T10:30:00Z'), out = {};\n"
          "globalThis.meta = { prefs: { tz: 'Asia/Dubai', tz_default: 'Europe/Berlin' } };\n"
          "out.own = [zoneOf(), local(d)];\n"
          "globalThis.meta = { prefs: { tz_default: 'Asia/Dubai' } };\n"
          "out.space = [zoneOf(), local(d)];\n"
          "globalThis.meta = { prefs: {} };\n"
          "out.phone = zoneOf() === Intl.DateTimeFormat().resolvedOptions().timeZone;\n"
          "globalThis.meta = { prefs: { tz: 'Nowhere/City' } }; out.bad = local(d).length;\n"
          "console.log(JSON.stringify(out));")
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
    r = json.loads(out.stdout)
    assert r["own"] == ["Asia/Dubai", "2026-12-20T14:30"]  # выбор человека — первым
    assert r["space"] == ["Asia/Dubai", "2026-12-20T14:30"]  # нет выбора — пояс пространства
    assert r["phone"] is True and r["bad"] == 16  # телефон — последним; битый пояс не падает


def test_core_and_brief_use_the_same_rule():
    from pathlib import Path
    src = Path(__file__).parent.parent / "src/gas_pult/web"
    html, brief = (src / "index.html").read_text(encoding="utf-8"), (src / "js/brief.js").read_text(encoding="utf-8")
    assert 'const effTz = () => meta?.prefs?.tz || meta?.prefs?.tz_default || "";' in html
    assert "const tz = effTz() ? { timeZone: effTz() } : {};" in html                # время сообщений в чате
    assert "effTz()" in brief.split("const tzName")[1].split("\n};")[0]              # «Сегодня» — тот же порядок


def test_reset_to_default_returns_napomni_to_space_zone(world, monkeypatch):  # noqa: F811
    """«Вернуть по умолчанию» у человека пространства: napomni тоже возвращается на пояс пространства."""
    import json
    w, called = world, []
    f = w["root"] / "demo" / tenants.META
    f.write_text(json.dumps({**json.loads(f.read_text()), "jurisdiction": "AE"}))
    monkeypatch.setattr(space_remind, "set_tz", lambda slug, tz, **k: called.append((slug, tz)) or True)
    tcall(w, "/api/prefs", {"tz": "Europe/Berlin"})
    tcall(w, "/api/prefs", {"tz": ""})
    assert called == [("demo", "Europe/Berlin"), ("demo", "Asia/Dubai")]
    code, _ = tcall(w, "/api/prefs", {"tz": ""}, who=OWNER)                            # владельцу napomni не трогаем
    assert code == 200 and len(called) == 2
