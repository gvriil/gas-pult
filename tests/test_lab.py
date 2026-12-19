"""Режим владельца: тестовые профили (lab.py, docs/OWNER-LAB.md). Сервер панели настоящий, окна и программы —
поддельные: команда запуска видна в ``wins.opened``. Настоящие подписки — стенд приёмки."""

import json
import re
import time
from pathlib import Path

import pytest
from test_chatstats import put as put_rows
from test_gate import ask
from test_gate import house as _house  # noqa: F401 — фикстура
from test_project_chats import call, server  # noqa: F401 — фикстура

from gas_pult import access, agent_watch, chatmcp, executors, fallback, focus, gate, guest_agents, lab, session_ops
from gas_pult.config import config_dir
from gas_pult.continuation import Continuation, script_command
from gas_pult.conversation import Ref

ALL = list(lab.WHAT)


def until(ready, secs: float = 5):
    """Ждать фоновую отправку новому агенту."""
    end = time.time() + secs
    while not ready():
        assert time.time() < end, "не дождались"
        time.sleep(0.02)


@pytest.fixture
def place(_house, monkeypatch):                                                   # noqa: F811
    """Панель, в которой режим включён: ``new(**kw)`` — профиль с ссылкой, ``.ask`` — запрос от его имени."""
    p, base, wins, pid, shop, left = _house
    monkeypatch.setattr(guest_agents, "codex_home", lambda tools=True: f"/guest/codex{'' if tools else '-bare'}")
    monkeypatch.setattr(guest_agents, "agy_home", lambda tools=True: f"/guest/agy{'' if tools else '-bare'}")
    monkeypatch.setattr(executors, "codex_login", lambda b, now, run=None: (True, now))
    ready = {"claude": "available", "codex": "available", "antigravity": "available"}
    classes = {"antigravity": "PUBLIC"}                          # как у личного входа Google (agy_journal.DATA_CLASS)

    def reg(**kw):
        def row(kind, i, title):
            st = ready.get(i, "available")
            return {"kind": kind, "id": i, "title": title, "status": st, "usable": st in executors.USABLE,
                    "why": "ready", "action": None,
                    "reason": "Лимит подписки исчерпан" if st == "limit_exhausted" else "готов",
                    "policy": {"class": classes.get(i, ""), "why": "x", "source": "y"}, "connectable": True,
                    "models": []}
        return {"executors": [row("executor", i, executors.TITLES[i]) for i in executors.EXECUTORS],
                "providers": [row("provider", i, t) for i, t in (("claude", "Claude"), ("openrouter", "OpenRouter"),
                                                                 ("zai", "Z.ai"))], "auto": {}, "ttl": 30}
    monkeypatch.setattr(executors, "registry", reg)
    monkeypatch.setattr(p, "setup_status", lambda fresh=False: {})
    p.lab.switch(True, 1)
    wins.set_focus = lambda wid, v: next(w for w in wins.wins if w["id"] == wid).update(focus=v)
    for agent in ("codex", "antigravity"):
        monkeypatch.setattr(type(gate.harness.HARNESSES[agent]), "journal", lambda *a, **k: None)
    (config_dir()).mkdir(parents=True, exist_ok=True)
    (config_dir() / guest_agents.MCP_FILE).write_text(json.dumps(
        {"codex": {"search": {"url": "http://127.0.0.1:1/s", "headers": {"Authorization": "Bearer G"}}}}))

    class Place:
        panel, url, w, project, folder, gone, status, cls = p, base, wins, pid, shop, left, ready, classes
        owner = p.auth.issue(1)

        def new(self, name="Мария", **kw):
            me = p.lab.put({"name": name, **kw})
            link = p.focus.new({"id": "", "path": str(shop), "name": "Магазин"}, 1, proj=pid, limit=lab.DEVICES,
                               profile=me["id"])
            ck = p.focus.open(link["token"], "", "Тест")[0]
            return type("Who", (), {"id": me["id"], "link": link["id"], "cookie": ck, "ask": staticmethod(
                lambda path, body=None: ask(base, ck, path, body)), "start": staticmethod(
                lambda profile="": ask(base, ck, "/api/project/session", {"id": pid, **({"profile": profile} if profile
                                                                                        else {})}))})()

        def cmd(self):
            return wins.opened[-1]["cmd"]
    return Place()


# ---------- выключатель ----------
def test_off_by_default_and_the_server_can_forbid(tmp_path):
    x = lab.Lab(tmp_path)
    assert x.on() is False and x.switch(True, 1) and x.on()
    assert lab.Lab(tmp_path, allowed=False).on() is False                         # запрет на сервере сильнее
    with pytest.raises(ValueError, match="owner_lab_mode"):
        lab.Lab(tmp_path, allowed=False).switch(True)
    x.switch(False)
    assert x.on() is False and (tmp_path / lab.FILE).stat().st_mode & 0o777 == 0o600


def test_profile_fields_are_checked(tmp_path):
    x = lab.Lab(tmp_path)
    me = x.put({"name": " Мария  Ивановна ", "role": "руководитель", "tg": [101, "101", 102]})
    assert me["name"] == "Мария Ивановна" and me["tg"] == [101, 102] and me["open"] == list(lab.DEFAULT)
    assert "more" not in me["open"]                                               # платное — только явно
    for bad in ({"name": ""}, {"name": "мария ивановна"}, {"name": "А", "open": ["root"]}, {"name": "А", "open": "x"},
                {"name": "А", "tg": ["-5"]}, {"name": "А", "tg": [102]}, {"name": "А", "tg": list(range(1, 9))}):
        with pytest.raises(ValueError):
            x.put(bad)
    with pytest.raises(LookupError):
        x.put({"name": "Б"}, "нет")
    assert x.put({"role": ""}, me["id"])["tg"] == [101, 102]                      # правка не стирает остальное


# ---------- три подписки ----------
@pytest.mark.parametrize(("agent", "head"), [
    ("claude", "claude "), ("codex", "env CODEX_HOME=/guest/codex /bin/codex "),
    ("antigravity", "env HOME=/guest/agy GAS_PULT_AUTO=")])
def test_three_subscriptions_start_with_guest_connections(place, agent, head):
    who = place.new()
    code, d = who.start(agent)
    assert code == 200 and place.cmd().startswith(head), (code, d, place.cmd())
    if agent == "claude":
        assert "--strict-mcp-config --mcp-config=" in place.cmd() and "claude-mcp.json" in place.cmd()
        f = Path(place.cmd().split("--mcp-config=")[1].split()[0])
        assert list(json.loads(f.read_text())["mcpServers"]) == ["search"]
        assert d["sid"] in place.panel.pult.state()["claude_pinned"]              # сам на платную модель не уйдёт
    if agent == "codex":
        assert 'approvals_reviewer="auto_review"' in place.cmd() and "features.apps=false" in place.cmd()
    ss = who.ask("/api/sessions")[1]["sessions"]
    assert [s["id"] for s in ss] == [d["id"]] and ss[0]["mcp_off"] == []          # пометок пульта человек не видит


def test_without_tools_there_are_no_connections(place):
    who = place.new(open=["claude", "codex", "antigravity"])
    for agent, mark in (("claude", "claude-mcp-none.json"), ("codex", "/guest/codex-bare"),
                        ("antigravity", "/guest/agy-bare")):
        assert who.start(agent)[0] == 200 and mark in place.cmd()
    assert json.loads(guest_agents.claude_mcp(False).read_text()) == {"mcpServers": {}}


def test_each_profile_has_exactly_what_is_open(place):
    table = {"claude": ["claude"], "codex": ["codex"], "antigravity": ["antigravity"], "openrouter": ["more"],
             "zai": ["more"], "pi": ["никогда"], "opencode": ["никогда"], "hermes": ["никогда"]}
    for i, have in enumerate((["claude"], ["codex"], ["antigravity"], ["more"], ["claude", "more"], [])):
        rec = place.panel.lab.rights({"profile": place.new(f"Профиль {i}", open=have).id})
        assert {a for a, need in table.items() if not gate.why(a, rec=rec)} == {
            a for a, need in table.items() if set(need) & set(have)}, have
        assert bool(gate.why("", rec=rec)) is (have == [])
    assert gate.why("claude", rec={"only": []}) == gate.NOTHING and gate.why("codex", rec={"only": ["claude"]}) == \
        gate.CLOSED


def test_menu_shows_only_what_is_open(place):
    who = place.new(open=["codex", "auto"])
    reg = who.ask("/api/executors")[1]
    assert [x["id"] for x in reg["executors"]] == ["codex"] and reg["providers"] == []
    assert reg["auto"]["provider"] == "codex" and not any(reg["executors"][0]["policy"].values())
    meta = who.ask("/api/meta")[1]
    assert meta["models"] == [] and meta["profiles"] == [] and [a["id"] for a in meta["agents"]] == ["codex"]
    assert place.new("Клиент", open=["claude"]).ask("/api/executors")[1]["auto"] is None
    for text in (json.dumps(reg, ensure_ascii=False), json.dumps(meta, ensure_ascii=False)):
        assert not any(x in text.lower() for x in ("тестов", "лаборатор", "owner_lab", "мария"))       # режима не видно


# ---------- выбор модели ----------
def test_new_chat_without_a_choice_takes_what_works(place):
    who = place.new()
    assert who.start()[0] == 200 and "/bin/codex" in place.cmd()                  # порядок — общий, executors.auto
    place.status["codex"] = "limit_exhausted"
    assert who.start()[0] == 200 and "/bin/agy" in place.cmd()
    place.status["antigravity"] = "needs_auth"
    code, d = who.start()
    assert code == 200 and place.cmd().startswith("claude ")
    place.status["claude"] = "limit_exhausted"
    code, d = who.start()
    assert code == 400 and "Сейчас недоступно всё, что вам открыто" in d["error"] and "openrouter" not in d["error"]
    assert len(place.w.opened) == 3                                               # платную сам не взял


def test_choice_of_the_person_is_never_replaced(place):
    who = place.new(open=ALL)                                                     # открыто всё, и платное тоже
    d = who.start("claude")[1]
    auto = place.panel.project_session(place.project, "claude", None, 1, guest={
        **place.panel.lab.rights(place.panel.focus._load()[who.link]), "id": who.link, "picked": True})
    place.w.set_focus(auto["id"], who.link)
    may = place.panel.pult.may_move
    mine, its = place.w.window(d["id"]), place.w.window(auto["id"])
    assert (may(mine, "codex"), may(its, "codex")) == (False, True)               # выбрал сам — не подменяем
    assert may(its, "openrouter") is False and may(its, "zai") is False           # платное — только выбором человека
    assert may({**mine, "focus": ""}, "openrouter") is True                       # обычные чаты — как раньше
    place.panel.lab.put({"open": ["claude", "auto"]}, who.id)
    assert may(its, "codex") is False                                             # закрыли — не переводим


def test_paid_model_only_by_choice(place):
    who = place.new(open=["more"])
    assert who.start()[1]["error"] == "Выберите модель для нового чата." and not place.w.opened
    assert who.ask("/api/meta")[1]["focus"]["pick"] is True and who.ask("/api/executors")[1]["auto"] is None
    assert who.start("openrouter")[0] == 200 and place.cmd().startswith("claude ")


def test_window_of_a_profile_stays_sealed_after_the_link_is_gone(place, monkeypatch):
    """Ссылку отозвали, а окно перезапустил владелец: его почты и Диска в чате профиля всё равно нет — и через год."""
    who = place.new()
    w = place.w.window(who.start("codex")[1]["id"])
    links, cfg = place.panel.focus, place.panel.cfg
    links.revoke(who.link)
    monkeypatch.setattr(focus, "KEEP", -1)                                        # погасшие записи чистим сразу
    links.new({"id": "", "path": "/p", "name": "Новая"}, 1, proj=place.project)
    for agent in guest_agents.AGENTS:
        assert guest_agents.kw(agent, links, w, cfg=cfg)["guest_home"].startswith("/guest/"), agent
    place.panel.lab.switch(False, 1)
    assert guest_agents.kw("codex", links, w, cfg=cfg) == {"guest_home": "/guest/codex-bare"}


def test_new_marks_win_over_old_ones(tmp_path):
    """«Инструменты» закрыли и сменили модель: новая сессия не наследует прежнюю пометку «с инструментами»."""
    f, go = tmp_path / lab.CHAT_MCP, Continuation(tmp_path)
    chatmcp.seal(f, "old", True)
    chatmcp.put(f, "old", ["Linear"])
    chatmcp.seal(f, "new", False)
    assert "claude-mcp-none.json" in go.rights("old", "new") and chatmcp.get(f, "new") == [chatmcp.NONE, "Linear"]


def test_ordinary_link_cannot_pose_as_a_profile():
    key = focus.Focus.person_key
    assert key({"proj": "p1", "name": "x", "profile": "ab12"}) != key({"proj": "p1", "name": "lab:ab12"})


def test_fallback_asks_before_moving():
    said = []
    sw = fallback.Switcher(None, lambda: {"fallback_chain": ["openrouter"]}, "claude", "NL", say=said.append,
                           keys=lambda: {"OPENROUTER_API_KEY": "k"}, may=lambda w, to: False)
    w = {"id": "@1", "name": "x", "path": "/p", "profile": "claude", "sid": ""}
    assert "запасных нет" in sw.act(w, "rate", 429) and "переключена" not in said[-1]


def test_switching_models_keeps_the_connections_closed(place):
    """Claude → Codex → Claude: новая сессия Claude снова без подключений владельца, даже если у Codex ещё нет id."""
    who = place.new()
    d = who.start("claude")[1]
    for to in ("codex", "claude", "antigravity", "claude"):
        code, d = who.ask("/api/restart", {"w": d["id"], "profile": to, "handoff": True})
        assert code == 200, d
        assert ("--strict-mcp-config" in place.cmd()) is (to == "claude") and ("/guest/" in place.cmd()) is (
            to != "claude"), (to, place.cmd())
        assert place.w.window(d["id"])["focus"] == who.link


def started_by_auto(place, who, agent):
    """Чат профиля, в котором модель взял сам пульт («Авто»): окно и его метки."""
    rec = {**place.panel.lab.rights(place.panel.focus._load()[who.link]), "id": who.link, "picked": True}
    d = place.panel.project_session(place.project, agent, None, 1, guest=rec)
    place.w.set_focus(d["id"], who.link)
    return next(w for w in place.w.wins if w["id"] == d["id"])


@pytest.fixture
def pult(place, monkeypatch):
    """Бот панели: закрытие окна и ожидание программы — поддельные, сказанное новому агенту — в ``told``."""
    p, told = place.panel.pult, []
    monkeypatch.setattr(p, "send", lambda chat, text, **kw: None)                      # в сеть тесты не ходят
    monkeypatch.setattr(p, "leave", lambda w, *a: "closed")
    monkeypatch.setattr(p, "say_when_ready", lambda wid, text, src="": told.append(text) or "")
    monkeypatch.setattr(session_ops, "registry_for_bot", lambda pult, uid=None: executors.registry())
    fallback.providers.save_key("openrouter", "k")                                     # платный запасной готов всегда
    p.set_state(fallback_chain=["openrouter"])
    place.w.respawn = lambda wid, path, cmd, mark="", sid=None: next(
        w for w in place.w.wins if w["id"] == wid).update(mark=mark, profile=mark)
    monkeypatch.setattr(p.fallback, "tmux", place.w)
    p.told = told
    return p


def test_auto_goes_on_with_another_subscription(place, pult):
    """У Claude кончился лимит: чат сам продолжает Codex — без подключений владельца, с ответом на вопрос человека."""
    who = place.new(open=["claude", "codex", "antigravity", "auto"])
    w = started_by_auto(place, who, "claude")
    talks = pult.carry.talks.store
    put_rows(talks, talks.link(w["sid"], [Ref(w["sid"], "claude", w["path"])])[0][1], [
        {"role": "user", "text": "Сколько паллет К-6693?", "ts": "2026-12-17 04:00", "model": ""}])
    said = pult.fallback.act(place.w.window(w["id"]), "rate", 429, "hit your limit")
    new = place.w.wins[-1]
    assert said.endswith("продолжает Codex") and new["mark"] == "codex" and new["focus"] == who.link
    assert "/guest/codex-bare" in place.cmd()
    until(lambda: pult.told)
    assert "осталось без ответа — ответь на него сейчас" in pult.told[0]
    ctx = Path(re.search(r"в файле (\S+)\. ", pult.told[0])[1]).read_text()
    assert "К-6693" in ctx and "прерван" in ctx
    place.status.update(claude="limit_exhausted", codex="limit_exhausted")            # и у Codex — остаётся третья
    new["harness"] = "codex"
    for stale in ({"sid": "другой"}, {"harness": "claude"}, {"id": "@999"}):           # сторож увидел прежнее окно
        assert agent_watch.move_on(pult, {**new, **stale}) == ""
    assert agent_watch.move_on(pult, dict(new)) == "Google Antigravity"
    place.status["antigravity"] = "limit_exhausted"
    assert pult.lab_next(place.w.wins[-1], "antigravity") == "" and len(place.w.opened) == 3


def test_auto_never_replaces_a_choice_or_takes_paid(place, pult):
    who = place.new(open=["claude", "codex", "auto"])
    mine = place.w.window(who.start("claude")[1]["id"])                               # модель выбрал сам человек
    assert "запасных нет" in pult.fallback.act(mine, "rate", 429, "hit your limit")
    only = place.new("Пётр", open=["claude", "codex"])                                # «Авто» профилю не открыто
    assert pult.lab_next(started_by_auto(place, only, "claude"), "claude") == ""
    assert len(place.w.opened) == 2


# ---------- обычные чаты владельца: сначала подписки, платное — после них ----------
def own(place, pult, profile="claude", **marks):
    """Обычный чат владельца (или, с метками, чужой)."""
    place.w.wins[:] = [w for w in place.w.wins if not marks or w.get("focus")]
    d = place.panel.open_in(str(place.folder), profile, None, 1)
    next(w for w in place.w.wins if w["id"] == d["id"]).update(marks)
    return place.w.window(d["id"])


def test_owner_chat_goes_on_with_a_subscription_not_a_paid_model(place, pult):
    """Лимит Claude в своём чате: раньше чат уходил на OpenRouter по ключу, хотя Codex свободен."""
    said = pult.fallback.act(own(place, pult), "rate", 429, "hit your limit")
    new = place.w.wins[-1]
    assert said.endswith("продолжает Codex") and new["mark"] == "codex" and not new.get("focus")
    assert place.cmd().startswith("/bin/codex") and "/guest/" not in place.cmd()       # с подключениями владельца
    place.status.update(codex="limit_exhausted")
    assert "переключена на OpenRouter" in pult.fallback.act(own(place, pult), "rate", 429)      # платное — последним


def test_work_chat_never_moves_to_a_model_that_learns(place, pult):
    """Antigravity под личным входом учится на запросах: рабочий чат сам туда не уходит. Открыл владелец — можно."""
    place.status.update(codex="limit_exhausted")
    place.cls["antigravity"] = "PUBLIC"
    assert pult.lab_next(own(place, pult), "claude") == ""
    place.cls["antigravity"] = "CONFIDENTIAL"
    assert pult.lab_next(own(place, pult), "claude") == "Google Antigravity"
    place.cls["antigravity"] = "PUBLIC"                                # а в тестовом профиле данные учебные
    who = place.new(open=["claude", "antigravity", "auto"])
    assert pult.lab_next(started_by_auto(place, who, "claude"), "claude") == "Google Antigravity"


def test_owner_chat_keeps_the_old_order_when_off_or_not_his(place, pult):
    link = place.panel.focus.new({"id": "", "path": str(place.folder), "name": "Магазин"}, 1, proj=place.project)
    for marks in ({"by": "777"}, {"focus": link["id"]}, {"space": "demo"}):
        assert pult.lab_next(own(place, pult, **marks), "claude") == "", marks
    back = own(place, pult)                                            # чат, который владелец вернул человеку по ссылке
    place.panel.focus.add_chat(link["id"], back["sid"])
    assert pult.lab_next(back, "claude") == ""
    pult.set_state(fallback_chain=[])                                  # пустой список — «не переключать сам»
    assert pult.lab_next(own(place, pult), "claude") == ""
    pult.set_state(fallback_chain=["openrouter"])
    place.panel.lab.switch(False)
    assert "переключена на OpenRouter" in pult.fallback.act(own(place, pult), "rate", 429)


def test_new_owner_chat_starts_on_a_subscription(place, pult, monkeypatch):
    """«Авто» в новом своём чате — подписка, хотя в списке запасных только платные (в бою так с 11.12). Допуск
    участника к платным моделям (paid_access, GAS-84) здесь не предмет проверки — выбор поставщика."""
    monkeypatch.setattr(place.panel, "_verify_paid_launch", lambda *a, **k: None)
    def mark(**kw):
        return place.w.window(place.panel.open_in(str(place.folder), "", kw.pop("person", None), **kw)["id"])["mark"]
    assert mark(uid=1) == "claude"
    assert mark(uid=2) == "openrouter" and mark(uid=1, guest=True) == "openrouter"     # не его чат — как было
    place.panel.lab.switch(False)
    assert mark(uid=1) == "openrouter"


def test_auto_offers_subscriptions_first(tmp_path):
    def pick(state, agy="PUBLIC", **status):
        def row(i):
            s = status.get(i, "available")
            return {"id": i, "title": i, "status": s, "usable": s in executors.USABLE, "why": "",
                    "policy": {"class": agy if i == "antigravity" else ""}}
        return executors.auto([row(i) for i in ("claude", "openrouter", "zai")], state,
                              [row(i) for i in ("codex", "antigravity")])
    st, x = {"fallback_chain": ["openrouter", "zai"]}, lab.Lab(tmp_path)
    assert pick(x.mine(st, True))["provider"] == "openrouter"                      # режим выключен
    x.switch(True)
    mine = x.mine(st, True)
    assert pick(mine)["chain"] == ["codex", "claude", "openrouter", "zai"] and pick(mine)["provider"] == "codex"
    assert pick(mine, codex="limit_exhausted")["provider"] == "claude"             # не Antigravity: учится на запросах
    assert pick(mine, codex="needs_auth", claude="unknown")["provider"] == "claude"          # «не проверено» — тоже она
    assert pick(mine, codex="needs_auth", claude="limit_exhausted")["provider"] == "openrouter"
    assert pick(mine, "CONFIDENTIAL", codex="needs_auth")["provider"] == "antigravity"       # «полный доступ» владельца
    assert pick(x.mine({}, True), codex="needs_auth")["provider"] == "claude"      # списка запасных нет
    assert x.mine(st, False) is st and st == {"fallback_chain": ["openrouter", "zai"]}       # чужой чат; список цел


def test_chat_stays_on_claude_after_sleep(place, pult, monkeypatch, tmp_path):
    """Разбудили или подняли после перезагрузки: чат Claude не уходит на платный OpenRouter."""
    w, data = own(place, pult), place.panel.cfg.data
    pult.set_state(claude_pinned=[])
    wake = {"sid": w["sid"], "path": w["path"], "profile": "claude", "focus": "", "by": ""}
    assert script_command(data, "claude", wake)[1] == "claude"
    assert script_command(data, "claude", {**wake, "by": "777"})[1] == "openrouter"
    place.panel.lab.switch(False)
    assert script_command(data, "claude", wake)[1] == "openrouter"


def test_telegram_is_down_but_the_phone_still_rings(place, monkeypatch):
    """Нет связи с Telegram — уведомление всё равно уходит на телефон и почту (CI 17.12: обрыв сети ронял переход)."""
    p, got = place.panel.pult, []
    def down(*a, **k):
        raise OSError("Connection reset by peer")
    monkeypatch.setattr(p, "send", down)
    monkeypatch.setattr(p, "channels", lambda *a, **k: {"telegram", "push", "email"})
    monkeypatch.setattr(p, "push_one", lambda uid, text: got.append("push"))
    monkeypatch.setattr(p, "mail_one", lambda uid, text: got.append("email"))
    p.broadcast("чат продолжает Codex")
    assert got == ["push", "email"]
    assert all("openrouter" not in x["cmd"] for x in place.w.opened)


# ---------- отозвали, выключили, включили ----------
def test_closed_model_stops_at_once_and_the_chat_stays(place):
    who = place.new()
    d = who.start("codex")[1]
    w = d["id"]
    place.panel.lab.put({"open": ["claude"]}, who.id)
    for path, body in (("/api/send", {"text": "привет"}), ("/api/send", {"text": "привет", "key": "Escape"}),
                       ("/api/command", {"cmd": "/compact"}), ("/api/revive", {}),
                       ("/api/restart", {"profile": "codex"}), ("/api/restart", {}), ("/api/select", {"n": 1}),
                       ("/api/key", {"key": "Enter"})):
        code, e = who.ask(path, {"w": w, **body})
        assert (code, e["code"], e["error"]) == (403, "model_closed", gate.CLOSED), (path, code, e)
    assert who.start("codex")[0] == 403
    assert who.ask("/api/key", {"w": w, "key": "Escape"})[1].get("code") != "model_closed"    # остановить ответ можно
    assert [s["id"] for s in who.ask("/api/sessions")[1]["sessions"]] == [w]      # чат на месте
    code, d = who.ask("/api/restart", {"w": w, "profile": "claude", "handoff": True})
    assert code == 200 and place.cmd().startswith("claude ")                      # и продолжается другой моделью


def test_antigravity_chat_does_not_vanish_when_closed(place):
    who = place.new()
    w = who.start("antigravity")[1]["id"]
    place.panel.lab.put({"open": ["claude"]}, who.id)
    assert [s["id"] for s in who.ask("/api/sessions")[1]["sessions"]] == [w]


def test_switch_off_and_on(place):
    who = place.new(open=["claude", "codex", "antigravity", "auto", "more", "tools"])
    w = who.start("codex")[1]["id"]
    place.panel.lab.switch(False, 1)
    assert who.ask("/api/send", {"w": w, "text": "x"})[0] == 403
    for agent in ("", "claude", "openrouter"):                                    # закрыто всё, и платное
        assert who.start(agent)[1]["error"] == gate.NOTHING
    assert who.ask("/api/executors")[1]["providers"] == []
    assert len(who.ask("/api/sessions")[1]["sessions"]) == 1
    place.panel.lab.switch(True, 1)
    assert who.start("codex")[0] == 200


def test_profile_off_expired_and_without_rights(place):
    for name, kw in (("А", {"off": True}), ("Б", {"until": int(time.time()) - 5}), ("В", {"open": []})):
        who = place.new(name, **kw)
        for agent in ("", "claude", "codex", "antigravity", "openrouter"):
            code, d = who.start(agent)
            assert code in (400, 403) and d["error"] == gate.NOTHING, (name, agent, d)
        reg = who.ask("/api/executors")[1]
        assert (reg["executors"], reg["providers"], reg["auto"]) == ([], [], None)
    assert not place.w.opened


def test_finished_chat_of_a_closed_model_opens_without_it(place, monkeypatch):
    who = place.new()
    sid = "019b2d1c-0000-7000-8000-000000000001"
    place.panel.focus.add_chat(who.link, sid)
    from gas_pult.panel.closed import Chat
    monkeypatch.setattr(place.panel, "closed_chat", lambda *a, **k: Chat(sid, [sid], [], harness="codex",
                                                                         path=str(place.folder)))
    monkeypatch.setattr(place.panel, "sid_owner", lambda *a, **k: None)
    place.panel.lab.put({"open": ["claude"]}, who.id)
    code, d = who.ask("/api/project/resume", {"id": place.project, "sid": sid})
    assert code == 200 and d["idle"] and place.cmd() == "true"                    # переписка видна, Codex не запущен


# ---------- профили не смешиваются ----------
def test_profiles_do_not_see_each_other(place):
    a, b = place.new("Мария"), place.new("Пётр")
    wa, wb = a.start("claude")[1], b.start("claude")[1]
    assert [s["id"] for s in a.ask("/api/sessions")[1]["sessions"]] == [wa["id"]]
    assert [s["id"] for s in b.ask("/api/sessions")[1]["sessions"]] == [wb["id"]]
    for path, body in (("/api/send", {"w": wb["id"], "text": "x"}), ("/api/restart", {"w": wb["id"], "profile": "x"}),
                       ("/api/project/resume", {"id": place.project, "sid": wb["sid"]})):
        assert a.ask(path, body)[0] == 403, path
    d = place.panel.focus._load()
    assert d[a.link]["sids"] == [wa["sid"]] and d[b.link]["sids"] == [wb["sid"]]
    place.panel.lab.put({"name": "Пётр Ильич"}, b.id)                             # имя сменили — чаты его
    again = place.panel.focus.new({"id": "", "path": "/p", "name": "Другое"}, 1, proj=place.project, profile=b.id)
    assert place.panel.focus._load()[again["id"]]["sids"] == [wb["sid"]]
    owner = place.panel.focus.new({"id": "", "path": "/p", "name": "Магазин"}, 1, proj=place.project)
    assert not place.panel.focus._load()[owner["id"]].get("sids")                 # обычная ссылка — чужого не получила


def test_agent_is_told_who_writes(place):
    who = place.new("Мария", role="руководитель склада")
    rec = place.panel.lab.rights(place.panel.focus._load()[who.link])
    note = place.panel.focus.mark_guest("@1", rec, "привет")
    assert note.startswith("[Пульт: пишет «Мария, руководитель склада» — это его чат и папка")
    assert "не владелец" not in note and "почта" in note and "тест" not in note.casefold()
    assert focus.guest_unmark(note) == "привет"                                   # в ленте пометки нет
    plain = place.panel.focus.mark_guest("@1", {"name": "Мария"}, "привет")       # обычная ссылка — как раньше
    assert plain.startswith("[Пульт: пишет человек по ссылке «Мария», не владелец пульта.")


def test_repositories_and_tasks_of_the_owner_are_closed(place, monkeypatch):
    """Профиль не видит репозитории GitHub владельца и не подключает их к своему чату; задачи из него не ставятся."""
    from gas_pult import repos
    monkeypatch.setattr(repos, "owner_list", lambda: [{"full": "acme/secret", "private": True, "about": ""}])
    monkeypatch.setattr(repos, "owner_fetch", lambda *a: pytest.fail("клон репозитория владельца"))
    who = place.new()
    w = who.start("claude")[1]["id"]
    assert who.ask("/api/meta")[1]["focus"]["repos"] is False
    for path, body in ((f"/api/repos?w=%40{w[1:]}", None), ("/api/repos/add", {"w": w, "repo": "acme/secret"})):
        code, d = who.ask(path, body)
        assert code == 400 and "acme" not in json.dumps(d), (path, d)
    assert "task add" not in who.ask("/api/starter", {"id": "day-plan", "w": w})[1]["prompt"]


def test_windows_of_the_owner_do_not_become_visible(place):
    who = place.new()
    place.panel.open_in(str(place.folder), "claude", None, 1)                     # владелец открыл чат в той же папке
    assert who.ask("/api/sessions")[1]["sessions"] == [] and "--strict-mcp-config" not in place.cmd()


# ---------- управляет только владелец ----------
def test_owner_screen(place, monkeypatch):
    tok, url = place.owner, place.url
    code, e = call(url, "/api/lab/profile", {"name": "Мария"}, tok)
    assert code == 403 and e["confirm"] == "code" and place.panel.lab.profiles() == []     # свежий вход — код
    monkeypatch.setattr(place.panel.auth, "needs_confirm", lambda tok, fresh=None: False)
    d = call(url, "/api/lab", tok=tok)[1]
    assert d["allowed"] and d["on"] and [x["id"] for x in d["what"]] == ALL and d["profiles"] == []
    code, d = call(url, "/api/lab/profile", {"name": "Мария", "role": "сотрудник"}, tok)
    me = d["profiles"][0]
    assert code == 200 and d["id"] == me["id"] and me["live"] and me["links"] == []
    code, x = call(url, "/api/lab/link", {"id": me["id"], "proj": place.project, "base": url}, tok)
    assert code == 200 and x["url"].startswith(url + "/#focus=") and x["max"] == lab.DEVICES and x["forever"]
    got = call(url, "/api/lab", tok=tok)[1]["profiles"][0]["links"]
    assert [(y["proj"], y["devices"], y["max"]) for y in got] == [(place.project, 0, lab.DEVICES)]
    assert x["url"].split("=")[1] not in json.dumps(call(url, "/api/lab", tok=tok)[1])     # токен — один раз
    assert call(url, "/api/lab", {"on": False}, tok)[1]["on"] is False
    assert call(url, "/api/lab", {"on": "да"}, tok)[0] == 400
    assert call(url, "/api/lab/link", {"id": "нет", "base": url}, tok)[0] == 404


def test_link_opens_as_the_profile_even_for_the_owner(place):
    """В браузере, где владелец вошёл в пульт, ссылка профиля открывает чат профиля, а не панель владельца; согласие с
    политикой у самого владельца не спрашиваем. Обычная ссылка — как была."""
    def open_link(**kw):
        f = place.panel.focus.new({"id": "", "path": str(place.folder), "name": "Магазин"}, 1, proj=place.project, **kw)
        return call(place.url, "/api/focus/open", {"token": f["token"]}, place.owner)
    me = place.panel.lab.put({"name": "Мария"})
    code, d = open_link(profile=me["id"], limit=lab.DEVICES)
    assert code == 200 and d["ok"] and "owner_here" not in d and d["id"], d
    assert open_link()[1].get("owner_here") is True


def test_own_project_for_a_profile(place, monkeypatch):
    made = []
    monkeypatch.setattr(place.panel.auth, "needs_confirm", lambda tok, fresh=None: False)
    monkeypatch.setattr(place.panel, "project_new", lambda name, folder="", **k: made.append((name, folder)) or {
        "id": place.project})
    me = place.panel.lab.put({"name": "Мария"})
    code, x = call(place.url, "/api/lab/link", {"id": me["id"], "base": place.url}, place.owner)
    assert code == 200 and made == [("Мария", "test-mariya")], (x, made)
    assert call(place.url, "/api/lab/link", {"id": me["id"], "base": "плохой"}, place.owner)[0] == 400
    assert len(made) == 1                                                         # папку зря не создали


def test_nobody_else_manages_it(place):
    who = place.new()
    for path in access.LAB:
        assert path in access.OWNER_ONLY and path in access.CONFIRM
        assert not any(path in x for g in (access.V1_GET, access.V1_POST) for x in g.values())
        assert who.ask(path, {"on": True, "name": "x"})[0] == 403                 # по самой ссылке профиля
        for uid in (2, 3):
            assert call(place.url, path, {"on": True}, place.panel.auth.issue(uid))[0] == 403
    assert who.ask("/api/lab")[0] == 403


def test_ordinary_links_and_members_are_as_before(place):
    link = place.panel.focus.new({"id": "", "path": str(place.folder), "name": "Анна"}, 1, proj=place.project)
    ck = place.panel.focus.open(link["token"], "", "Тест")[0]
    for agent, code in (("codex", 403), ("antigravity", 403), ("claude", 200), ("openrouter", 200)):
        assert ask(place.url, ck, "/api/project/session", {"id": place.project, "profile": agent})[0] == code, agent
    assert "--strict-mcp-config" not in place.cmd()
    rec = place.panel.focus._load()[link["id"]]
    assert place.panel.lab.rights(rec) is rec and focus.Focus.limit_of(rec) == focus.FOCUS_MAX
    assert not rec.get("forever")


# ---------- группа ----------
def test_accounts_of_the_owner_in_groups(tmp_path):
    x = lab.Lab(tmp_path)
    x.put({"name": "Мария", "tg": [101], "open": ["claude", "groups"]})
    x.put({"name": "Пётр", "tg": [102], "open": ["claude"]})
    x.put({"name": "Анна", "tg": [103], "open": ["groups", "more"]})
    assert x.by_account(101) is None                                              # режим выключен
    x.switch(True, 1)
    assert x.by_account(101)["open"] == ["claude", "groups"]
    assert x.by_account(102) is None and x.by_account(103) is None and x.by_account(999) is None


# ---------- запуск ----------
def test_chat_mark_survives_owner_edits_and_copies(tmp_path):
    f, sid = tmp_path / "chat-mcp.json", "s1"
    assert chatmcp.seal(f, sid, True) == [chatmcp.GUEST]
    chatmcp.put(f, sid, ["Linear"])                                             # владелец убрал интеграцию в чате
    assert chatmcp.get(f, sid) == [chatmcp.GUEST, "Linear"] and chatmcp.shown(chatmcp.get(f, sid)) == ["Linear"]
    chatmcp.put(f, sid, [])
    assert chatmcp.get(f, sid) == [chatmcp.GUEST]
    assert chatmcp.seal(f, sid, False) == [chatmcp.NONE]
    assert "claude-mcp-none.json" in chatmcp.flags(chatmcp.get(f, sid))
    assert chatmcp.flags(["Linear"]) == " --disallowedTools mcp__Linear"          # обычный чат — как раньше


def test_command_line(tmp_path, monkeypatch, capsys):
    from gas_pult import cli
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GAS_PULT_TOKEN", "1:x")
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "config.toml").write_text("owners = [1]\n")
    cli.main(["lab"])
    assert "выключен" in capsys.readouterr().out
    cli.main(["lab", "on"])
    lab.Lab(tmp_path / "data").put({"name": "Мария", "role": "сотрудник", "open": ["claude"]})
    cli.main(["lab", "status"])
    assert capsys.readouterr().out.splitlines()[-2:] == ["Режим владельца включён", "· Мария (сотрудник): Claude"]
    cli.main(["lab", "off"])
    assert lab.Lab(tmp_path / "data").on() is False
    (tmp_path / "cfg" / "config.toml").write_text("owners = [1]\nowner_lab_mode = false\n")
    with pytest.raises(SystemExit, match="owner_lab_mode"):
        cli.main(["lab", "on"])


def test_uses_are_known_paths():
    assert access.LAB_USES <= access.FOCUS_POST
