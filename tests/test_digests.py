"""Фоновый разбор (workspace/worker.py, digests.py): черновики со ссылками, решает человек, чужое не видно."""

import ast
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import access, digests, mytasks, tasks, transcripts, workspace
from gas_pult.workspace import drafts, promises, sources, store, worker

SRC = str(Path(workspace.__file__).resolve().parents[2])
NOW = time.mktime((2026, 12, 29, 12, 0, 0, 0, 0, -1))          # вторник


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ts))


def line(kind, text, ts, uid, **kw):
    return json.dumps({"type": kind, "uuid": uid, "timestamp": iso(ts), "entrypoint": "cli",
                       "message": {"role": kind, "content": text}, **kw}, ensure_ascii=False) + "\n"


def chat(root, name, rows, age=3600, project="-home-shop", now=NOW):
    f = root / project / f"{name}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "a", encoding="utf-8") as out:
        for n, (kind, text) in enumerate(rows):
            out.write(line(kind, text, now - age + n, f"{name}-{f.stat().st_size}-{n}"))
    os.utime(f, (now - age, now - age))
    return f


@pytest.fixture
def ws(tmp_path):
    with store.Store(tmp_path / "mem", "tenant_a", clock=lambda: NOW) as s:
        yield SimpleNamespace(s=s, chats=tmp_path / "projects", files=tmp_path / "files", tmp=tmp_path)


def go(w, tasks=(), **kw):
    return worker.run(w.s, w.chats, [w.files], None if tasks is None else list(tasks), **kw)


TALK = [("user", "Собери остатки по складу"), ("assistant", "Собираю"),
        ("user", "Хорошо. Я пришлю смету завтра. Сделаете таблицу?"), ("assistant", "Готово: 214 позиций")]


def test_chat_summary_and_promise_with_sources(ws):
    chat(ws.chats, "c1", TALK)
    r = go(ws)
    assert (r["chats"], r["promises"]) == (1, 1)
    by = {d["kind"]: d for d in drafts.listing(ws.s)}
    c, p = by["chat"], by["promise"]
    assert c["title"] == "Собери остатки по складу" and c["said"] == 2 and c["state"] == "draft"
    assert [x["label"] for x in c["items"]] == ["asked", "asked", "ended"]
    assert c["items"][-1]["text"] == "Готово: 214 позиций"
    assert p["title"] == "Я пришлю смету завтра." and p["due"] == "2026-12-30" and p["tasks_checked"]
    journal = (ws.chats / "-home-shop/c1.jsonl").read_text(encoding="utf-8")
    for d in (c, p):                                              # у каждого пункта — дословный фрагмент и адрес
        for x in d["items"]:
            assert x["ref"]["chat"] == "c1" and x["ref"]["quote"] in journal and x["ref"]["message"] in journal


def test_talking_chat_waits_and_repeat_adds_nothing(ws):
    chat(ws.chats, "c1", TALK, age=60)
    assert go(ws)["waiting"] == 1 and not drafts.listing(ws.s)
    chat(ws.chats, "c2", TALK)
    go(ws)
    n = len(drafts.listing(ws.s))
    r = go(ws)
    assert n == 2 and (r["chats"], r["promises"]) == (0, 0) and len(drafts.listing(ws.s)) == n


def test_human_decision_is_final(ws):
    """Решённое не меняется и не предлагается снова; продолжение чата — новый итог только о новом."""
    chat(ws.chats, "c1", TALK)
    go(ws)
    for d in drafts.listing(ws.s):
        drafts.act(ws.s, d["id"], "dismiss")
    chat(ws.chats, "c1", [("user", "Добавь поставщика"), ("user", "Я пришлю смету завтра."),
                          ("assistant", "Добавил")], age=1800)
    go(ws)
    new = drafts.listing(ws.s)
    assert [d["kind"] for d in new] == ["chat"] and new[0]["title"] == "Добавь поставщика"
    assert len(drafts.listing(ws.s, "dismissed")) == 2
    drafts.act(ws.s, drafts.listing(ws.s, "dismissed")[0]["id"], "restore")
    assert len(drafts.listing(ws.s)) == 2


def test_unreviewed_summary_is_extended(ws):
    chat(ws.chats, "c1", TALK)
    go(ws)
    chat(ws.chats, "c1", [("user", "Добавь поставщика"), ("assistant", "Добавил")], age=1800)
    go(ws)
    c = [d for d in drafts.listing(ws.s) if d["kind"] == "chat"]
    assert len(c) == 1 and c[0]["said"] == 3 and c[0]["items"][-1]["text"] == "Добавил"


def test_task_exists_or_unknown(ws):
    chat(ws.chats, "c1", TALK)
    assert go(ws, [{"id": "t1", "title": "Прислать смету клиенту", "state": "todo"},
                   {"id": "t2", "title": "Купить витрины"}])["promises"] == 1      # одно общее слово — ещё не та задача
    ws.s.con.executescript("DELETE FROM draft; DELETE FROM seen;")
    chat(ws.chats, "c2", [("user", "Я пришлю смету на витрины завтра")])
    r = go(ws, [{"id": "t1", "title": "Смета на витрины", "state": "todo"}])
    assert not [d for d in drafts.listing(ws.s) if d["kind"] == "promise" and "витрины" in d["title"]] and r["chats"]
    ws.s.con.executescript("DELETE FROM draft; DELETE FROM seen;")
    go(ws, None)
    assert not any(d["tasks_checked"] for d in drafts.listing(ws.s) if d["kind"] == "promise")


def test_notes_and_transcripts(ws):
    ws.files.mkdir()
    f = ws.files / "созвон.txt"
    f.write_text("Иван: Я позвоню Сергею в понедельник.\nАнна: Если успею, отправлю сегодня.\n"
                 "Иван: Анна, подготовьте договор до 5 января.\n- [ ] Заказать пропуск\nИтоги обсудили.\n",
                 encoding="utf-8")
    os.utime(f, (NOW - 60, NOW - 60))
    go(ws)
    got = {d["title"]: d for d in drafts.listing(ws.s)}
    assert set(got) == {"Я позвоню Сергею в понедельник.", "Анна, подготовьте договор до 5 января.",
                        "Заказать пропуск"}
    call = got["Я позвоню Сергею в понедельник."]
    assert call["who"] == "Иван" and call["due"] == "2027-01-04"
    assert call["items"][0]["ref"]["file"] == "files/созвон.txt" and call["items"][0]["ref"]["line"] == 1
    assert got["Анна, подготовьте договор до 5 января."]["who"] == "Анна"


@pytest.mark.parametrize("text, want", [
    ("Мы передаём вам отчёт каждый месяц", 0), ("Не отправлю это сегодня", 0), ("Давай сделаем таблицу завтра", 0),
    ("Пришлёте завтра?", 0), ("Подготовим договор к 12.01", 1), ("Надо бы отдохнуть", 0),
    ("Надо оплатить счёт до 31.12", 1), ("I'll send the invoice tomorrow", 1)])
def test_promise_rules(text, want):
    assert len(promises.find(text, NOW)) == want


def test_agent_chat_requests_are_not_promises():
    assert not promises.find("Надо проверить склад до пятницы. Проверим сегодня", NOW, orders=False)


def test_weekly_report_once(ws):
    chat(ws.chats, "c1", TALK, age=3 * 86400)                       # суббота прошлой недели
    r = go(ws, [{"id": "t1", "title": "Оплатить аренду", "due": "2026-12-20", "state": "todo"}])
    assert r["report"] == 1 and go(ws)["report"] == 0
    rep = next(d for d in drafts.listing(ws.s) if d["kind"] == "report")
    assert rep["key"] == "report:2026-W52" and "21.12–27.12.2026" in rep["title"]
    assert [x["label"] for x in rep["items"]] == ["done", "promise", "overdue"]
    assert rep["items"][0]["ref"]["chat"] == "c1" and rep["items"][2]["ref"] == {"task": "t1"}


def test_partial_pass_has_no_report(ws):
    for i in range(3):
        chat(ws.chats, f"c{i}", TALK, age=3 * 86400 + i)
    r = go(ws, budget=0)
    assert r["left"] == 2 and r["report"] == 0 and go(ws)["report"] == 1


def test_sources_unchanged_and_secrets_masked(ws):
    key = "sk-ant-api03-" + "a1B2" * 20
    ws.files.mkdir()
    (ws.files / "з.md").write_text("- [ ] Проверить доступ\n", encoding="utf-8")
    chat(ws.chats, "c1", [*TALK, ("user", f"Вот ключ {key}, я введу его завтра")])
    files = [p for d in (ws.chats, ws.files) for p in d.rglob("*") if p.is_file()]
    before = [(hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in files]
    go(ws)
    assert before == [(hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in files]
    raw = b"".join(p.read_bytes() for p in (ws.tmp / "mem").iterdir())
    assert key.encode() not in raw
    log = (ws.tmp / "mem" / store.LOG).read_text(encoding="utf-8")
    assert "digest" in log and "смет" not in log                    # журнал — без содержимого


def test_worker_cannot_send_or_write_files():
    """Правило владельца: только черновики. В модулях разбора нет ни сети, ни запуска программ, ни записи файлов."""
    allowed = {"__future__", "hashlib", "json", "re", "secrets", "time", "datetime", "pathlib", "gas_pult",
               "gas_pult.workspace"}
    for name in ("worker", "sources", "promises", "drafts"):
        tree = ast.parse((Path(workspace.__file__).parent / f"{name}.py").read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                assert {a.name for a in n.names} <= allowed, name
            if isinstance(n, ast.ImportFrom):
                assert n.module in allowed, (name, n.module)
                if n.module == "gas_pult":
                    assert {a.name for a in n.names} <= {"secrets_guard"}
            if isinstance(n, ast.Call):
                f = getattr(n.func, "attr", getattr(n.func, "id", ""))
                assert f not in {"write_text", "write_bytes", "unlink", "rename", "replace_file", "mkdir"}, (name, f)
                if f == "open":
                    assert ast.literal_eval(n.args[1]) == "rb"


def test_reader_agrees_with_feed():
    """Копия правила «слова человека» совпадает с лентой чата."""
    for text in ("Привет", "<pasted_content id=1>x</pasted_content>", "<system-reminder>x", "<task-notification>x",
                 "<bash-input>ls</bash-input>", "<local-command-stdout>", "  "):
        e = {"type": "user", "uuid": "u", "message": {"content": text}}
        assert bool(sources.message(e)) == transcripts.is_real_prompt(e), text
    for extra in ({"isMeta": True}, {"isCompactSummary": True}):
        e = {"type": "user", "uuid": "u", "message": {"content": "Привет"}, **extra}
        assert sources.message(e) is None and not transcripts.is_real_prompt(e)
    assert sources.words_of({"text": "Смотри <pasted_content id=1>я пришлю</pasted_content id=1>"}) == "Смотри"


def test_letters_from_other_windows_are_not_human_words(ws):
    for text in ("[gas-pult-pr → штаб] Принято, проверю сам", "[gas-pult-pr] T1: я проверю",
                 "[диспетчер штаба] T2: сделаю", "Штаб → окно: я пришлю", "Штаб (автоматически): сделаю",
                 "Архитектура 23.12 (штаб, ежедневно): сделаю"):
        assert sources.words_of({"text": text}) == "", text
    assert sources.words_of({"text": "[Пульт: пишет человек по ссылке «Анна»] Я пришлю акт"}) == "Я пришлю акт"
    assert sources.words_of({"text": "[Image #1] Я пришлю акт"}).endswith("Я пришлю акт")
    chat(ws.chats, "c1", [("user", "[окно → штаб] Я пришлю отчёт завтра"), ("assistant", "Принято")])
    go(ws)
    assert not drafts.listing(ws.s)


def test_scheduled_runs_are_not_chats(ws):
    f = ws.chats / "-p/s.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text(line("user", "Я пришлю отчёт", NOW - 3600, "u1", entrypoint="sdk-cli"), encoding="utf-8")
    os.utime(f, (NOW - 3600, NOW - 3600))
    go(ws)
    assert not drafts.listing(ws.s)


# ---------- изоляция ----------
def cli(env, *args, stdin=""):
    r = subprocess.run([sys.executable, "-m", "gas_pult.workspace", *args], input=stdin, capture_output=True, text=True,
                       timeout=60, env={"PATH": os.environ["PATH"], "PYTHONPATH": SRC, **env})
    return r.returncode, r.stdout, r.stderr


def test_e2e_isolation_of_digests(tmp_path):
    """Настоящие процессы: tenant_a не видит, не решает и не открывает черновики tenant_b."""
    env, ids, now = {}, {}, time.time()
    for ws, word in (("tenant_a", "альбатрос"), ("tenant_b", "барракуда")):
        chat(tmp_path / ws / "projects", f"c-{ws}", [("user", f"Я пришлю {word} завтра"), ("assistant", word)], now=now)
        env[ws] = {"GAS_WS_ID": ws, "GAS_WS_ROOT": str(tmp_path / ws / "mem")}
        code, out, err = cli(env[ws], "digest", "--chats", str(tmp_path / ws / "projects"), stdin="[]")
        assert code == 0 and json.loads(out)["promises"] == 1, err
        ids[ws] = json.loads(cli(env[ws], "drafts")[1])["items"]
    a, b = json.dumps(ids["tenant_a"], ensure_ascii=False), json.dumps(ids["tenant_b"], ensure_ascii=False)
    assert "альбатрос" in a and "барракуда" not in a and "барракуда" in b
    foreign = ids["tenant_b"][0]["id"]
    code, out, err = cli(env["tenant_a"], "draft", foreign, "dismiss")
    assert code == 1 and "нет" in err and not out
    code, out, err = cli({**env["tenant_a"], "GAS_WS_ROOT": env["tenant_b"]["GAS_WS_ROOT"]}, "drafts")
    assert code == 1 and "другому пространству" in err and "барракуда" not in out + err
    assert len(json.loads(cli(env["tenant_b"], "drafts")[1])["items"]) == len(ids["tenant_b"])
    # подложенная строка tenant_b в базе tenant_a не видна
    with store.Store(tmp_path / "tenant_b/mem", "tenant_b") as sb:
        row = sb.con.execute("SELECT * FROM draft WHERE id = ?", (foreign,)).fetchone()
    with store.Store(tmp_path / "tenant_a/mem", "tenant_a") as sa:
        sa.con.execute(f"INSERT INTO draft VALUES ({','.join('?' * len(row))})", row)
        assert foreign not in [d["id"] for d in drafts.listing(sa)]
        with pytest.raises(store.NotFound):
            drafts.act(sa, foreign, "accept")


# ---------- пульт ----------
@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    data = tmp_path / "data"
    data.mkdir()
    return SimpleNamespace(cfg=SimpleNamespace(data=data), tasks=tasks.Tasks(data / "tasks.json"), tmp=tmp_path)


def test_off_by_default_then_owner_and_member_apart(panel, monkeypatch):
    now = time.time()
    chat(panel.tmp / "claude/projects", "own", [("user", "Я пришлю альбатроса завтра")], now=now)
    chat(panel.cfg.data / "people/7/claude/projects", "mem", [("user", "Я пришлю барракуду завтра")], now=now)
    assert digests.tick(panel) == {} and not digests.view(panel, "owner")["on"]
    monkeypatch.setattr(digests, "start", lambda *a: None)
    digests.switch(panel, "owner", True)
    digests.switch(panel, "m:7", True)
    assert set(digests.tick(panel)) == {"owner", "m:7"}
    own, mem = digests.view(panel, "owner"), digests.view(panel, "m:7")
    assert "альбатрос" in json.dumps(own, ensure_ascii=False) and "барракуд" not in json.dumps(own, ensure_ascii=False)
    assert "барракуд" in json.dumps(mem, ensure_ascii=False) and "альбатрос" not in json.dumps(mem, ensure_ascii=False)
    d = next(x for x in mem["items"] if x["kind"] == "promise")
    with pytest.raises(LookupError):
        digests.act(panel, "owner", d["id"], "task")
    t = digests.act(panel, "m:7", d["id"], "task")["task"]
    assert t["due"] and mytasks.book(panel.cfg.data, 7).get(t["id"]) and not panel.tasks.list()
    assert digests.act(panel, "m:7", d["id"], "task")["task"]["id"] == t["id"]      # второе нажатие — та же задача
    digests.switch(panel, "m:7", False)
    assert digests.tick(panel).keys() == {"owner"} and digests.view(panel, "m:7")["items"]   # выключили — не пропало


def test_space_runs_inside_and_needs_the_card(panel, monkeypatch):
    seen = []
    monkeypatch.setattr(digests.space_sessions, "sh", lambda slug, script, timeout=30: seen.append((slug, script))
                        or '{"need": 1}')
    monkeypatch.setattr(digests.space_mcp, "listing", lambda slug: [])
    with pytest.raises(LookupError, match="Рабочая память"):
        digests.switch(panel, "s:demo", True)
    with pytest.raises(LookupError, match="Рабочая память"):
        digests.run(panel, "s:demo")
    slug, script = seen[-1]
    assert slug == "demo" and "GAS_WS_ID=s:demo" in script and "/demo/config/claude/projects" in script
    with pytest.raises(PermissionError):
        digests.act(panel, "s:demo", "dr_" + "0" * 16, "task")
    for bad in ("dr_1; rm -rf ~", "", "dr_" + "z" * 16):
        with pytest.raises(ValueError):
            digests.act(panel, "s:demo", bad, "accept")


def test_workspace_comes_from_login():
    assert digests.ws_of("owner", 1, None) == "owner" and digests.ws_of("member", 7, None) == "m:7"
    assert digests.ws_of("member", 7, "demo") == "s:demo"
    for uid in (None, 0, -1):
        with pytest.raises(PermissionError):
            digests.ws_of("viewer", uid, None)
    assert set(access.DIGESTS) <= access.MEMBER_ONLY and set(access.DIGESTS) <= access.SPACE_CLOSED
    assert not set(access.DIGESTS) & access.SPACE_OK


@pytest.mark.parametrize(("text", "want"), [
    ("Анна, подготовьте акт до 15.01.", "2027-01-15"), ("акт до 15.01.2027.", "2027-01-15"),
    ("акт до 15.01, потом смета", "2027-01-15"), ("адрес 10.10.10.10", ""), ("версия 1.2.3", "")])
def test_due_date_at_the_end_of_a_sentence(text, want):
    from datetime import datetime
    assert promises.due(text, datetime(2026, 12, 29, 12).timestamp()) == want
