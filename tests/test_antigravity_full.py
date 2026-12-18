"""«Полный доступ» Antigravity — переключатель владельца (Linear GAS-79; решение владельца 08.12: «Antigravity —
разрешаю полный доступ со всеми данными»). Не тихое снятие защиты: по умолчанию выключен, включает только владелец и
только после текста подтверждения, смена — в журнал; при включении окнам владельца переносятся все его серверы MCP,
включая Google, но не секреты и не серверы со входом через браузер; участникам Google закрыт всегда.
Настоящий ``agy`` и домашнюю папку владельца тесты не трогают: ``HOME`` и ``.claude.json`` — во временной папке."""

import json
import stat
import threading
from pathlib import Path

import pytest
from test_antigravity import FakePult, fake_agy
from test_antigravity import panel as make_panel
from test_easy_login import OWNER, dirs, guest_ready, req, web  # noqa: F401 — фикстуры и помощники того же сервера

from gas_pult import access, agy_journal, executors, focus, harness, store
from gas_pult.routes import agy as route

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult"
CONFIRM = ("Google получит всё, что вы дадите агенту, включая Диск, почту и календарь Google, и по своим условиям "
           "может использовать это для улучшения моделей; данные клиентов и чужие персональные данные лучше не давать. "
           "Секреты (ключи, пароли) не передаются никогда.")

GOOGLE = {
    "google-drive": {"command": "python3", "args": ["/srv/pult/base_mcp.py", "drive"],
                     "env": {"GAS_DRIVE_REMOTE": "gd:"}},
    "gmail": {"type": "http", "url": "https://gmailmcp.googleapis.com/mcp", "headers": {"Authorization": "Bearer X"}},
    "calendar": {"command": "cal-mcp"},
    "sheets": {"command": "npx", "args": ["-y", "sheets-mcp"]},
}
PLAIN = {
    "context7": {"type": "http", "url": "https://mcp.context7.com/mcp"},
    "github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/", "headers": {"Authorization": "Bearer X"}},
    "my-tool": {"command": "node", "args": ["/srv/tool/index.js"]},
}
SECRETS = {                                                    # хранилища и файлы ключей — никогда
    "keepass": {"command": "keepassxc-cli", "args": ["mcp"]},
    "conn": {"command": "python3", "args": ["/srv/x.py", "--db", "/data/connectors.kdbx"]},
    "dotenv-reader": {"command": "node", "args": ["srv.js", "--env-file", "/srv/app/.env.local"]},
    "files": {"command": "files-mcp", "env": {"KEY": "/home/u/.ssh/id_ed25519"}},
    "tls": {"command": "tls-mcp", "args": ["--cert", "/etc/ssl/server.pem"]},
}
LOGIN = {                                                      # вход через браузер или SSE: в agy без экрана нет
    "notion": {"type": "http", "url": "https://mcp.notion.com/mcp"},
    "linear": {"type": "sse", "url": "https://mcp.linear.app/sse"},
    "google-oauth": {"type": "http", "url": "https://drivemcp.googleapis.com/mcp"},
}
ALL = {**GOOGLE, **PLAIN, **SECRETS, **LOGIN}


@pytest.fixture(autouse=True)
def owner_home(tmp_path, monkeypatch):
    """Домашняя папка «владельца» — временная: ``~/.claude.json`` с серверами и ``~/.gemini`` у ``agy``."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    for var in ("RCLONE_CONFIG", "GAS_DRIVE_REMOTE", "GAS_DRIVE_RCLONE", "GAS_DRIVE_DIR", "GAS_PULT_DRIVE_ROOT"):
        monkeypatch.delenv(var, raising=False)                       # настройки Диска настоящей машины не читаем
    monkeypatch.setenv("GAS_PULT_CLAUDE_JSON", str(home / ".claude.json"))
    (home / ".claude.json").write_text(json.dumps({"mcpServers": ALL}))
    agy_journal.forget_status()
    yield home
    agy_journal.forget_status()


@pytest.fixture
def agy_bin(tmp_path, monkeypatch):
    b = tmp_path / "bin" / "agy"
    b.parent.mkdir()
    b.write_text("#!/bin/sh\n")
    b.chmod(0o755)
    monkeypatch.setenv("GAS_PULT_AGY", str(b))
    return str(b)


def config_of(home: Path) -> dict:
    f = home / ".gemini" / "config" / "mcp_config.json"
    return json.loads(f.read_text())["mcpServers"] if f.is_file() else {}


class H:
    """Обработчик запроса для routes/agy.py: роль, откуда пришёл, журнал подтверждений."""

    def __init__(self, tmp_path, kind="browser", role="owner", person=None, space=None, state=None):
        cfg = type("C", (), {"data": tmp_path, "auto_approve": True})()
        self.panel = type("P", (), {"pult": FakePult(tmp_path, state), "cfg": cfg})()
        self._kind, self._role, self._person, self._space = kind, role, person, space
        self.events: list = []

    def who(self):
        return self._kind, self._role, self._person

    def person(self):
        return None if self._role == "owner" else self._person

    def space(self):
        return self._space

    def audit(self, ev, mid="", space=None, **kw):
        self.events.append((ev, kw))

    @property
    def state(self):
        return self.panel.pult.state()


# ---------- по умолчанию выключено ----------
def test_full_access_is_off_by_default():
    assert agy_journal.full_allowed(None) is False and agy_journal.full_allowed({}) is False
    assert agy_journal.full_allowed({"agy_full": "yes"}) is False and agy_journal.full_allowed({"agy_full": 1}) is False
    assert agy_journal.full_allowed({"agy_full": True}) is True
    assert agy_journal.prefs({}, None) == {"model": "", "effort": "", "mcp": False}     # настройки человека — прежние


def test_confirm_text_is_the_owners_wording_and_note_replaces_public_only(tmp_path, agy_bin):
    assert agy_journal.FULL_CONFIRM == CONFIRM
    assert agy_journal.FULL_LABEL == "Полный доступ (решение владельца)"
    off = agy_journal.executor_status(None, run=fake_agy(), wait=True)
    assert off["data_class"] == "PUBLIC" and "PUBLIC" in off["data_note"] and off["full"] is False
    agy_journal.forget_status()
    on = agy_journal.executor_status(None, run=fake_agy(), wait=True, full=True)
    assert on["full"] is True and on["data_note"].startswith(agy_journal.FULL_LABEL)
    assert "PUBLIC" not in on["data_note"] and on["data_class"] == "INTERNAL"
    assert len(agy_journal.FULL_NOTE) <= 200                                  # реестр режет «почему» до 200 знаков
    assert "секреты не передаются" in on["data_note"]


def test_google_warning_about_own_servers_is_off_only_when_owner_chose_full(agy_bin, tmp_path):
    cfg = tmp_path / "home" / ".gemini" / "config"
    cfg.mkdir(parents=True)
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {"gdrive": {"command": "x"}}}))
    assert agy_journal.executor_status(None, run=fake_agy(), wait=True)["warnings"]
    agy_journal.forget_status()
    assert agy_journal.executor_status(None, run=fake_agy(), wait=True, full=True)["warnings"] == []


# ---------- что переносится ----------
def test_plan_off_never_moves_google():
    keep, skip = agy_journal.mcp_plan(None)
    assert sorted(keep) == ["context7", "github"]
    assert all(skip[n].startswith("Google:") for n in GOOGLE)


def test_plan_full_moves_google_but_never_secrets_or_browser_login():
    keep, skip = agy_journal.mcp_plan(None, full=True)
    assert sorted(keep) == sorted([*GOOGLE, *PLAIN])                       # всё, что запустится без экрана
    assert keep["gmail"]["headers"] == {"Authorization": "Bearer X"} and keep["google-drive"]["args"][-1] == "drive"
    for name in SECRETS:
        assert skip[name].startswith("секреты:"), name
    assert "вход" in skip["notion"] and "вход" in skip["google-oauth"] and "формат" in skip["linear"]
    blob = json.dumps(keep)
    assert "connectors.kdbx" not in blob and ".ssh" not in blob and ".pem" not in blob and ".env" not in blob


def test_secret_rules_by_name_file_and_not_by_service_token():
    why = agy_journal.secret_why
    assert why("Vault-Reader", {"command": "x"}) and why("KeePass", {}) and why("password-store", {})
    assert "база паролей" in why("c", {"command": "x", "args": ["connectors.key"]})
    assert why("c", {"command": "x", "args": ["--env", ".env"]}) == "файл .env"
    assert why("c", {"command": "x", "args": ["/home/u/.gnupg/pubring.kbx"]})
    assert why("c", {"command": "x", "env": {"F": "/data/vault.kdbx"}})
    assert why("ls", {"command": "ls", "args": ["connectors.kdbx"]})            # «ls» не делает сервер безобидным
    # токен, который сервер сам несёт для входа в свой сервис, — не доступ к хранилищу секретов
    assert why("github", {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"],
                          "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_x"}}) is None
    assert why("site", {"type": "http", "url": "https://foo.key.example.test/mcp"}) is None   # адрес — не файл
    assert why("ok", {"command": "node", "args": ["env.js", "environment", "keyboard.js"]}) is None


def test_login_rules_open_hosts_keys_and_oauth():
    why = agy_journal.login_why
    assert why({"command": "x"}, {}) is None                                 # локальный сервер входа не просит
    assert why({"serverUrl": "https://mcp.context7.com/mcp"}, {}) is None   # проверенный открытый
    for local in ("http://127.0.0.1:8931/mcp", "http://localhost:9222/mcp", "http://[::1]:3000/mcp"):
        assert why({"serverUrl": local}, {}) is None, local                  # на этом же компьютере входа нет
    assert why({"serverUrl": "http://192.0.2.10:3000/mcp"}, {})              # чужой адрес без ключа — как OAuth
    assert why({"serverUrl": "https://api.example.test/mcp", "headers": {"X-Key": "k"}}, {}) is None
    assert why({"serverUrl": "https://api.example.test/mcp?key=k"}, {}) is None
    assert "вход идёт через браузер" in why({"serverUrl": "https://mcp.notion.com/mcp"}, {})
    assert why({"serverUrl": "https://api.example.test/mcp", "headers": {"X": "y"}}, {"oauth": {"clientId": "c"}})
    assert why({"serverUrl": "https://api.example.test:99999/mcp"}, {}) == agy_journal.BAD_URL


def test_participants_never_get_google_even_if_flag_is_passed(tmp_path):
    home = tmp_path / "people" / "77" / "claude"
    home.mkdir(parents=True)
    (home / ".claude.json").write_text(json.dumps({"mcpServers": ALL}))
    keep, skip = agy_journal.mcp_plan(home, full=True)                       # флаг у участника игнорируется
    assert sorted(keep) == ["context7", "github"] and all(skip[n].startswith("Google:") for n in GOOGLE)
    agy = tmp_path / "people" / "77" / "agy"
    assert agy_journal.sync_mcp(home, agy, enabled=False, full=True) == 0    # и «перенос выключен» — тоже ничего
    assert not (agy / ".gemini" / "config" / "mcp_config.json").exists()


def test_sync_full_writes_private_config_and_off_removes_only_pult_entries(tmp_path):
    agy = tmp_path / "agy"
    cfg = agy / ".gemini" / "config"
    cfg.mkdir(parents=True)
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {"mine": {"command": "m"}}}))
    assert agy_journal.sync_mcp(None, agy, enabled=False, full=True) == len(GOOGLE) + len(PLAIN)
    f = cfg / "mcp_config.json"
    got = json.loads(f.read_text())["mcpServers"]
    assert {"gmail", "google-drive", "calendar", "sheets", "context7", "github", "my-tool", "mine"} == set(got)
    assert stat.S_IMODE(f.stat().st_mode) == 0o600                           # в файле могут быть ключи серверов
    for bad in (*SECRETS, *LOGIN):
        assert bad not in got
    assert agy_journal.sync_mcp(None, agy, enabled=False) == 0               # выключили: убрали всё, что записал пульт
    assert set(json.loads(f.read_text())["mcpServers"]) == {"mine"}          # ручной сервер цел


# ---------- окна: только владельцу ----------
def test_owner_window_gets_google_member_window_does_not(agy_bin, tmp_path, owner_home):
    from gas_pult import webapp
    made: list = []
    st = {"agy_members": True, "agy_full": True}
    p = make_panel(tmp_path, made, st)
    webapp.Panel.open_in(p, str(tmp_path), "antigravity", uid=1)             # владелец
    assert set(config_of(owner_home)) == {*GOOGLE, *PLAIN}
    h = harness.HARNESSES["antigravity"]
    own = webapp.Panel.agent_kw(p, h, None)["full"]
    assert callable(own) and own() is True                                   # «включён ли сейчас» — спросят под замком
    assert webapp.Panel.agent_kw(p, h, 77)["full"] is False                  # у участника — закрыто, что бы ни стояло
    webapp.Panel.open_in(p, str(tmp_path), "antigravity", person=77, uid=77)
    people_cfg = tmp_path / "people" / "77" / "agy" / ".gemini" / "config" / "mcp_config.json"
    assert not people_cfg.exists()                                           # и «проверенные» не включены — пусто


def test_window_without_the_switch_is_as_before(agy_bin, tmp_path, owner_home):
    from gas_pult import webapp
    made: list = []
    p = make_panel(tmp_path, made, {})
    webapp.Panel.open_in(p, str(tmp_path), "antigravity", uid=1)
    assert webapp.Panel.agent_kw(p, harness.HARNESSES["antigravity"], None)["full"]() is False
    assert config_of(owner_home) == {}                                       # перенос MCP выключен — конфиг не создан
    p.pult.set_state(agy_prefs={"owner": {"mcp": True}})
    webapp.Panel.open_in(p, str(tmp_path), "antigravity", uid=1)
    assert set(config_of(owner_home)) == {"context7", "github"}              # только проверенные, без Google


def test_launch_ignores_full_for_a_window_with_its_own_home(agy_bin, tmp_path):
    h = harness.HARNESSES["antigravity"]
    home = tmp_path / "people" / "5" / "claude"
    home.mkdir(parents=True)
    (home / ".claude.json").write_text(json.dumps({"mcpServers": GOOGLE}))
    h.launch(path=str(tmp_path), home=home, mcp=False, full=True)
    assert not (tmp_path / "people" / "5" / "agy" / ".gemini" / "config" / "mcp_config.json").exists()


# ---------- маршруты: кто может ----------
def test_info_shows_switch_and_text_to_owner_only(agy_bin, tmp_path, monkeypatch):
    real = agy_journal.executor_status
    monkeypatch.setattr(agy_journal, "executor_status", lambda *a, **k: real(*a, run=fake_agy(), wait=True, **k))
    monkeypatch.setattr(agy_journal, "models_cached", lambda home=None: {"models": [], "checking": False})
    owner = route.agy_info(H(tmp_path), {})
    assert owner["full"] is False and owner["full_confirm"] == CONFIRM and owner["full_label"] == agy_journal.FULL_LABEL
    plan = owner["full_plan"]                                         # предпросмотр до включения: имена, причины
    assert sorted(plan["keep"]) == sorted([*GOOGLE, *PLAIN]) and set(plan["skip"]) == {*SECRETS, *LOGIN}
    assert all(w.startswith(("секреты:", "нужен вход:", "формат")) for w in plan["skip"].values())
    assert "Bearer" not in json.dumps(plan) and "api.githubcopilot" not in json.dumps(plan)   # настроек и адресов нет
    assert "PUBLIC" in owner["data_note"]
    on = route.agy_info(H(tmp_path, state={"agy_full": True}), {})
    assert on["full"] is True and on["data_note"].startswith(agy_journal.FULL_LABEL)
    agy_journal.forget_status()
    member = route.agy_info(H(tmp_path, kind="telegram", role="member", person=55,
                              state={"agy_members": True, "agy_full": True}), {})
    assert "full_confirm" not in member and "members" not in member         # участнику ни переключателя, ни текста
    assert "full_plan" not in member
    assert member["full"] is False and "PUBLIC" in member["data_note"]       # и пометка — «только открытые»


def test_only_the_owner_can_switch_everyone_else_gets_403(agy_bin, tmp_path):
    body = {"full": True, "ack": True}
    shut = {"agy_members": True}
    cases = [H(tmp_path, kind="telegram", role="member", person=9, state=dict(shut)),       # участник
             H(tmp_path, kind="telegram", role="admin", person=8, state=dict(shut)),        # админ
             H(tmp_path, kind="telegram", role="viewer", person=7, state=dict(shut)),       # наблюдатель
             H(tmp_path, kind="focus", role="owner", person=1, state=dict(shut)),           # фокус-ссылка
             H(tmp_path, kind="apitoken", role="owner", person=1, state=dict(shut)),        # токен API
             H(tmp_path, kind="telegram", role="member", person=5, space="demo", state=dict(shut))]   # тестировщик
    for h in cases:
        with pytest.raises(focus.Denied) as e:
            route.agy_prefs_set(h, body)
        assert e.value.status == 403, (h._kind, h._role)
        with pytest.raises(focus.Denied):
            route.agy_prefs_set(h, {"full": False})                          # и выключить за владельца нельзя
        assert "agy_full" not in h.state and h.events == []
    for p in ("/api/agy/prefs", "/api/agy"):                                 # и по ссылкам путь закрыт совсем
        assert not any(p in t for t in (access.FOCUS_POST, access.FOCUS_GET, access.DEMO_POST, access.DEMO_GET,
                                        access.SPACE_OK))
        assert not any(p in g for g in (*access.V1_GET.values(), *access.V1_POST.values()))


def test_switching_on_needs_the_confirmation_and_is_journaled(agy_bin, tmp_path, owner_home):
    h = H(tmp_path)
    with pytest.raises(ValueError, match="Google получит всё"):             # без «согласен» — отказ с текстом
        route.agy_prefs_set(h, {"full": True})
    with pytest.raises(ValueError, match="Секреты \\(ключи, пароли\\) не передаются никогда"):
        route.agy_prefs_set(h, {"full": True, "ack": "yes"})
    assert "agy_full" not in h.state and h.events == []
    assert route.agy_prefs_set(h, {"full": True, "ack": True})["full"] is True
    assert h.state["agy_full"] is True and h.events == [("agy_full", {"on": True, "ack": True})]
    route.agy_prefs_set(h, {"full": True, "ack": True})                     # то же значение — не новая запись
    route.agy_prefs_set(h, {"effort": "low"})                                # другие настройки журнал не трогают
    assert len(h.events) == 1 and h.state["agy_full"] is True               # и флаг не слетает
    assert route.agy_prefs_set(h, {"full": False})["full"] is False
    assert h.state["agy_full"] is False and h.events[-1] == ("agy_full", {"on": False, "ack": False})


def test_switching_off_removes_google_from_agy_settings_at_once(agy_bin, tmp_path, owner_home):
    h = H(tmp_path, state={"agy_prefs": {"owner": {"mcp": True}}})
    route.agy_prefs_set(h, {"full": True, "ack": True})
    harness.HARNESSES["antigravity"].launch(path=str(tmp_path), mcp=True, full=True)    # окно запущено при включённом
    assert set(config_of(owner_home)) == {*GOOGLE, *PLAIN}
    r = route.agy_prefs_set(h, {"full": False})
    assert r["full"] is False and r["cleaned"] is True
    assert set(config_of(owner_home)) == {"context7", "github"}              # «проверенные» остались, Google — нет
    route.agy_prefs_set(h, {"mcp": False})
    harness.HARNESSES["antigravity"].launch(path=str(tmp_path), mcp=False)
    assert config_of(owner_home) == {}


def test_restart_of_a_window_with_unknown_mark_never_gets_full(agy_bin, tmp_path):
    """Окно с непонятной отметкой (отрицательный ID, не число) для ``window_person`` — «владелец», но полного доступа
    ему не положено; окно владельца (без отметки или с его ID) — получает."""
    from gas_pult import webapp
    p = make_panel(tmp_path, [], {"agy_members": True, "agy_full": True})
    p.cfg = type("C", (), {"owners": [1]})()
    h = harness.HARNESSES["antigravity"]
    for by in ("", "1"):
        assert webapp.Panel.agent_kw(p, h, w={"id": "@9", "by": by})["full"]() is True, by
    for by in ("-5", "abc", "99999999999"):
        assert webapp.Panel.agent_kw(p, h, w={"id": "@9", "by": by})["full"] is False, by
    assert webapp.Panel.agent_kw(p, h, w={"id": "@9", "by": "77"})["full"] is False         # участник


def test_launch_started_before_switch_off_cannot_write_google_afterwards(tmp_path):
    """Запуск окна успел решить «полный доступ включён», а выключение пришло, пока он ждал замок файла настроек agy:
    под замком решение спрашивают заново — Google не записывается."""
    agy = tmp_path / "agy"
    cfg = agy / ".gemini" / "config"
    cfg.mkdir(parents=True)
    flag, res, asked, started = {"on": True}, [], [], threading.Event()

    def still():
        asked.append(flag["on"])
        started.set()
        return flag["on"]

    with store.locked(cfg / ".gas_pult_mcp.lock"):
        t = threading.Thread(target=lambda: res.append(agy_journal.sync_mcp(None, agy, enabled=False, full=still)))
        t.start()
        assert started.wait(10)                                              # запуск решил «включено» и ждёт замок
        flag["on"] = False
    t.join(10)
    assert asked == [True, False]                                            # под замком спросили заново
    assert res == [0] and not (cfg / "mcp_config.json").exists()
    flag["on"] = True                                                        # и когда включено — переносит
    assert agy_journal.sync_mcp(None, agy, enabled=False, full=lambda: flag["on"]) == len(GOOGLE) + len(PLAIN)


def test_switching_off_waits_for_a_first_write_in_progress(tmp_path):
    """Первый перенос ещё пишет (замок взят, метки нет), а выключение пришло: оно не возвращается «ничего нет», а ждёт
    замок и убирает записанное."""
    agy = tmp_path / "agy"
    cfg = agy / ".gemini" / "config"
    cfg.mkdir(parents=True)
    res, done = [], threading.Event()
    with store.locked(cfg / ".gas_pult_mcp.lock"):                           # «запуск» внутри замка, метки ещё нет
        t = threading.Thread(target=lambda: (res.append(agy_journal.sync_mcp(None, agy, enabled=False)), done.set()))
        t.start()
        assert not done.wait(0.5)                                            # выключение ждёт, а не уходит с «0»
        agy_journal.sync_mcp(None, agy, enabled=False, full=True)            # запуск дописывает (замок вложенный)
    assert done.wait(10) and config_of(agy) == {}                            # и после него — убрано


def test_interrupted_update_keeps_both_fingerprints_so_cleanup_still_works(tmp_path, monkeypatch):
    agy = tmp_path / "agy"
    agy_journal.sync_mcp(None, agy, enabled=False, full=True)
    first = config_of(agy)["gmail"]
    (tmp_path / "home" / ".claude.json").write_text(json.dumps({"mcpServers": {
        **ALL, "gmail": {**GOOGLE["gmail"], "headers": {"Authorization": "Bearer NEW"}}}}))
    real, n = agy_journal.write_private, []

    def second_fails(path, text, *a, **k):
        n.append(1)
        if len(n) == 2:                                                       # конфиг не записался
            raise OSError("диск занят")
        return real(path, text, *a, **k)

    monkeypatch.setattr(agy_journal, "write_private", second_fails)
    with pytest.raises(OSError):
        agy_journal.sync_mcp(None, agy, enabled=False, full=True)
    monkeypatch.setattr(agy_journal, "write_private", real)
    assert config_of(agy)["gmail"] == first                                   # на диске старая запись
    assert agy_journal.sync_mcp(None, agy, enabled=False) == 0
    assert config_of(agy) == {}                                               # и выключение её всё равно убрало


def test_switching_off_again_repeats_the_cleanup_after_a_write_failure(agy_bin, tmp_path, owner_home, monkeypatch):
    h = H(tmp_path)
    route.agy_prefs_set(h, {"full": True, "ack": True})
    harness.HARNESSES["antigravity"].launch(path=str(tmp_path), full=True)
    assert "gmail" in config_of(owner_home)
    real, calls = agy_journal.sync_mcp, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("диск занят")
        return real(*a, **k)

    monkeypatch.setattr(route.agy_journal, "sync_mcp", flaky)
    assert route.agy_prefs_set(h, {"full": False})["cleaned"] is False       # флажок снят, а Google ещё в настройках
    assert h.state["agy_full"] is False and "gmail" in config_of(owner_home)
    assert route.agy_prefs_set(h, {"full": False})["cleaned"] is True        # повтор той же команды — убирает
    assert config_of(owner_home) == {} and len(calls) == 2
    assert [e for e, _ in h.events] == ["agy_full", "agy_full"] and h.events[1][1]["on"] is False   # повтор — не запись


def test_marker_is_written_first_so_a_failure_never_leaves_unlabeled_google(tmp_path, monkeypatch):
    agy = tmp_path / "agy"
    real, n = agy_journal.write_private, []

    def third_fails(path, text, *a, **k):
        n.append(Path(path).name)
        if len(n) == 3:                                                       # метка → конфиг → точная метка
            raise OSError("диск полон")
        return real(path, text, *a, **k)

    monkeypatch.setattr(agy_journal, "write_private", third_fails)
    with pytest.raises(OSError):
        agy_journal.sync_mcp(None, agy, enabled=False, full=True)
    assert n == [".gas_pult_mcp_synced.json", "mcp_config.json", ".gas_pult_mcp_synced.json"]
    monkeypatch.setattr(agy_journal, "write_private", real)
    assert "gmail" in config_of(agy) and agy_journal.sync_mcp(None, agy, enabled=False) == 0
    assert config_of(agy) == {}                                              # метка была — Google убран, а не «ручной»


def test_service_account_keys_and_credential_files_are_secrets_too():
    why = agy_journal.secret_why
    assert why("sa", {"command": "x", "env": {"GOOGLE_APPLICATION_CREDENTIALS": "/tmp/service-account.json"}})
    assert why("sa", {"command": "x", "args": ["--creds", "/srv/credentials.json"]})
    assert why("sa", {"command": "x", "args": ["client_secret_123.json"]})
    assert why("sa", {"command": "x", "env": {"SSL_KEY_FILE": "/etc/ssl/private/site"}})
    assert why("sa", {"command": "x", "env": {"GOOGLE_APPLICATION_CREDENTIALS": "sa"}})   # путь без папки и расширения
    assert why("sa", {"command": "x", "env": {"DB_PASSWORD_FILE": "dbpass"}})
    assert why("ok", {"command": "x", "env": {"GOOGLE_API_KEY": "abc123", "TOKEN_TTL": "30"}}) is None
    assert why("ok", {"command": "x", "args": ["--config", "package.json"]}) is None
    assert why("drive", {"command": "x", "env": {"RCLONE_CONFIG": "/home/u/.config/rclone/rclone.conf"}}) is None


def test_login_needs_a_key_looking_header_or_parameter_not_any():
    why = agy_journal.login_why
    url = "https://api.example.test/mcp"
    assert why({"serverUrl": url, "headers": {"User-Agent": "x"}}, {})                   # обычный заголовок — не ключ
    assert why({"serverUrl": url + "?lang=ru"}, {})
    assert why({"serverUrl": url, "headers": {"Authorization": "Bearer k"}}, {}) is None
    assert why({"serverUrl": url, "headers": {"X-API-Key": "k"}}, {}) is None
    assert why({"serverUrl": url, "headers": {"Authorization": ""}}, {})                  # пустой ключ — не ключ
    assert why({"serverUrl": url + "?api_key=k"}, {}) is None and why({"serverUrl": url + "?token=k"}, {}) is None


def test_string_that_cannot_be_written_skips_the_server_not_the_window(agy_bin, tmp_path, owner_home):
    servers = {**ALL, "weird": {"command": "x", "args": ["\ud800"]}, "na\ud800me": {"command": "y"}}
    (owner_home / ".claude.json").write_text(json.dumps({"mcpServers": servers}))
    keep, skip = agy_journal.mcp_plan(None, full=True)
    assert "weird" not in keep and "не читаются" in skip["weird"] and "gmail" in keep
    assert "na\ud800me" not in keep and "na\ud800me" in skip                  # и одиночный суррогат в имени
    harness.HARNESSES["antigravity"].launch(path=str(tmp_path), full=True)    # окно запускается
    assert "gmail" in config_of(owner_home) and "weird" not in config_of(owner_home)


# ---------- по-настоящему, через сервер: роли и журнал ----------
def test_http_roles_journal_and_labels(web, agy_bin, monkeypatch):  # noqa: F811
    real = agy_journal.executor_status
    monkeypatch.setattr(agy_journal, "executor_status", lambda *a, **k: real(*a, run=fake_agy(), wait=True, **k))
    monkeypatch.setattr(agy_journal, "models_cached", lambda home=None: {"models": [], "checking": False})
    p, base = web
    p.pult.set_state(agy_members=True)                                        # участникам Antigravity открыт
    tokens = {}
    for uid, role in ((7501, "member"), (7502, "admin"), (7503, "viewer")):
        p.people.add(uid, role, f"u{uid}")
        guest_ready(p, uid)
        tokens[role] = p.auth.issue(uid)
    owner = p.auth.issue(OWNER)
    for role, tok in tokens.items():
        st, _, d = req(base, "/api/agy/prefs", {"full": True, "ack": True}, tok)
        assert st == 403, role
    assert p.pult.state().get("agy_full") is not True
    st, _, d = req(base, "/api/agy/prefs", {"full": True}, owner)
    assert st == 400 and "Google получит всё" in d["error"]                   # владелец без подтверждения — тоже нет
    st, _, d = req(base, "/api/agy/prefs", {"full": True, "ack": True}, owner)
    assert st == 200 and d["full"] is True and p.pult.state()["agy_full"] is True
    st, _, d = req(base, "/api/agy", token=owner)
    assert d["full"] is True and d["data_note"].startswith("Полный доступ (решение владельца)")
    st, _, d = req(base, "/api/agy", token=tokens["member"])
    assert d["full"] is False and "PUBLIC" in d["data_note"] and "full_confirm" not in d
    note = lambda tok: next(a for a in req(base, "/api/meta", token=tok)[2]["agents"] if a["id"] == "antigravity")  # noqa: E731
    assert note(owner)["note"].startswith("полный доступ (решение владельца)") and note(owner)["full"] is True
    assert "PUBLIC" in note(tokens["member"])["note"] and "full" not in note(tokens["member"])
    ev = [json.loads(x) for x in (p.cfg.data / "chat-events.jsonl").read_text().splitlines()]
    row = next(x for x in ev if x["ev"] == "agy_full")                       # кто, откуда, когда
    assert row["on"] is True and row["uid"] == OWNER and row["via"] and row["ts"] > 0
    assert sum(1 for x in ev if x["ev"] == "agy_full") == 1                  # отказы в журнал решений не попали
    assert req(base, "/api/agy/prefs", {"full": False}, owner)[2]["full"] is False
    assert [x["on"] for x in map(json.loads, (p.cfg.data / "chat-events.jsonl").read_text().splitlines())
            if x["ev"] == "agy_full"] == [True, False]


# ---------- реестр исполнителей ----------
def test_registry_marks_full_access_for_owner_only(monkeypatch, tmp_path, agy_bin):
    monkeypatch.setattr(executors, "_agy", agy_journal)
    monkeypatch.setattr(executors, "binary", lambda name: agy_bin if name == "antigravity" else "")
    monkeypatch.delenv("GAS_PULT_PROVIDERS_POLICY", raising=False)
    agy_journal.executor_status(None, agy_bin, run=fake_agy(), wait=True)             # кэш — как у панели
    pol = {}

    def row(owner=True, state=None):
        return executors.agent("antigravity", countries={"NL"}, owner=owner, pol=pol, state=state or {}, now=2e9)

    assert row()["policy"]["class"] == "PUBLIC" and "PUBLIC" in row()["policy"]["why"]          # по умолчанию
    on = row(state={"agy_full": True})
    assert on["policy"]["class"] == "INTERNAL" and on["policy"]["source"] == "agy"
    assert on["policy"]["why"].startswith("Полный доступ (решение владельца)") and "PUBLIC" not in on["policy"]["why"]
    other = row(owner=False, state={"agy_members": True, "agy_full": True})
    assert other["why"] == "own_login" and other["policy"]["class"] == "unknown"           # участнику — ничего


# ---------- интерфейс ----------
def test_card_has_switch_text_from_server_and_core_does_not_grow():
    js = (WEB / "web" / "js" / "agy.js").read_text(encoding="utf-8")
    assert 'id="agyFull"' in js and "d.full_confirm" in js and "d.full_label" in js
    assert '{ full: true, ack: true }' in js and '{ full: false }' in js          # включить — с подтверждением
    assert "d.full_plan" in js and "#agyFullYes" in js and "Оставить закрытым" in js and "Включить полный доступ" in js
    assert "Диск, почта и календарь Google — никогда" in js                       # по умолчанию карточка как была
    assert "agyFullRetry" in js and "cleanFailed" in js                          # не вышло убрать — кнопка «ещё раз»
    assert "Открытые окна Antigravity перезапустите" in js                        # выключили — честно про открытые окна
    assert 'meta.agents = (await api("/api/meta")).agents' in js                  # меню «Настройки» — свежая подпись
    core = (WEB / "web" / "index.html").read_text(encoding="utf-8")
    assert "agyFull" not in core and "full_confirm" not in core and len(core.encode()) < 770000
    settings = (WEB / "web" / "js" / "settings.js").read_text(encoding="utf-8")
    assert "полный доступ (решение владельца)" in settings and "только открытые данные" in settings
