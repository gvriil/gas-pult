"""Чат — это номер, а не файл поставщика (chatlist.py, panel/closed.py; стенд 17.12): он в «Завершённых», какая бы
модель его ни вела и цел ли журнал; «Продолжить» поднимает ту же модель. Журналы синтетические, окна — подделки."""

import itertools
import json
import os
import time
from urllib.parse import quote

import pytest
from test_conversation import bot, u, user
from test_project_chats import Wins, call
from test_project_chats import server as server

from gas_pult import chatlist, conversation, models, projects, providers, transcripts

KIMI = "moonshotai/kimi-k2.7-code"


@pytest.fixture
def place(server, monkeypatch):
    """Панель с проектом и чистая папка журналов: ``put(id, записи…)`` — журнал этого проекта."""
    p, base, wins, pid, shop = server
    tok, folder = p.auth.issue(1), transcripts.project_dir(str(shop))
    for f in folder.glob("*.jsonl"):
        f.unlink()
    wins.wins.clear()

    def put(sid, *rows):
        (folder / f"{sid}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                                             encoding="utf-8")
        return folder / f"{sid}.jsonl"

    class Place:
        panel, shop_, project, api = p, shop, pid, staticmethod(lambda path, body=None: call(base, path, body, tok))

        def chats(self, q=""):
            got = self.api(f"/api/project/sessions?id={pid}" + (f"&q={quote(q)}" if q else ""))[1]["chats"]
            return [c for c in got if c["mine"]]         # в папке есть и чат участника

        def w(self, sid, **kw):
            return {"id": "@1", "sid": sid, "path": str(shop), "harness": "claude", "profile": "claude", **kw}
    x = Place()
    x.put, x.wins = put, wins
    return x


def switched(place, old, new, why="provider"):
    """Чат продолжился в новой сессии — как после смены модели (continuation.GoOn)."""
    c = place.panel.carry
    c.write(c._fresh(old, why).__class__(new, old, why, c.file(new)), place.panel.projects.read(), place.w(old),
            profile="openrouter", model=KIMI)
    place.panel.projects.supersede(old, new, place.project)
    c.lead(new, "openrouter", KIMI)


def test_switched_and_closed_without_a_word_stays_in_the_list(place):
    """У новой сессии журнала ещё нет, прежняя помечена заменённой: чат исчезал из «Завершённых»."""
    a, b = u(), u()
    place.put(a, user("Считаем смету на кухню"), bot("итог 120 000"))
    switched(place, a, b)
    got = place.chats()
    assert [(c["sid"], c["chat_id"], c["title"], c["msgs"]) for c in got] == [(b, a, "Считаем смету на кухню", 1)]
    st, h = place.api(f"/api/project/history?id={place.project}&sid={b}")
    assert st == 200 and [x["text"] for x in h["items"] if x.get("note") != "switch"] == ["Считаем смету на кухню",
                                                                                          "итог 120 000"]
    assert place.api(f"/api/project/history?id={place.project}&sid={a}")[1]["sid"] == b     # по id прежней — тот же чат
    place.put(b, user("дальше"), bot("хорошо", KIMI))
    assert [(c["sid"], c["title"]) for c in place.chats()] == [(b, "Считаем смету на кухню")]    # имя — не «дальше»


def test_chat_without_any_journal_is_listed_found_and_continued(place, monkeypatch):
    """Журнал стёр сам поставщик: чат в списке, находится поиском и продолжается новой сессией с контекстом."""
    sid = u()
    f = place.put(sid, user("Приёмка товара с восьми утра"), bot("записал: ворота номер 3"))
    place.panel.talks.history(place.panel.projects.read(), place.w(sid))
    f.unlink()
    assert [(c["sid"], c["title"]) for c in place.chats()] == [(sid, "Приёмка товара с восьми утра")]
    assert [c["sid"] for c in place.chats("ворота")] == [sid] and not place.chats("самолёт")
    st, d = place.api("/api/project/resume", {"id": place.project, "sid": sid})
    cmd = place.wins.opened[-1]["cmd"]
    assert st == 200 and "--resume" not in cmd and "--append-system-prompt-file" in cmd and d["sid"] != sid
    assert "ворота номер 3" in (place.panel.cfg.data / "contexts" / f"{d['sid']}.md").read_text(encoding="utf-8")


def test_not_every_session_is_a_chat_of_this_project(place, tmp_path):
    """Из своей истории в список идёт только пропавшее: запуск ``claude -p``, чужой проект и чужая папка — нет."""
    p, d = place.panel, place.panel.projects.read()
    batch, other, mine = u(), u(), u()
    f = place.put(batch, {"type": "user", "entrypoint": "sdk-cli", "timestamp": "2026-12-16T10:00:00Z",
                          "message": {"role": "user", "content": "ночной разбор почты"}}, bot("ок"))
    p.talks.history(d, place.w(batch))
    assert f.exists() and not place.chats()
    p.talks.store.link(other, [conversation.Ref(other, path="/work/elsewhere")])
    p.talks.store.sync_items(1, [{"role": "user", "text": "в другой папке", "ts": ""}])
    p.talks.store.link(mine, [conversation.Ref(mine, path=str(place.shop_), home=str(tmp_path / "чужая"))])
    assert not place.chats()


@pytest.mark.parametrize("lead,keys,want", [
    (("openrouter", KIMI), ["openrouter"], f"--model {KIMI}"),          # ту же модель, что вела чат
    (("openrouter", KIMI), [], "claude --resume"),                      # ключ убрали — обычный порядок
    (None, ["openrouter"], f"--model {KIMI}"),                          # старый чат: кто ответил последним
])
def test_continue_brings_the_same_model(place, monkeypatch, lead, keys, want):
    for k in keys:
        providers.save_key(k, "sk-or-test-key-987654")
    real = models.command
    monkeypatch.setattr(models, "command", lambda base, prof, st, **kw: f"claude <{prof}>" if prof == "openrouter" else
                        real(base, prof, st, **kw))
    place.panel.people.set_country(1, chosen="NL")
    sid = u()
    place.put(sid, {"type": "session-owner", "accountUuid": "ANTHROPIC_AUTH_TOKEN"}, user("привет"), bot("да", KIMI))
    if lead:
        place.panel.carry.lead(sid, *lead)
    st, d = place.api("/api/project/resume", {"id": place.project, "sid": sid})
    cmd = place.wins.opened[-1]["cmd"]
    assert st == 200 and (want in cmd or (not keys and "--append-system-prompt-file" in cmd)), (d, cmd)
    assert (KIMI in cmd) is bool(keys)


def test_delete_and_restore_without_a_journal(place):
    """Удалить чат без журнала: запись в корзине, «Вернуть» — снова в списке, через 30 дней — стёрт и у нас."""
    a, b = u(), u()
    place.put(a, user("Считаем смету на кухню"), bot("итог"))
    switched(place, a, b)
    st, d = place.api("/api/chat/delete", {"id": place.project, "sid": b})
    assert st == 200 and d["trash"]["sid"] == b and not place.chats()
    trash = place.api("/api/chat/trash")[1]
    assert [x["title"] for x in trash["trash"]] == ["Считаем смету на кухню"] and not trash["hidden"]
    assert place.api("/api/chat/restore", {"id": d["trash"]["id"]})[0] == 200
    assert [c["sid"] for c in place.chats()] == [b]
    transcripts.current("", None, a).unlink()                            # и журнала прежней сессии больше нет
    st, d = place.api("/api/chat/delete", {"id": place.project, "sid": b})
    assert st == 200 and not place.chats() and place.panel.talks.known([a])
    place.api("/api/chat/restore", {"id": d["trash"]["id"]})
    assert [c["title"] for c in place.chats()] == ["Считаем смету на кухню"]
    place.api("/api/chat/delete", {"id": place.project, "sid": b})
    assert len(place.panel.purge_trash(now=time.time() + 40 * 86400)) == 1 and not place.panel.talks.known([a, b])


def test_moved_chat_is_listed_once(place, tmp_path):
    """Чат перенесли в другой проект: журналы прежних сессий остались здесь, но чат — уже там."""
    a, b = u(), u()
    place.put(a, user("Считаем смету"), bot("итог"))
    other = tmp_path / "other"
    other.mkdir()
    pid = place.panel.projects.create(str(other), "Другой")
    switched(place, a, b)
    place.panel.projects.set_chat(b, pid)
    assert not place.chats()


def test_title_survives_the_switch_in_an_open_window(place):
    a, b = u(), u()
    f = place.put(a, user("Считаем смету на кухню"), bot("итог"))
    place.panel.talks.history(place.panel.projects.read(), place.w(a))
    switched(place, a, b)
    title = lambda: place.panel.chat_title(place.panel.projects.read(), str(place.shop_), None, b)      # noqa: E731
    assert title() == "Считаем смету на кухню"
    place.put(b, user("продолжай"), bot("да", KIMI))
    assert title() == "Считаем смету на кухню"
    f.unlink()
    assert title() == "Считаем смету на кухню"                           # журнала первой сессии нет — помнит база
    place.put(b, user("продолжай"), bot("да", KIMI), {"type": "ai-title", "aiTitle": "Смета кухни"})
    assert title() == "Смета кухни"


def test_base_unavailable_keeps_the_list(place, monkeypatch, capsys):
    import sqlite3
    sid = u()
    place.put(sid, user("Считаем смету на кухню"), bot("итог"))

    def broken(*a):
        raise sqlite3.DatabaseError("file is not a database")
    monkeypatch.setattr(place.panel.talks.store, "index", broken)
    assert [c["sid"] for c in place.chats()] == [sid] and "список чатов" in capsys.readouterr().err
    assert chatlist.index({}, place.panel.talks.store) == {} and isinstance(place.wins, Wins) and os.path.isdir(
        projects.untilde(str(place.shop_), ""))


def test_window_did_not_open_after_the_old_one_was_closed(place, monkeypatch):
    """Прежнее окно закрыто, а новое не открылось (память, tmux): человеку — где чат и что он набирал."""
    sid = u()
    place.put(sid, user("Считаем смету на кухню"), bot("итог"))
    place.wins.wins.append({**place.w(sid), "name": "shop", "cmd": "claude", "mark": "claude", "by": "",
                            "channel": False})
    pult = place.panel.pult
    monkeypatch.setattr(pult, "unsent_draft", lambda w: "и ещё плитку")
    monkeypatch.setattr(pult, "turn_running", lambda w: False)
    monkeypatch.setattr(pult, "leave", lambda w, force=False: place.wins.wins.clear() or "closed")

    def no_room(*a, **kw):
        raise RuntimeError("create window failed: fork failed")
    monkeypatch.setattr(place.wins, "new_window", no_room)
    st, d = place.api("/api/restart", {"w": "@1", "profile": "claude"})
    assert st == 400 and "Переписка цела" in d["error"] and "и ещё плитку" in d["error"]
    assert [c["sid"] for c in place.chats()] == [sid]


def test_chat_with_many_switches_stays_one(tmp_path):
    """После 32-й смены модели чат распадался на два."""
    st, ids = projects.Store(tmp_path / "projects.json", str(tmp_path)), [f"s{i}" for i in range(60)]
    for a, b in itertools.pairwise(ids):
        st.supersede(a, b)
    d = st.read()
    assert {projects.canonical_sid(d, s) for s in ids} == {"s59"} and projects.chain(d, "s7") == ids
    d["sessions"]["s59"]["replaced_by"] = "s0"                           # испорченная запись — не зацикливаемся
    assert projects.canonical_sid(d, "s5")
    # связь ведёт в чужой чат — по ней не идём: гость с доступом к одному увидел бы другой
    d = {"sessions": {"a": {"chat_id": "X", "replaced_by": "b"}, "b": {"chat_id": "Y"}}}
    assert projects.canonical_sid(d, "a") == "a" and projects.chain(d, "b") == ["b"]


def test_switched_then_moved_chat_is_in_the_new_project(place, tmp_path):
    """Сменили модель, сразу перенесли чат в другой проект и закрыли: у новой сессии журнала ещё нет, старый лежит в
    прежнем проекте. Чат пропадал из обоих списков."""
    p, a, b = place.panel, u(), u()
    place.put(a, user("Считаем смету на кухню"), bot("итог 120 000"))
    switched(place, a, b)
    other = tmp_path / "home/projects/sklad"
    other.mkdir(parents=True)
    d = p.projects.sync([str(other)], [])
    q = projects.pid_of(os.path.realpath(other))
    assert q in d["projects"]
    p.projects.set_chat(b, q)
    p._proj = (0.0, {})
    assert not place.chats()
    got = place.api(f"/api/project/sessions?id={q}")[1]["chats"]
    assert [(c["sid"], c["chat_id"], c["title"]) for c in got] == [(b, a, "Считаем смету на кухню")]


@pytest.mark.parametrize("own,who", [(True, "openrouter"), (False, "zai")])
def test_own_choice_in_a_chat_beats_the_project(place, monkeypatch, own, who):
    """Агент в окне остановился сам — поднимаем. Модель выбирал человек в этом чате — она и отвечает; нет — поставщик
    проекта (решение 14.12: метку окна могла поставить цепочка запасных)."""
    monkeypatch.setattr(models, "command", lambda base, prof, st, **kw: f"claude <{prof}>")
    raised = []
    monkeypatch.setattr(place.wins, "respawn", lambda wid, path, cmd, mark="", sid=None: raised.append((mark, cmd)),
                        raising=False)
    p, sid = place.panel, u()
    p.people.set_country(1, chosen="NL")
    place.put(sid, {"type": "session-owner", "accountUuid": "ANTHROPIC_AUTH_TOKEN"}, user("привет"), bot("да", KIMI))
    place.wins.wins.append({**place.w(sid), "name": "shop", "cmd": "bash", "mark": "openrouter", "by": "",
                            "channel": False, "stopped": True, "harness": "", "profile": ""})
    p._proj = (0.0, {})
    d = p.project_data()                                                 # проект заведён по папке окна
    d["projects"][place.project]["profile"] = "zai"
    p.projects.write(d)
    p.carry.lead(sid, "openrouter", KIMI, own=own)
    p._proj = (0.0, {})
    assert place.api("/api/revive", {"w": "@1"})[0] == 200
    assert raised[0][0] == who and (KIMI in raised[0][1]) is own
    assert projects.lead_of(p.projects.read(), sid)["profile"] == who


def test_human_choice_is_remembered_automatic_switch_is_not(tmp_path):
    st = projects.Store(tmp_path / "projects.json", str(tmp_path))
    st.set_lead("a", "openrouter", KIMI, "", True)
    st.set_lead("a", "openrouter", KIMI)                                 # подняли после сна — выбор тот же
    assert projects.lead_of(st.read(), "a") == {"profile": "openrouter", "model": KIMI, "own": True}
    st.set_lead("a", "zai")                                              # запасной поставщик — это не выбор человека
    assert projects.lead_of(st.read(), "a") == {"profile": "zai"}


def test_send_to_a_number_from_before_the_restart_is_refused(place):
    """Страница дослала сообщение после перезагрузки сервера: номер окна тот же, чат другой. Не вставляем — страница
    найдёт окно своего чата и повторит."""
    p, sid = place.panel, u()
    place.put(sid, user("Привет"), bot("да"))
    place.wins.wins.append({**place.w(sid), "name": "shop", "cmd": "claude", "mark": "claude", "by": "",
                            "channel": False, "tm": "200"})
    sent = []
    p.send = lambda w, text, mid="": sent.append(text) or False
    st, d = place.api("/api/send", {"w": "@1", "text": "чужое", "tm": "100"})
    assert st == 404 and "окна уже нет" in d["error"] and not sent
    assert place.api("/api/send", {"w": "@1", "text": "своё", "tm": "200"})[0] == 200 and sent == ["своё"]
    row = place.api("/api/sessions")[1]["sessions"][0]
    assert row["tm"] == "200" and row["chat"] == sid


def test_trash_does_not_erase_a_chat_that_is_being_opened(place):
    """Срок корзины вышел ровно тогда, когда чат продолжают (или его вернули): история остаётся."""
    p, sid = place.panel, u()
    f = place.put(sid, user("Считаем смету"), bot("итог"))
    p.talks.history(p.projects.read(), place.w(sid))
    f.unlink()
    p.projects.set_chat(sid, place.project, hidden=True)
    gone = [f"1797000000__{sid}"]
    with p.pult.switching({"sid": sid}):
        p.forget_purged(gone)
    assert p.talks.known([sid])
    assert place.api("/api/project/resume", {"id": place.project, "sid": sid})[0] == 200    # продолжили — он нужен
    place.wins.wins.clear()
    p.forget_purged(gone)
    assert p.talks.known([sid])


@pytest.mark.parametrize("mates,want", [(0, " --continue"), (1, "--resume ")])
def test_space_window_is_raised_with_its_own_talk(place, monkeypatch, mates, want):
    """Пространство: в папке два чата — поднимаем свой, а не «последний разговор папки»."""
    from gas_pult import tenants
    monkeypatch.setattr(tenants, "load", lambda slug, *a: {"slug": slug})
    monkeypatch.setattr(tenants, "command", lambda t, *a, **kw: "claude")
    raised, sid = [], u()
    monkeypatch.setattr(place.wins, "respawn", lambda wid, path, cmd, mark="", sid=None: raised.append(cmd),
                        raising=False)
    w = {"id": "@1", "sid": sid, "path": "/srv/alpha/shop", "space": "alpha", "mark": "claude", "stopped": True}
    place.wins.wins += [w] + [{**w, "id": "@2", "sid": u()}] * mates
    place.panel._revive(w, uid=1)
    assert want in raised[0] and (sid in raised[0]) is bool(mates)
