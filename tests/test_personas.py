"""Роли интерфейса (personas.py): формула возможностей, хранение вида у человека, потолок для сотрудников и проверка
потолка сервером; простой режим (#80) следует за ролью."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from gas_pult import personas, webapp, webauth
from gas_pult.config import Config
from gas_pult.people import People
from gas_pult.personas import ALL, CAPS, PERSONAS, Team, effective


@pytest.fixture(autouse=True)
def dirs(monkeypatch, tmp_path):
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()


# ---------- формула ----------
def test_formula():
    bo, dev = set(PERSONAS["business_owner"]["caps"]), set(PERSONAS["developer"]["caps"])
    # роль добавляет, но не убирает: полный пресет ∪ пресет роли (19.12: «интерфейс у всех как у хозяина»)
    assert effective("business_owner", [], [], ALL) == bo | dev
    # (полный пресет ∪ пресет роли ∪ добавленные) − скрытые
    assert effective("business_owner", ["cap.pm_tasks_deadlines"], ["cap.scenarios_try"], ALL) == \
        (bo | dev) - {"cap.scenarios_try"} | {"cap.pm_tasks_deadlines"}
    # скрытое побеждает добавленное
    assert "cap.dev_terminal" not in effective("developer", ["cap.dev_terminal"], ["cap.dev_terminal"], ALL)
    # ∩ потолок
    assert effective("developer", [], [], {"cap.dev_sessions", "cap.four_tabs"}) == {"cap.dev_sessions"}
    assert effective("business_owner", ["cap.dev_terminal"], [], bo) == bo
    # мусор отбрасывается, неизвестная роль — разработчик (прежний интерфейс)
    assert effective("x", ["cap.nope", 5], None, ALL) == set(PERSONAS["developer"]["caps"])
    assert effective("student", "cap.four_tabs", [], ALL) == set(PERSONAS["student"]["caps"]) | dev


def test_presets_and_catalog():
    assert set(PERSONAS) == {"business_owner", "point_admin", "project_manager", "student", "developer"}
    assert len(CAPS) == 11 and all(set(p["caps"]) <= ALL for p in PERSONAS.values())
    # простой режим из #80 — бизнес-роли и студент; разработчик — прежний интерфейс
    assert {p for p in PERSONAS if personas.simple(personas.preset(p))} == {"business_owner", "point_admin",
                                                                             "student", "project_manager"}
    assert set(personas.SIMPLE) <= {p for p in PERSONAS if personas.simple(personas.preset(p))}
    assert not personas.simple(personas.preset("developer"))
    for lang in ("ru", "en"):
        c = personas.catalog(lang)
        assert [x["id"] for x in c["caps"]] == list(CAPS) and all(x["title"] for x in c["caps"] + c["personas"])
        assert [x["id"] for x in c["sections"]] == ["search", "analytics", "docs", "comms"]
    # у каждого пути API — известная возможность
    assert set(personas.PATH_CAP.values()) <= ALL


def test_change_and_ceiling(tmp_path):
    team = Team(tmp_path / "team.json")
    rec = personas.change({}, "owner", team, 1, "business_owner")
    assert rec == {"persona": "business_owner", "onboarded": True, "added": [], "hidden": []}
    rec = personas.change(rec, "owner", team, 1, add={"cap.pm_tasks_deadlines": True, "cap.scenarios_try": False})
    assert rec["added"] == ["cap.pm_tasks_deadlines"] and rec["hidden"] == ["cap.scenarios_try"]
    rec = personas.change(rec, "owner", team, 1, add={"cap.scenarios_try": True})
    assert rec["hidden"] == [] and rec["added"] == ["cap.pm_tasks_deadlines"]     # в пресете — не храним
    # смена роли целиком — добавления и скрытия с нуля
    assert personas.change(rec, "owner", team, 1, "developer")["added"] == []
    with pytest.raises(ValueError):
        personas.change({}, "owner", team, 1, "boss")
    with pytest.raises(ValueError):
        personas.change({}, "owner", team, 1, add={"cap.nope": True})
    # сотрудник: пока владелец ничего не задал — всё (как было до ролей)
    assert personas.ceiling("staff", team, 2) == set(ALL)
    team.set(["cap.four_tabs", "cap.approvals_yes_no", "cap.assistant_guide"], ["docs", "comms"])
    assert personas.ceiling("staff", team, 2) == {"cap.four_tabs", "cap.approvals_yes_no", "cap.assistant_guide"}
    with pytest.raises(PermissionError):
        personas.change({}, "staff", team, 2, add={"cap.dev_terminal": True})
    v = personas.view({"persona": "developer"}, "staff", team, 2)
    assert v["simple"] is True and v["caps"] == ["cap.approvals_yes_no", "cap.assistant_guide"]
    assert v["sections"] == ["docs", "comms"] and v["can_team"] is False
    # поправка на конкретного человека — поверх общей политики; сброс — снова общая
    team.set(["cap.dev_sessions"], ["search"], uid=2)
    assert personas.ceiling("staff", team, 2) == {"cap.dev_sessions"} and team.sections(2) == ["search"]
    assert personas.ceiling("staff", team, 3) == {"cap.four_tabs", "cap.approvals_yes_no", "cap.assistant_guide"}
    team.set(uid=2, reset=True)
    assert team.sections(2) == ["docs", "comms"]
    with pytest.raises(ValueError):
        team.set(["cap.nope"])
    assert (tmp_path / "team.json").stat().st_mode & 0o777 == 0o600
    # гость и чужой
    assert "cap.dev_models_mcp" not in personas.ceiling("guest", team, 3)
    assert personas.ceiling(None, team, 4) == set()
    assert personas.view({}, "owner", team, 1)["ceiling"] == sorted(ALL)


def test_ui_stored_per_person(tmp_path):
    p = People(tmp_path / "people.json", [1])
    assert p.ui(1) == {} and p.ui("x") == {}
    p.set_ui(1, {"persona": "student", "onboarded": True, "junk": 1})
    assert p.ui(1)["persona"] == "student" and "junk" not in p.ui(1)
    assert (tmp_path / "ui.json").stat().st_mode & 0o777 == 0o600                    # владелец — рядом, 0600
    p.add(2, "member", "Иван")
    p.set_ui(2, {"persona": "point_admin"})
    assert json.loads((tmp_path / "people.json").read_text())["2"]["ui"]["persona"] == "point_admin"
    p.add(2, "viewer", "Иван")                                 # смена прав вид не сбрасывает
    assert p.ui(2)["persona"] == "point_admin"
    p.remove(2)
    assert p.ui(2) == {}


# ---------- сервер ----------
@pytest.fixture
def server(monkeypatch):
    panel = webapp.Panel(Config(token="1:T", owners=[1], region="NL"))
    panel.people.add(2, "member", "Иван")
    panel.people.add(3, "viewer", "Анна")
    for uid in (1, 2, 3):
        panel.people.accept(uid)
        panel.people.set_country(uid, chosen="NL")
    monkeypatch.setattr(panel, "window", lambda wid: {"id": wid, "name": "x", "path": "/tmp/x", "profile": "claude"}
                        if wid == "@1" else None)
    monkeypatch.setattr(panel.tmux, "screen", lambda wid, n=40: ["❯ "])
    monkeypatch.setattr(panel.tmux, "window", lambda wid: None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webapp.handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield panel, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def call(base, path, body=None, token=""):
    h = {"Cookie": f"{webauth.COOKIE}={token}" if token else ""}
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, h)
    try:
        r = urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        r = e
    return (r.status if hasattr(r, "status") else r.code), json.loads(r.read() or b"{}")


def test_persona_api(server):
    panel, base = server
    owner, member, viewer = panel.auth.issue(1), panel.auth.issue(2), panel.auth.issue(3)
    st, m = call(base, "/api/meta", token=member)
    assert st == 200 and m["ui"]["persona"] == "developer" and m["ui"]["onboarded"] is False   # ещё не выбирал
    assert m["ui"]["access"] == "staff" and m["prefs"]["simple"] is False
    st, v = call(base, "/api/persona", {"persona": "business_owner"}, member)
    assert st == 200 and v["simple"] is False and v["onboarded"] is True
    assert "cap.dev_sessions" in v["caps"] and "cap.four_tabs" in v["caps"]          # роль добавляет, не убирает
    assert call(base, "/api/meta", token=member)[1]["prefs"]["simple"] is False        # роль простой режим не включает
    st, v = call(base, "/api/persona", {"add": {"cap.dev_terminal": True}}, member)
    assert "cap.dev_terminal" in v["caps"] and v["persona"] == "business_owner"
    # «Простой режим» — личная настройка: включается и выключается сам, роль не меняет
    assert call(base, "/api/prefs", {"simple": True}, member)[1]["simple"] is True
    assert call(base, "/api/meta", token=member)[1]["prefs"]["simple"] is True
    assert call(base, "/api/persona", token=member)[1]["persona"] == "business_owner"
    assert call(base, "/api/prefs", {"simple": False}, member)[1]["simple"] is False
    assert call(base, "/api/persona", token=member)[1]["persona"] == "business_owner"
    # владелец — всегда «Моё пространство»: экран роли ему не показывается, сменить вид на сервере нельзя
    m = call(base, "/api/meta", token=owner)[1]
    assert m["ui"]["onboarded"] is True and m["ui"]["own_space"] is True and m["prefs"]["simple"] is False
    assert call(base, "/api/persona", {"persona": "business_owner"}, owner)[0] == 400
    # и наблюдатель выбирает себе вид
    assert call(base, "/api/persona", {"persona": "student"}, viewer)[1]["access"] == "guest"
    assert call(base, "/api/persona", {"persona": "boss"}, member)[0] == 400
    assert call(base, "/api/persona", {"persona": "student"})[0] == 401


def test_team_ceiling_enforced(server):
    panel, base = server
    owner, member, viewer = panel.auth.issue(1), panel.auth.issue(2), panel.auth.issue(3)
    assert call(base, "/api/screen?w=@1", token=member)[0] == 200                   # потолок не задан — как раньше
    assert call(base, "/api/team", token=member)[0] == 403                          # «Команда» — только владельцу
    st, t = call(base, "/api/team", token=owner)
    assert st == 200 and t["staff_caps"] is None and [p["id"] for p in t["people"]] == [2]
    st, t = call(base, "/api/team", {"caps": ["cap.four_tabs", "cap.approvals_yes_no"], "sections": ["comms"]},
                 owner)
    assert st == 200 and t["people"][0]["ceiling"] == ["cap.approvals_yes_no", "cap.four_tabs"]
    st, d = call(base, "/api/screen?w=@1", token=member)
    assert st == 403 and d["code"] == "cap" and d["cap"] == "cap.dev_terminal"     # сервер, не только вид
    assert call(base, "/api/rename", {"w": "@1", "name": "y"}, member)[0] == 403
    assert call(base, "/api/screen?w=@1", token=owner)[0] == 200                    # владельцу — всё
    m = call(base, "/api/meta", token=member)[1]
    assert m["prefs"]["simple"] is True and m["ui"]["sections"] == ["comms"]        # инженерное закрыто — чат
    assert call(base, "/api/persona", {"add": {"cap.dev_terminal": True}}, member)[0] == 400
    # поправка на человека и сброс
    assert call(base, "/api/team", {"id": 2, "caps": sorted(ALL)}, owner)[1]["people"][0]["own_caps"] == sorted(ALL)
    assert call(base, "/api/screen?w=@1", token=member)[0] == 200
    assert call(base, "/api/team", {"id": 2, "reset": True}, owner)[1]["people"][0]["own_caps"] is None
    assert call(base, "/api/team", {"id": 3, "caps": []}, owner)[0] == 400           # наблюдатель — не сотрудник
    assert call(base, "/api/team", {"caps": ["cap.nope"]}, owner)[0] == 400
    assert call(base, "/api/screen?w=@1", token=viewer)[0] == 200                   # гостю экран смотреть можно
    panel.people.remove(2)
    assert panel.team.person(2) == {"caps": None, "sections": None}


def test_demo_catalog_in_sync():
    """Демо панели (?demo&persona=1) показывает тот же справочник ролей, что сервер."""
    import re
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
    index = (web / "index.html").read_text(encoding="utf-8") + (web / "js/demo.js").read_text(encoding="utf-8")
    demo = json.loads(re.search(r"const DEMO_PERSONAS = (\{.*?\});\n", index).group(1))   # демо — в js/demo.js (#191)
    assert demo == {lang: personas.catalog(lang) for lang in ("ru", "en")}
    # тумблеры и роли в панели — только по справочнику с сервера, своих списков нет
    for c in CAPS:
        assert index.count(f'"{c}"') == index.count(f'"{c}"', index.index("const DEMO_PERSONAS"))


# ---------- часть 3: разделы чата у модулей ----------
def test_module_sections(tmp_path):
    from gas_pult import modules
    mods = modules.catalog()
    assert all(set(m["sections"]) <= set(personas.SECTIONS) for m in mods)
    assert sum(1 for m in mods if m["sections"]) >= len(mods) - 1      # кроме общих — у каждого есть раздел
    for s in personas.SECTIONS:                                         # в каждом разделе есть хотя бы один агент
        assert any(s in m["sections"] for m in mods), s
    src = next(m for m in mods if m["sections"])
    bad = tmp_path / "bad-mod"
    import shutil
    shutil.copytree(src["path"], bad)
    toml = (bad / "module.toml").read_text(encoding="utf-8")
    (bad / "module.toml").write_text(toml.replace(f'id = "{src["id"]}"', 'id = "bad-mod"')
                                     .replace("sections = [", 'sections = ["money", '), encoding="utf-8")
    with pytest.raises(modules.ModuleError):
        modules.parse(bad)


def test_session_sections(server, tmp_path):
    from gas_pult import modules
    panel, _ = server
    ws = tmp_path / "ws"
    ws.mkdir()
    assert panel.sections_of(str(ws)) == []                                      # не из модуля — во всех разделах
    m = next(x for x in modules.catalog() if x["sections"])
    (ws / modules.MARK).write_text(json.dumps({"id": m["id"], "title": m["title"]}))
    assert panel.sections_of(str(ws)) == m["sections"]


# ---------- часть 5: экран «Команда» ----------
def test_team_screen_fields_match_server(server):
    """Экран «Команда» читает только то, что отдаёт /api/team; пункт — только владельцу."""
    import re
    from pathlib import Path
    panel, base = server
    t = call(base, "/api/team", token=panel.auth.issue(1))[1]
    js = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/people.js").read_text(encoding="utf-8")
    body = js[js.index("async function teamSheet("):js.index("function countryLine(")]   # вынесено из ядра (#297)
    assert {"staff_caps", "sections", "people", "catalog"} <= set(t)
    used = set(re.findall(r"\b(?:x|p)\.(own_caps|own_sections|ceiling|sections|name|username|id)\b", body))
    assert used <= set(t["people"][0]) and used                       # поля человека — из ответа сервера
    web = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
    index = (web / "index.html").read_text(encoding="utf-8") + (web / "js/settings.js").read_text(encoding="utf-8")
    index += js                                                       # «Что видят сотрудники» — «Команда и права»
    assert 'meta?.role === "owner" && UI?.can_team' in index           # в настройках — только владельцу


# ---------- часть 4: помощник — переходы по возможностям, чипы и тон роли ----------
def test_helper_actions_follow_caps():
    from gas_pult import helper
    bo = sorted(PERSONAS["business_owner"]["caps"])
    dev = sorted(PERSONAS["developer"]["caps"])
    a = helper.actions_public(["go:session.screen"], "owner", ui={"caps": dev, "ceiling": sorted(ALL)})
    assert [x["id"] for x in a] == ["go:session.screen"] and "enable" not in a[0]      # есть — обычный переход
    a = helper.actions_public(["go:session.screen"], "owner", ui={"caps": bo, "ceiling": sorted(ALL)})
    assert a and a[0]["enable"] == "cap.dev_terminal"                       # можно включить — «Включить и перейти»
    assert helper.actions_public(["go:session.screen"], "member", ui={"caps": bo, "ceiling": bo}) == []   # нельзя
    chat = helper.actions_public(["go:simple.chat"], "member", ui={"caps": bo, "ceiling": bo})
    assert chat[0]["id"] == "go:simple.chat"
    m = helper.the_map()
    assert {a.get("cap") for a in m["actions"].values()} - {None} <= ALL
    assert set(m["personas"]) == set(PERSONAS)                              # у каждой роли — тон и свои чипы


def test_helper_persona_chips_and_tone():
    import tempfile

    from gas_pult import helper
    h = helper.Helper(Path(tempfile.mkdtemp()))
    bo = {"persona": "business_owner", "caps": sorted(PERSONAS["business_owner"]["caps"]), "ceiling": sorted(ALL)}
    r = h.ask("owner", {"screen": "simple.chat"}, ui=bo)
    assert [c["id"] for c in r["chips"]][:3] == ["what", "bo-yes", "bo-undo"]
    assert h.ask("owner", {"screen": "simple.chat"}, chip="bo-undo", ui=bo)["text"].startswith("Кнопки «Отменить»")
    st = {"persona": "student", "caps": sorted(PERSONAS["student"]["caps"]), "ceiling": sorted(ALL)}
    assert h.ask("viewer", {"screen": "simple.chat"}, chip="explain", ui=st)["text"].startswith("Если совсем просто")
    en = h.ask("viewer", {"screen": "simple.chat"}, chip="explain", ui=st, lang="en")
    assert en["text"].startswith("In plain words") and en["chips"][1]["label"].startswith("Explain")
    dev = {"persona": "developer", "caps": sorted(PERSONAS["developer"]["caps"]), "ceiling": sorted(ALL)}
    r = h.ask("owner", {"screen": "home.sessions"}, chip="dev-log", ui=dev)
    assert r["actions"][0]["id"] == "go:session.screen" and "enable" not in r["actions"][0]
    what = h.ask("owner", {"screen": "home.sessions"}, chip="what", ui=dev)["text"]
    assert h.ask("owner", {"screen": "home.sessions"}, chip="bo-yes", ui=dev)["text"] == what   # чужой чип — не его
    assert all(p["tone"] and p["tone_en"] for p in helper.the_map()["personas"].values())


def test_helper_map_rejects_bad_caps_and_personas():
    from gas_pult import helper
    base = {"action": [{"id": "go:x", "title": "x", "roles": ["owner"], "required_cap": "cap.nope"}]}
    with pytest.raises(helper.MapError):
        helper.parse_map(base)
    with pytest.raises(helper.MapError):
        helper.parse_map({"persona": [{"id": "boss", "tone": "t", "tone_en": "t"}]})
    with pytest.raises(helper.MapError):
        helper.parse_map({"persona": [{"id": "student", "tone": "t"}]})


def test_helper_server_respects_ceiling(server):
    panel, base = server
    owner, member = panel.auth.issue(1), panel.auth.issue(2)
    call(base, "/api/team", {"caps": ["cap.four_tabs", "cap.approvals_yes_no", "cap.assistant_guide"]}, owner)
    st, r = call(base, "/api/help/ask", {"ctx": {"screen": "home.sessions"}, "chip": "what"}, member)
    assert st == 200
    caps = {a["id"]: a.get("enable") for a in r["actions"]}
    m = __import__("gas_pult.helper", fromlist=["x"]).the_map()
    assert all(m["actions"][a].get("cap") in (None, "cap.four_tabs", "cap.approvals_yes_no", "cap.assistant_guide")
               for a in caps)                                           # вне потолка — ни перехода, ни «включить»
    st, r = call(base, "/api/help/ask", {"ctx": {"screen": "home.sessions"}, "chip": "what"}, owner)
    assert st == 200 and r["actions"]
