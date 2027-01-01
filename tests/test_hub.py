"""«Мессенджер» (T592, PR 1): сущности, каналы, ссылка на пользователя, подсказки, лента; у каждого человека своя база.
Данные выдуманные, текстов переписки в проверках нет."""

import stat
import types

import pytest

from gas_pult import access, api_spec, inbox
from gas_pult import messengers as M
from gas_pult.hub import feed, store
from gas_pult.routes import hub as routes

NOW = 1_800_000_000.0


@pytest.fixture
def hub(tmp_path):
    return store.Hub(tmp_path / "hub.sqlite3")


def rows():
    return [{"id": "whatsapp:1@s.whatsapp.net:A1", "svc": "whatsapp", "chat": "1@s.whatsapp.net", "from": "Анна К.",
             "ts": NOW - 5, "line": "x"},
            {"id": "max:42:m1", "svc": "max", "chat": "42", "from": "Анна К.", "ts": NOW - 10, "line": "y"},
            {"id": "mail:b:7", "svc": "mail", "chat": "b:7", "from": "Магазин", "ts": NOW - 50, "line": "z"}]


# ---------- хранилище ----------

def test_entity_channel_and_user_link_are_separate_records(hub):
    e = hub.add_entity("human", "  Анна   К. ", "коллега")
    assert e["name"] == "Анна К." and e["channels"] == [] and e["user"] == ""
    ch = hub.add_channel(e["id"], "whatsapp", value="+7 999 000-00-00", label="рабочий")
    assert ch["value"] == "+79990000000" and ch["how"] == "manual" and ch["chat"] == ""      # правила taskcontact
    hub.link_user(e["id"], "12345")
    got = hub.get(e["id"])
    assert got["user"] == "12345" and len(got["channels"]) == 1
    assert hub.unlink_user(e["id"])["user"] == "" and hub.get(e["id"])["channels"]            # контакт остался


def test_bad_input_is_refused_with_a_human_text(hub):
    h, a = hub.add_entity("human", "Анна"), hub.add_entity("agent", "gas-pult-1")
    for args, text in [(("Z", "x"), "сущность"), (("human", " "), "имя")]:
        with pytest.raises(ValueError, match=text):
            hub.add_entity(*args)
    with pytest.raises(ValueError, match="международном виде"):
        hub.add_channel(h["id"], "whatsapp", value="8 999")
    with pytest.raises(ValueError, match="канал"):
        hub.add_channel(h["id"], "icq", value="1")
    with pytest.raises(ValueError, match="окно пульта"):
        hub.add_channel(h["id"], "pult", chat="gas-pult-1", confirmed=True)
    with pytest.raises(ValueError, match="один канал"):
        hub.add_channel(a["id"], "whatsapp", value="+79990000000")
    with pytest.raises(ValueError, match="число"):
        hub.link_user(h["id"], "abc")


def test_linking_a_chat_needs_a_human_and_one_chat_has_one_owner(hub):
    a, b = hub.add_entity("human", "Анна"), hub.add_entity("human", "Борис")
    with pytest.raises(PermissionError):
        hub.add_channel(a["id"], "max", chat="42")                      # без подтверждения человека — нельзя
    hub.add_channel(a["id"], "max", chat="42", confirmed=True)
    with pytest.raises(ValueError, match="уже привязан к «Анна»"):
        hub.add_channel(b["id"], "max", chat="42", confirmed=True)
    assert hub.owner_of("max", "42")["id"] == a["id"] and hub.owner_of("max", "43") is None


def test_unlink_closes_the_link_and_keeps_history_and_frees_the_chat(hub):
    a, b = hub.add_entity("human", "Анна"), hub.add_entity("human", "Борис")
    cid = hub.add_channel(a["id"], "max", chat="42", confirmed=True)["id"]
    assert hub.unlink(cid)["channels"] == []
    with pytest.raises(LookupError):
        hub.unlink(cid)                                                  # повторно — ничего не ломает
    hub.add_channel(b["id"], "max", chat="42", confirmed=True)           # чат свободен: связывает уже другой человек
    acts = [x["action"] for x in hub.history(a["id"])]
    assert acts == ["unlink", "link", "create"]                          # журнал не стирается
    with hub._db() as c:
        assert c.execute("SELECT count(*) FROM channels").fetchone()[0] == 2     # строка осталась с временем закрытия


def test_archive_is_a_flag_not_a_delete(hub):
    a = hub.add_entity("human", "Анна")
    hub.edit_entity(a["id"], archived=True)
    assert hub.listing() == [] and hub.listing(True)[0]["archived"]
    hub.edit_entity(a["id"], archived=False)
    assert hub.listing()[0]["id"] == a["id"]


def test_database_file_is_private_and_migration_is_additive(tmp_path):
    h = store.Hub(tmp_path / "x" / "hub.sqlite3")
    h.add_entity("human", "Анна")
    assert stat.S_IMODE(h.path.stat().st_mode) == 0o600
    store.Hub(h.path).add_entity("agent", "gas-pult-1")                   # повторное открытие ничего не стирает
    assert sorted(e["name"] for e in store.Hub(h.path).listing()) == ["gas-pult-1", "Анна"]


# ---------- чтение ----------

def test_unlinked_chats_and_suggestions_never_merge_by_themselves(hub):
    a = hub.add_entity("human", "анна к.")
    free = feed.unlinked(rows(), hub)
    assert [(c["svc"], c["chat"]) for c in free] == [("whatsapp", "1@s.whatsapp.net"), ("max", "42"), ("mail", "b:7")]
    sug = feed.suggest(free, hub.listing())
    assert {(s["svc"], s["entity"]) for s in sug} == {("whatsapp", a["id"]), ("max", a["id"])}
    assert hub.get(a["id"])["channels"] == []                            # предложили — не связали
    hub.add_entity("human", "Анна К.")                                    # тёзки: имя подходит двум — подсказки нет
    assert feed.suggest(free, hub.listing()) == []
    hub.add_channel(a["id"], "max", chat="42", confirmed=True)
    assert ("max", "42") not in [(c["svc"], c["chat"]) for c in feed.unlinked(rows(), hub)]


def test_lights_show_connected_waiting_and_login_only(monkeypatch):
    st = {"services": [{"id": "whatsapp", "title": "WhatsApp", "connected": True, "running": True, "who": "+7…"},
                       {"id": "max", "title": "MAX", "connected": True, "running": False},
                       {"id": "telegram", "title": "Telegram", "connected": False, "consented": True},
                       {"id": "vk", "title": "VK", "connected": False, "consented": False}]}
    got = feed.lights(st, probe=lambda svc, op, **k: {"ready": True})
    assert [(x["svc"], x["state"]) for x in got] == [("whatsapp", "ok"), ("max", "wait"), ("telegram", "login")]


def test_timeline_merges_channels_marks_source_and_isolates_a_failure(hub, monkeypatch):
    a = hub.add_entity("human", "Анна")
    hub.add_channel(a["id"], "whatsapp", chat="1@s", confirmed=True)
    hub.add_channel(a["id"], "max", chat="42", confirmed=True)
    hub.add_channel(a["id"], "telegram", value="@anna_k")                  # адрес без чата — ленты нет, ошибки нет

    def thread(svc, chat, limit=30):
        if svc == "max":
            raise ValueError("мост не отвечает")
        return {"messages": [{"from": "Анна", "ts": 5.0, "text": "t1", "mine": False}]}
    monkeypatch.setattr(inbox, "thread", thread)
    t = feed.timeline(hub.get(a["id"]))
    assert [(m["svc"], m["channel"]) for m in t["messages"]] == [("whatsapp", "WhatsApp (личный)")]
    assert [e["svc"] for e in t["errors"]] == ["max"]


# ---------- адреса: у каждого человека своя база, выключатель, права ----------

def fake(data, uid=None, hub_on=True):
    return types.SimpleNamespace(panel=types.SimpleNamespace(cfg=types.SimpleNamespace(data=data, hub=hub_on)),
                                 person=lambda: uid, space=lambda: None)


@pytest.fixture
def srv(tmp_path, monkeypatch):
    monkeypatch.delenv("GAS_MSG_DIR", raising=False)
    monkeypatch.setattr(inbox, "gather", lambda now=None, mail=True: rows())
    monkeypatch.setattr(feed, "lights", lambda states=None: [])
    monkeypatch.setattr(M, "shared_root", lambda: tmp_path / "owner-msg", raising=False)
    return tmp_path


def test_each_person_sees_only_own_entities(srv):
    owner, member = fake(srv), fake(srv, "777")
    routes.hub_entity(owner, {"kind": "human", "name": "Анна"})
    routes.hub_entity(member, {"kind": "human", "name": "Борис"})
    assert [p["name"] for p in routes.hub_get(owner, {})["people"]] == ["Анна"]
    assert [p["name"] for p in routes.hub_get(member, {})["people"]] == ["Борис"]
    assert (srv / "people" / "777" / "messengers" / "hub.sqlite3").is_file()


def test_switch_off_hides_the_screen_and_refuses_writes_but_keeps_data(srv):
    routes.hub_entity(fake(srv), {"kind": "human", "name": "Анна"})
    off = fake(srv, hub_on=False)
    assert routes.hub_get(off, {}) == {"enabled": False}
    with pytest.raises(ValueError, match="выключен"):
        routes.hub_entity(off, {"kind": "human", "name": "Борис"})
    assert [p["name"] for p in routes.hub_get(fake(srv), {})["people"]] == ["Анна"]


def test_state_has_people_agents_unlinked_and_suggestions(srv):
    s = fake(srv)
    routes.hub_entity(s, {"kind": "human", "name": "Анна К."})
    routes.hub_entity(s, {"kind": "agent", "name": "gas-pult-1"})
    out = routes.hub_get(s, {})
    assert out["enabled"] and [a["name"] for a in out["agents"]] == ["gas-pult-1"]
    assert len(out["unlinked"]) == 3 and len(out["suggest"]) == 2


def test_routes_are_member_only_and_labeled_for_space():
    assert set(access.HUB) <= access.MEMBER_ONLY and set(access.HUB) <= access.SPACE_CLOSED
    assert api_spec.unlabeled() == []


def test_module_has_no_way_to_send_except_the_one_button_handler():
    """Модель и чтение (``hub/``) ничего не отправляют; в адресах отправка — только в ``hub_send`` (кнопка человека,
    tests/test_hub_send.py)."""
    from pathlib import Path
    root = Path(store.__file__).parent
    code = "\n".join(p.read_text(encoding="utf-8") for p in root.glob("*.py"))
    for word in ("propose", '"send"', "reply(", "apply(", "run_own", "_core", "approvals"):
        assert word not in code, word
    src = Path(routes.__file__).read_text(encoding="utf-8")
    outside = src.split("def hub_send")[0] + "def hub_entity" + src.split("def hub_entity", 1)[1]
    for word in ("inbox.reply(", "run_own", "approvals.grant"):
        assert word not in outside, word


def test_light_is_not_green_while_the_running_bridge_is_not_ready(monkeypatch):
    """Настоящий MAX 26.12: мост запущен, но ждёт QR (``ready: false``), запросы висят — огонёк не «на связи»."""
    st = {"services": [{"id": "maxweb", "title": "MAX", "connected": True, "running": True},
                       {"id": "whatsapp", "title": "WhatsApp", "connected": True, "running": True}]}

    def probe(svc, op, **k):
        if svc == "maxweb":
            return {"linked": True, "ready": False, "qr": True}
        if svc == "whatsapp":
            return {"ready": True}
    got = feed.lights(st, probe=probe)
    assert [(x["svc"], x["state"]) for x in got] == [("maxweb", "login"), ("whatsapp", "ok")]
    assert got[0]["action"] == "login" and got[0]["text"] == "нужен вход" and "action" not in got[1]
    starting = lambda svc, op, **k: {"linked": True, "ready": False, "qr": False}             # noqa: E731 — мост ещё поднимается
    assert feed.lights(st, probe=starting)[0]["state"] == "wait"
    unlinked = lambda svc, op, **k: {"linked": False, "ready": False}                         # noqa: E731
    assert feed.lights(st, probe=unlinked)[0]["state"] == "login"

    def dead(svc, op, **k):
        raise M.BridgeError("нет ответа")
    assert feed.lights(st, probe=dead)[0]["state"] == "wait"
    assert feed.lights(st, probe=lambda svc, op, **k: {})[0]["state"] == "ok"      # мост не сообщает ready — как было


# ---------- импорт по галочкам, объединение, разъединение (T592, шаг 2) ----------

def test_import_needs_confirmation_skips_groups_and_busy_chats_and_creates_per_item(hub):
    anna = hub.add_entity("human", "Анна")
    hub.add_channel(anna["id"], "max", chat="42", confirmed=True)
    items = [{"svc": "whatsapp", "chat": "1@s.whatsapp.net", "name": "Борис"},
             {"svc": "whatsapp", "chat": "77@g.us", "name": "Семья"},                 # группа — не человек
             {"svc": "max", "chat": "42", "name": "Анна"},                           # уже привязан
             {"svc": "mail", "chat": "b:7", "name": "Магазин", "entity": anna["id"]},  # к существующему
             {"svc": "icq", "chat": "9", "name": "?"}]
    with pytest.raises(PermissionError):
        hub.import_items(items)
    n_before = len(hub.listing())
    out = hub.import_items(items, confirmed=True)
    assert [x["svc"] for x in out["created"]] == ["whatsapp"] and [x["svc"] for x in out["linked"]] == ["mail"]
    assert [x["why"][:8] for x in out["skipped"]] == ["группа —", "уже прив", "нужны ка"]
    assert len(hub.listing()) == n_before + 1                                       # лишних людей нет
    assert hub.owner_of("whatsapp", "1@s.whatsapp.net")["name"] == "Борис"
    assert hub.owner_of("mail", "b:7")["id"] == anna["id"]


def test_merge_is_preview_confirm_and_undo_and_never_moves_or_deletes(hub):
    a, b = hub.add_entity("human", "Анна К."), hub.add_entity("human", "анна к")
    hub.add_channel(a["id"], "max", chat="42", confirmed=True)
    hub.add_channel(b["id"], "whatsapp", chat="1@s", confirmed=True)
    sug = hub.merge_suggest()
    assert len(sug) == 1 and {sug[0]["a"]["id"], sug[0]["b"]["id"]} == {a["id"], b["id"]}
    pv = hub.merge_preview(a["id"], b["id"])
    assert pv["into"]["id"] == a["id"] and [m["svc"] for m in pv["moves"]] == ["whatsapp"]
    assert hub.get(b["id"]).get("merged_into") is None                              # предпросмотр ничего не меняет
    with pytest.raises(PermissionError):
        hub.merge(a["id"], b["id"])
    merged = hub.merge(a["id"], b["id"], confirmed=True)
    assert sorted(c["svc"] for c in merged["channels"]) == ["max", "whatsapp"]
    assert [c.get("from") for c in merged["channels"] if c["svc"] == "whatsapp"] == ["анна к"]
    assert [e["id"] for e in hub.listing()] == [a["id"]] and hub.merge_suggest() == []
    assert hub.owner_of("whatsapp", "1@s")["id"] == b["id"]                  # связь чата осталась у прежней записи
    hub.unmerge(b["id"])
    assert sorted(e["id"] for e in hub.listing()) == sorted([a["id"], b["id"]])
    assert [c["svc"] for c in hub.get(a["id"])["channels"]] == ["max"]
    assert [x["action"] for x in hub.history(a["id"])][:2] == ["unmerge", "merge"]  # журнал полный


def test_merge_refuses_bad_pairs(hub):
    a, b, ag = hub.add_entity("human", "А"), hub.add_entity("human", "Б"), hub.add_entity("agent", "gp-1")
    with pytest.raises(ValueError, match="один и тот же"):
        hub.merge_preview(a["id"], a["id"])
    with pytest.raises(ValueError, match="только люди"):
        hub.merge_preview(a["id"], ag["id"])
    hub.link_user(a["id"], "1")
    hub.link_user(b["id"], "2")
    with pytest.raises(ValueError, match="пользователем"):
        hub.merge_preview(a["id"], b["id"])
    hub.unlink_user(b["id"])
    hub.merge(a["id"], b["id"], confirmed=True)
    c = hub.add_entity("human", "В")
    with pytest.raises(ValueError, match="уже объединён"):
        hub.merge_preview(c["id"], b["id"])
    with pytest.raises(ValueError, match="сначала отмените"):
        hub.merge_preview(c["id"], a["id"])
    with pytest.raises(LookupError):
        hub.unmerge(c["id"])


def test_candidates_include_whatsapp_contacts_without_chats_and_mark_groups(hub, monkeypatch, tmp_path):
    monkeypatch.setattr(M, "svc_dir", lambda svc: tmp_path)
    monkeypatch.setattr(M, "names_read", lambda d: {"5@s.whatsapp.net": "Вера", "1@s.whatsapp.net": "Анна К.",
                                                    "9@g.us": "Семья", "6@s.whatsapp.net": ""})
    c = feed.candidates(rows(), hub)
    byc = {x["chat"]: x for x in c}
    assert byc["5@s.whatsapp.net"]["source"] == "contacts" and not byc["5@s.whatsapp.net"]["group"]
    assert "9@g.us" not in byc and "6@s.whatsapp.net" not in byc           # группы из книги имён и безымянные — нет
    assert list(byc).count("1@s.whatsapp.net") == 1                         # чат из «Входящих» — один раз


def test_new_routes_are_member_only_and_never_send(srv):
    assert {"/api/hub/import", "/api/hub/merge"} <= set(access.HUB) <= access.SPACE_CLOSED
    s = fake(srv)
    with pytest.raises(PermissionError):
        routes.hub_import(s, {"items": [{"svc": "max", "chat": "42"}]})
    out = routes.hub_import(s, {"items": [{"svc": "max", "chat": "42", "name": "Анна К."}], "confirmed": True})
    assert len(out["created"]) == 1
    a = routes.hub_entity(s, {"kind": "human", "name": "анна к"})
    assert routes.hub_get(s, {})["merge_suggest"][0]["why"] == "то же имя"
    first = routes.hub_get(s, {})["people"][0]
    pv = routes.hub_merge(s, {"act": "preview", "into": first["id"], "id": a["id"]})
    assert pv["into"]["id"] == first["id"] and pv["from"]["id"] == a["id"] and pv["moves"] == []


def test_expired_max_login_keeps_data_and_asks_for_login(tmp_path, monkeypatch):
    """T621: вход MAX истёк («QR authentication expired»): файл входа на месте, мост запущен — огонёк «нужен вход», а не
    «переподключается»; переписка и данные не удаляются."""
    d = tmp_path / "maxweb"
    d.mkdir()
    (d / "account.json").write_text('{"connected": true, "who": "***"}')
    (d / "inbox.jsonl").write_text('{"id": "1", "chat": "42", "text": "x", "ts": 1}\n')
    st = {"services": [{"id": "maxweb", "title": "MAX", "connected": True, "running": True, "who": "***"}]}
    got = feed.lights(st, probe=lambda svc, op, **k: {"linked": True, "ready": False, "qr": True, "error": ""})
    assert got == [{"svc": "maxweb", "title": "MAX", "state": "login", "text": "нужен вход", "who": "***",
                    "action": "login"}]
    assert (d / "account.json").exists() and (d / "inbox.jsonl").read_text().strip()
