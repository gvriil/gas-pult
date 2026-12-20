"""Модель и усилие — явно при запуске каждого агента (владелец 19.12: у Antigravity и GPT молчаливый дефолт «Авто»).

Codex — ``-m`` и ``model_reasoning_effort`` (каталог ``models_cache.json``); Antigravity — ``--model`` и ``--effort``;
выбор человека для чата (``lead``) важнее настроек, настройки — важнее первой модели каталога."""

import json
import re
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import agy_journal, codex_journal, harness
from gas_pult.panel.sessions import SessionsPart

CACHE = {"models": [
    {"slug": "gpt-hide", "visibility": "hide", "priority": 1, "default_reasoning_level": "low",
     "supported_reasoning_levels": [{"effort": "low"}]},
    {"slug": "gpt-6.3-astra", "display_name": "GPT-6.3-Astra", "visibility": "list", "priority": 2,
     "default_reasoning_level": "low",
     "supported_reasoning_levels": [{"effort": e} for e in ("low", "medium", "high")]},
    {"slug": "gpt-6.2-sol", "visibility": "list", "priority": 3, "default_reasoning_level": "medium",
     "supported_reasoning_levels": [{"effort": e} for e in ("medium", "high", "xhigh")]}]}


@pytest.fixture
def cx(tmp_path, monkeypatch):
    (tmp_path / "models_cache.json").write_text(json.dumps(CACHE), encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(harness.Codex, "binary", lambda self: "/bin/codex")
    return harness.HARNESSES["codex"]


def flags(cmd):
    t = shlex.split(cmd)
    return {"m": t[t.index("-m") + 1] if "-m" in t else None,
            "e": next((re.search(r'"(.*)"', x).group(1) for x in t if x.startswith("model_reasoning_effort=")), None)}


def test_codex_catalog_hides_hidden_and_keeps_levels(cx):
    cat = codex_journal.catalog()
    assert [m["id"] for m in cat] == ["gpt-6.3-astra", "gpt-6.2-sol"]
    assert cat[1]["efforts"] == ["medium", "high", "xhigh"] and cat[1]["effort"] == "medium" and cat[0]["name"]


def test_codex_launch_is_explicit_by_default_and_by_choice(cx):
    assert flags(cx.launch("", False, "/p")) == {"m": "gpt-6.3-astra", "e": "low"}      # первая модель и её уровень
    assert flags(cx.launch("", False, "/p", model="gpt-6.2-sol", effort="xhigh")) == {"m": "gpt-6.2-sol", "e": "xhigh"}
    assert flags(cx.launch("", False, "/p", model="gpt-6.2-sol", effort="low")) == {"m": "gpt-6.2-sol", "e": "medium"}
    assert flags(cx.launch("", False, "/p", model="нет такой", effort="high")) == {"m": "gpt-6.3-astra", "e": "high"}
    assert "resume " in cx.launch("11111111-1111-4111-8111-111111111111", True, "/p")        # и при «Продолжить»
    resumed = cx.launch("11111111-1111-4111-8111-111111111111", True, "/p", model="gpt-6.2-sol")
    assert flags(resumed)["m"] == "gpt-6.2-sol"


def test_codex_without_catalog_adds_no_guesses(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(harness.Codex, "binary", lambda self: "/bin/codex")
    assert flags(harness.HARNESSES["codex"].launch("", False, "/p")) == {"m": None, "e": None}


def test_codex_prefs_roundtrip():
    st = {}
    assert codex_journal.prefs(st) == {"model": "", "effort": ""}
    st["codex_prefs"] = codex_journal.set_prefs(st, model="gpt-6.2-sol")
    st["codex_prefs"] = codex_journal.set_prefs(st, effort="high")
    assert codex_journal.prefs(st) == {"model": "gpt-6.2-sol", "effort": "high"}


MODELS = [{"id": "gemini-4-neon-high", "title": "Gemini Neon (High)", "group": "gemini", "effort": "high"},
          {"id": "gemini-4-neon-low", "title": "Gemini Neon (Low)", "group": "gemini", "effort": "low"}]


def test_antigravity_explicit_defaults_and_launch(monkeypatch):
    monkeypatch.setattr(harness.Antigravity, "binary", lambda self: "/bin/agy")
    assert agy_journal.explicit({"model": "", "effort": ""}, MODELS)["model"] == "gemini-4-neon-high"
    assert agy_journal.explicit({"model": "", "effort": ""}, MODELS)["effort"] == "high"
    assert agy_journal.explicit({"model": "gemini-4-neon-low", "effort": ""}, MODELS)["effort"] == "low"
    assert agy_journal.explicit({"model": "", "effort": "medium"}, MODELS)["effort"] == "medium"
    # списка моделей нет — без догадок
    assert agy_journal.explicit({"model": "", "effort": ""}, []) == {"model": "", "effort": ""}
    ex = agy_journal.explicit({"model": "", "effort": "", "mcp": False}, MODELS)
    cmd = harness.HARNESSES["antigravity"].launch("", False, "/p", model=ex["model"], effort=ex["effort"])
    t = shlex.split(cmd)
    assert t[t.index("--model") + 1] == "gemini-4-neon-high" and t[t.index("--effort") + 1] == "high"


def test_chat_choice_only_for_the_same_agent():
    sid = "22222222-2222-4222-8222-222222222222"
    data = {"sessions": {sid: {"lead": {"profile": "codex", "model": "gpt-6.2-sol", "effort": "high"}}}}
    me = SimpleNamespace(projects=object(), project_data=lambda: data)
    codex, agy = harness.HARNESSES["codex"], harness.HARNESSES["antigravity"]
    assert SessionsPart.chat_choice(me, codex, {"sid": sid})["model"] == "gpt-6.2-sol"
    assert SessionsPart.chat_choice(me, agy, {"sid": sid}) == {}                  # выбор Codex Antigravity не достаётся
    assert SessionsPart.chat_choice(me, codex, {}) == {} and SessionsPart.chat_choice(me, codex, None) == {}


def test_space_gemini_is_explicit_by_default(monkeypatch):
    """Окно Gemini в пространстве: усилие всегда явное (``--effort high`` по умолчанию), выбор человека — как выбран."""
    from gas_pult import space_agy
    monkeypatch.setattr(space_agy, "models", lambda *a, **k: [])               # список моделей — отдельный тест
    assert " --effort high " in space_agy.command("alpha", "/p")
    assert " --effort low " in space_agy.command("alpha", "/p", effort="low")
    assert " --model gemini-4-neon-high " in space_agy.command("alpha", "/p", model="gemini-4-neon-high")


def test_effort_is_on_the_model_button():
    """Кнопка модели в чате показывает усилие: «Opus 5.5 · высокое»; «Авто» — без хвоста."""
    from pathlib import Path
    html = (Path(__file__).parent.parent / "src/gas_pult/web/index.html").read_text(encoding="utf-8")
    assert 'low: "низкое", medium: "среднее", high: "высокое"' in html and "const EFFORT_ONE = {" in html
    assert "[pn, rawM, eff].filter(Boolean).join" in html


def test_registry_gives_catalog_with_efforts(monkeypatch, tmp_path):
    """Единый лист выбора (picker.js) берёт у реестра модели Codex со своими уровнями усилия и модели Antigravity."""
    from gas_pult import agy_journal, codex_journal, executors
    cat = [{"id": "gpt-6.3-astra", "name": "GPT 6.3 Astra", "efforts": ["low", "high"], "effort": "low"}]
    monkeypatch.setattr(codex_journal, "catalog", lambda base=None: cat)
    monkeypatch.setattr(agy_journal, "models_cached", lambda *a, **k: {"models": [
        {"id": "gemini-4-neon-high", "title": "Gemini Neon (High)", "effort": "high"}], "checking": False})
    monkeypatch.setattr(executors, "_agy", agy_journal)
    monkeypatch.setattr(executors, "binary", lambda name: "/bin/true")
    got = executors.agent("codex", countries=set(), owner=True, pol={}, state={}, now=0, run=lambda *a, **k: None)
    assert got["models"] == [{"id": "gpt-6.3-astra", "name": "GPT 6.3 Astra", "role": "", "efforts": ["low", "high"],
                              "effort": "low"}] and got["pick_model"] is True


def test_restart_remembers_model_and_effort_of_an_open_agent_chat(monkeypatch):
    """Открытый чат Codex / Antigravity: выбор модели и усилия записывается у чата (``lead``) и применяется перезапуском
    окна с теми же флагами, а не «меняется в самой программе»."""
    from types import SimpleNamespace

    from gas_pult.panel.sessions import SessionsPart
    put = []
    p = SessionsPart.__new__(SessionsPart)
    p.carry = SimpleNamespace(lead=lambda sid, prof, m, e, own=None: put.append((sid, prof, m, e, own)))
    p.chat_choice = lambda h, w: {"model": "gpt-6.2-sol"}
    p.remember_agent_choice("codex", {"sid": "s1"}, "gpt-6.3-astra", "low", uid=7)
    p.remember_agent_choice("codex", {"sid": "s1"}, None, "high", uid=7)           # только усилие — прежняя модель
    p.remember_agent_choice("claude", {"sid": "s1"}, "opus", "high")               # у Claude свой путь — не пишем
    p.remember_agent_choice("codex", {"sid": ""}, "gpt-6.3-astra", "low")          # чата ещё нет — писать некуда
    assert put == [("s1", "codex", "gpt-6.3-astra", "low", True), ("s1", "codex", "gpt-6.2-sol", "high", True)]


AGY_OUT = "Fetching available models…\ngemini-4-neon-high\tGemini Neon (High)\ngemini-4-neon-low\tGemini Neon (Low)\n"


def test_space_gemini_models_come_from_the_space_user(monkeypatch):
    """Gemini в пространстве: список ``agy models`` — от пользователя пространства (его вход), кэш как у владельца;
    по умолчанию — явная первая модель, а не «Авто» программы (владелец 19.12)."""
    from gas_pult import agy_journal, space_agy, space_models
    agy_journal._bg.forget()
    ran = []
    got = space_agy.models("alpha", wait=True, run=lambda slug, script, t=30: (ran.append(script), AGY_OUT)[1])
    assert [m["id"] for m in got] == ["gemini-4-neon-high", "gemini-4-neon-low"] and "agy models" in ran[0]
    space_agy.models("alpha", run=lambda *a: pytest_fail())                    # кэш: второй раз не ходим
    cmd = space_agy.command("alpha", "/p")
    assert " --model gemini-4-neon-high " in cmd and " --effort high " in cmd
    monkeypatch.setattr(space_models.tenants, "load", lambda slug: {"claude_login": False, "jurisdiction": ""})
    found = space_models.choices("alpha", [], keys_of=lambda s: set(), gemini=lambda s: True)
    gem = next(p for p in found if p["id"] == "antigravity")
    assert [m["alias"] for m in gem["models"]] == ["gemini-4-neon-high"]          # одно семейство, уровни — чипами
    assert gem["models"][0]["efforts"] == ["low", "high"]
    space_models.check(found, "antigravity", "")                              # «по умолчанию» — допустимо
    agy_journal._bg.forget()


def pytest_fail():
    raise AssertionError("кэш не сработал: agy models запущен повторно")


AGY_FAMILIES = [
    {"id": "gemini-4-neon-high", "title": "Gemini Neon (High)", "effort": "high"},
    {"id": "gemini-4-neon-low", "title": "Gemini Neon (Low)", "effort": "low"},
    {"id": "gemini-4-neon-medium", "title": "Gemini Neon (Medium)", "effort": "medium"},
    {"id": "gemini-4-carbon-high", "title": "Gemini Carbon (High)", "effort": "high"},
    {"id": "orchestrator", "title": "Gemini Orchestrator", "effort": ""},
]


def test_gemini_models_by_family_with_effort_chips():
    """Список Gemini — по семействам: одна строка на модель, High/Medium/Low — усилием (раньше 17+ строк)."""
    from gas_pult import agy_journal
    fam = agy_journal.families(AGY_FAMILIES)
    assert [f["name"] for f in fam] == ["Gemini Neon", "Gemini Carbon", "Gemini Orchestrator"]
    neon = fam[0]
    assert neon["efforts"] == ["low", "medium", "high"] and neon["effort"] == "high"
    assert neon["id"] == "gemini-4-neon-high"
    assert neon["variants"] == {"high": "gemini-4-neon-high", "low": "gemini-4-neon-low",
                                "medium": "gemini-4-neon-medium"}
    assert fam[2]["efforts"] == [] and fam[2]["variants"] == {}                  # без уровня — своя строка, чипов нет


def test_gemini_model_has_a_human_name():
    """«google/gemini-4-neon-medium» → «Gemini Neon (Medium)» в чипе и в «Сейчас»."""
    from gas_pult import agy_journal
    assert agy_journal.title_of("google/gemini-4-neon-medium", AGY_FAMILIES) == "Gemini Neon (Medium)"
    assert agy_journal.title_of("unknown-model", AGY_FAMILIES) == "unknown-model"


def test_space_choices_accept_a_variant_of_the_family(monkeypatch):
    from gas_pult import space_agy, space_models
    monkeypatch.setattr(space_agy, "models", lambda slug, *a, **k: AGY_FAMILIES)
    monkeypatch.setattr(space_models.tenants, "load", lambda slug: {"claude_login": False, "jurisdiction": ""})
    found = space_models.choices("alpha", [], keys_of=lambda s: set(), gemini=lambda s: True)
    gem = next(p for p in found if p["id"] == "antigravity")
    assert [m["name"] for m in gem["models"]] == ["Gemini Neon", "Gemini Carbon", "Gemini Orchestrator"]
    space_models.check(found, "antigravity", "gemini-4-neon-low")                # выбранный уровень — конкретная модель
    with pytest.raises(ValueError):
        space_models.check(found, "antigravity", "gemini-4-other-low")


def test_models_are_warmed_before_the_first_chat(monkeypatch):
    """Штаб 19.12: первые ~3 минуты после создания чата у Gemini в листе только «Авто». Панель греет список при старте
    и раз в минуту — тем пространствам, у кого его ещё нет."""
    from gas_pult import agy_journal, space_agy, spaces
    from gas_pult.panel.spaces import SpacesPart
    agy_journal._bg.forget()
    agy_journal._warm.clear()
    asked = []
    monkeypatch.setattr(agy_journal, "levels", lambda *a, **k: ())                  # программу не запускаем
    monkeypatch.setattr(agy_journal, "models_cached", lambda *a, **k: asked.append("owner") or {"models": []})
    monkeypatch.setattr(spaces.Routed, "ready_slugs", staticmethod(lambda: ["one", "two"]))
    monkeypatch.setattr(space_agy, "ready", lambda slug, *a, **k: slug == "one")
    monkeypatch.setattr(space_agy, "models", lambda slug, *a, **k: asked.append(slug) or [])
    SpacesPart.__new__(SpacesPart).warm_agy_models()
    assert asked == ["owner", "one"]                                          # у «two» Gemini ещё не готов — не трогаем


def test_warm_up_backs_off_after_failures():
    """Вход в Gemini не сделан — ``agy models`` падает: пауза 1, 5, 15 минут, дальше 30, а не запрос раз в минуту вечно.
    Список пришёл или открыли лист — счёт сброшен."""
    from gas_pult import agy_journal
    agy_journal._warm.clear()
    k, t = ("space", "alpha"), 1000.0
    asked = []
    for minute in range(0, 130):
        if agy_journal.warm_due(k, False, t + minute * 60):
            asked.append(minute)
    assert asked == [0, 1, 6, 21, 51, 81, 111]                         # паузы 1, 5, 15, 30, 30, 30 минут
    agy_journal.warm_reset(k)
    assert agy_journal.warm_due(k, False, t + 200 * 60)                # открыли лист — сразу
    assert not agy_journal.warm_due(k, True, t + 201 * 60) and k not in agy_journal._warm   # список пришёл


def test_gemini_title_is_found_when_agy_ids_carry_a_vendor_prefix():
    """Стенд 19.12: в пространстве «Сейчас: google/gemini-4-neon-medium» — id в списке ``agy models`` с префиксом."""
    from gas_pult import agy_journal
    have = [{"id": "google/gemini-4-neon-medium", "title": "Gemini Neon (Medium)", "effort": "medium"}]
    assert agy_journal.title_of("google/gemini-4-neon-medium", have) == "Gemini Neon (Medium)"
    assert agy_journal.title_of("gemini-4-neon-medium", have) == "Gemini Neon (Medium)"


def test_space_connectable_is_in_the_space_answer(monkeypatch):
    """Участнику пространства ``/api/meta`` отдаёт ``profiles: []`` — что можно подключить, приходит в ответе листа."""
    from types import SimpleNamespace

    from gas_pult import space_models
    from gas_pult.panel.spaces import SpacesPart
    monkeypatch.setattr(space_models.tenants, "load", lambda slug: {"jurisdiction": ""})
    got = space_models.connectable("alpha", keys_of=lambda s: {"zai"})
    ids = [p["id"] for p in got]
    assert "zai" not in ids and ids[0] == "openrouter" and "deepseek" in ids
    assert got[0]["needs_key"] is True and got[0]["key"] is None and got[0]["title"]
    p = SpacesPart.__new__(SpacesPart)
    p.cfg = SimpleNamespace(models=["opus"])
    p.person_closed = lambda uid: set()
    p.space_launchable = lambda slug, uid: []
    monkeypatch.setattr(space_models, "choices", lambda *a, **k: [])
    monkeypatch.setattr(space_models.space_sessions, "sh", lambda slug, script, *a: "zai\n")   # ключ Z.ai есть
    monkeypatch.setattr(space_models.tenants, "paths", lambda slug, base_root=None: {"config_profiles": Path("/x")})
    new = p.space_models("alpha", None, uid=5)
    old = p.space_models("alpha", {"id": "t:alpha:@1", "profile": "claude"}, uid=5)
    for answer in (new, old):
        ids = [x["id"] for x in answer["connect"]]
        assert ids[0] == "openrouter" and "zai" not in ids


def test_one_human_model_name_for_chip_now_and_list(monkeypatch):
    """Штаб 19.12 (живьём, второй раз): кнопка «Выбрать» с именем, а чип и «Сейчас:» с id — окно агента шло через
    ``pi_row`` в обход ``shown_model``. Теперь имя даёт одна функция ``human_model``; список окон — только через неё."""
    import inspect

    from gas_pult import space_agy
    from gas_pult.panel.sessions import SessionsPart
    have = [{"id": "google/gemini-4-neon-medium", "title": "Gemini Neon (Medium)", "effort": "medium"}]
    monkeypatch.setattr(space_agy, "models", lambda slug, *a, **k: have)
    p = SessionsPart.__new__(SessionsPart)
    gem = {"id": "t:alpha:@1", "space": "alpha", "harness": "antigravity", "mark": "antigravity"}
    assert p.human_model(gem, "google/gemini-4-neon-medium") == "Gemini Neon (Medium)"        # чип, «Сейчас», список
    claude = {**gem, "harness": "claude", "mark": "claude"}
    assert p.human_model(claude, "Opus 5.5") == "Opus 5.5"                                    # у Claude — как есть
    assert p.human_model(gem, "") == ""
    src = inspect.getsource(SessionsPart.sessions)
    assert 'self.human_model(w, pi["model"]' in src and 'pi["model"] if pi' not in src       # в обход — нельзя


def test_model_and_effort_are_read_from_the_agent_launch():
    """До первого сообщения журнала нет, а окно уже запущено с флагами: модель и усилие берём из его аргументов."""
    from gas_pult.tmux import agent_model_arg, effort_arg
    agy = ["agy", "--model", "gemini-4-neon-medium", "--effort", "medium", "--settings", "{}"]
    assert agent_model_arg(agy) == "gemini-4-neon-medium" and effort_arg(agy) == "medium"
    codex = ["codex", "-m", "gpt-6.3-astra", "-c", 'model_reasoning_effort="low"']
    assert agent_model_arg(codex) == "gpt-6.3-astra" and effort_arg(codex) == "low"
    assert effort_arg(["claude", "--effort=high"]) == "high" and effort_arg(["claude"]) == ""
    assert agent_model_arg(["agy"]) == ""


def test_space_answer_carries_the_current_effort():
    """Лист пространства открывается с усилием окна, а не с умолчанием («Выбрать» не должно молча менять усилие)."""
    from types import SimpleNamespace

    from gas_pult import space_models
    from gas_pult.panel.spaces import SpacesPart
    p = SpacesPart.__new__(SpacesPart)
    p.cfg = SimpleNamespace(models=[])
    p.person_closed = lambda uid: set()
    got = None
    orig = (space_models.choices, space_models.connectable)
    space_models.choices, space_models.connectable = (lambda *a, **k: []), (lambda *a, **k: [])
    try:
        got = p.space_models("alpha", {"profile": "antigravity", "asked": "gemini-4-neon-medium",
                                       "asked_effort": "medium"}, uid=1)
    finally:
        space_models.choices, space_models.connectable = orig
    assert got["model"] == "gemini-4-neon-medium" and got["effort"] == "medium"


def test_claude_is_available_by_login_or_by_the_long_token(monkeypatch, tmp_path):
    """Стенд 19.12 (e2e-smoke): долгий токен подписки лежит в config/claude/oauth-token, а в выборе Claude нет — выбор
    смотрел только на ``claude_login``. Один признак ``claude_ready`` для выбора, запуска и платного доступа (0015)."""
    from gas_pult import paid_access, space_models, tenants
    claude = tmp_path / "claude"
    claude.mkdir()
    monkeypatch.setattr(tenants, "paths", lambda slug, base_root=None: {"claude": claude})
    t = {"slug": "e2e-smoke", "jurisdiction": ""}
    assert tenants.claude_ready(t) is False and paid_access.space_token("e2e-smoke") is False
    (claude / tenants.OAUTH_FILE).write_text("секрет")                         # токен есть, входа владельца нет
    assert tenants.claude_ready(t) is True and paid_access.space_token("e2e-smoke") is True
    assert tenants.claude_ready({**t, "claude_login": True}) is True
    monkeypatch.setattr(space_models.tenants, "load", lambda slug: t)
    found = space_models.choices("e2e-smoke", ["opus", "sonnet"], keys_of=lambda s: set(), gemini=lambda s: False)
    assert [p["id"] for p in found] == ["claude"]                                         # Claude в выборе есть
    assert tenants.check_profile("claude", "", tenants.claude_ready(t)) == "claude"
    (claude / tenants.OAUTH_FILE).unlink()
    assert space_models.choices("e2e-smoke", ["opus"], keys_of=lambda s: set(), gemini=lambda s: False) == []


HELP = "  --effort   Reasoning effort for the current CLI session (none|low|medium|high|xhigh|max)\n"


def test_agy_effort_levels_come_from_the_program(monkeypatch, tmp_path):
    """Уровни ``--effort`` — из ``agy --help`` (в том числе «none»), без зашитого списка; кэш по файлу программы."""
    from types import SimpleNamespace

    from gas_pult import agy_journal
    agy_journal._levels.clear()
    fake = tmp_path / "agy"
    fake.write_text("x")
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(stdout=HELP.replace("|max)", "|max|ultra)"), stderr="", returncode=0)

    assert agy_journal.levels(str(fake), run=run) == ("none", "low", "medium", "high", "xhigh", "max", "ultra")
    agy_journal.levels(str(fake), run=run)
    assert len(calls) == 1                                                  # второй раз программу не спрашиваем
    monkeypatch.setattr(agy_journal, "find_binary", lambda: str(fake))
    assert agy_journal.cached_levels()[-1] == "ultra"                           # кэш уже наполнен — программу не запускаем
    assert agy_journal.valid_effort("ultra") == "ultra" and agy_journal.valid_effort("none") == "none"
    assert agy_journal.valid_effort("bogus") == ""
    agy_journal._levels.clear()


def test_fable_is_in_the_default_model_list():
    """Владелец 20.12: «почему Fable не доступен?» — подписка отдаёт ``--model fable`` (проверено: ответил
    claude-fable-5-2), а список моделей пульта его не содержал."""
    from gas_pult.config import Config
    assert "fable" in Config(token="1:T", owners=[1]).models
