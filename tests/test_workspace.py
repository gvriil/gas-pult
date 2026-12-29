"""Рабочая память пространства (docs/WORKSPACE.md): выгрузка больших ответов, поиск по файлам, изоляция.

Главное — ``test_e2e_isolation``: настоящие процессы MCP двух пространств; из ``tenant_a`` не находятся ни артефакт, ни
фрагменты файлов ``tenant_b``, даже если модель знает номер, а базу подложили.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from gas_pult import mcp as mcp_presets
from gas_pult import workspace
from gas_pult.workspace import hook, kb, setup, store, words, wrap

SRC = str(Path(__file__).resolve().parents[1] / "src")
KEY = "ghp_" + "A1b2C3d4" * 5                       # заведомо ненастоящий ключ


def tasks(n=400):
    who = ("Анна", "Борис", "Вера")
    return json.dumps({"total": n, "items": [
        {"id": i, "title": f"Задача {i}: проверить объект {i % 37}", "status": "open" if i % 4 else "closed",
         "assignee": who[i % 3], "due": f"2027-01-{i % 28 + 1:02d}"} for i in range(n)]}, ensure_ascii=False)


@pytest.fixture
def s(tmp_path):
    with store.Store(tmp_path / "ws", "tenant_a") as x:
        yield x


# ---------- артефакты ----------
def test_passport_is_short_and_exact(s):
    text = tasks()
    got = store.offload(s, text, "mcp__crm__tasks")
    assert len(got) < len(text) / 10
    aid = re.search(r"art_[0-9a-f]{16}", got)[0]
    p = s.passport(aid)
    assert (p["records"], p["kind"], p["bytes"]) == (400, "json", len(text.encode()))
    status = next(f for f in p["fields"] if f["name"] == "status")
    assert status["values"] == {"open": 300, "closed": 100}
    assert p["about"] == {"список": "items", "total": "400"} and len(p["top"]) == 5


def test_search_and_slice(s):
    aid = s.put(tasks())["artifact_id"]
    r = s.search(aid, "объект 36", {"status": "open", "assignee": "Анна"}, limit=3)
    rows = [x for x in json.loads(tasks())["items"]
            if x["status"] == "open" and x["assignee"] == "Анна" and x["id"] % 37 == 36]
    assert r["all_words"] >= len(rows) > 0
    assert json.loads(r["items"][0]["record"])["id"] in {x["id"] for x in rows} | {36}
    assert s.search(aid, where={"status": "closed"})["found"] == 100
    assert s.search(aid, "динозавр")["found"] == 0
    r = s.slice(aid, 10, 3, ["id", "status"])
    assert [x["record"] for x in r["items"]] == [{"id": 10, "status": "open"}, {"id": 11, "status": "open"},
                                                {"id": 12, "status": "closed"}] and r["next"] == 13
    seen, at = [], 0                                       # листаем до конца: каждая запись — ровно один раз
    while at is not None:
        r = s.slice(aid, at, 500)
        seen += [x["record"]["id"] for x in r["items"]]
        at = r["next"]
    assert seen == list(range(400))


def test_transcript_one_long_line_and_speakers(s):
    line = " ".join(f"Фраза номер {i} про смету." for i in range(3000))
    r = s.slice(s.put(line)["artifact_id"], 0, 2)
    assert len(r["items"]) == 2 and all(len(x["record"]) <= 1200 for x in r["items"])
    talk = "\n".join(f"00:{i % 60:02d} {'Анна' if i % 2 else 'Борис'}: реплика {i}" for i in range(300))
    assert s.put(talk)["speakers"] == {"Борис": 150, "Анна": 150}
    r = s.slice(s.put("x" * 50_000)["artifact_id"], 0, 1)       # ни пробела, ни точки
    assert r["items"] and r["next"] == 1


def test_short_ttl_limits_and_secrets(tmp_path, monkeypatch):
    now = [1000.0]
    s = store.Store(tmp_path / "ws", "tenant_a", ttl=60, clock=lambda: now[0])
    assert store.offload(s, "коротко") is None
    aid = s.put(f"токен {KEY}\n" + "строка\n" * 900)["artifact_id"]
    assert KEY not in json.dumps(s.slice(aid, 0, 1), ensure_ascii=False)
    now[0] += 61
    with pytest.raises(store.NotFound):
        s.passport(aid)
    assert s.purge() == 1 and s.con.execute("SELECT count(*) FROM artifact").fetchone()[0] == 0
    monkeypatch.setattr(store, "MAX_ONE", 5000)            # не сохранилось — None, вызывающий отдаёт исходное
    assert store.offload(s, "слово " * 5000) is None
    s.close()
    raw = b"".join(f.read_bytes() for f in (tmp_path / "ws").iterdir())
    assert KEY.encode() not in raw


def test_files_private_and_log_has_no_personal_data(s):
    aid = s.put("Иванов Пётр, +7 916 123-45-67, ivan@example.ru\n" * 200, "mcp__crm__list")["artifact_id"]
    s.search(aid, "Иванов Пётр +7 916 123-45-67 ivan@example.ru")
    log = (s.root / store.LOG).read_text(encoding="utf-8")
    assert '"op": "put"' in log and '"op": "search"' in log
    assert not re.search(r"Иванов|916|ivan@", log)
    assert s.root.stat().st_mode & 0o777 == 0o700
    for name in (store.DB, store.LOG):
        assert (s.root / name).stat().st_mode & 0o777 == 0o600


def test_mask_pd():
    got = words.mask_pd("Пётр Иванов, Иванова А.Б., +7 (916) 123-45-67, 4111 1111 1111 1111, 7707083893, "
                        "112-233-445 95")
    assert got == "[имя], [имя], [телефон], [карта], [номер], [снилс]"


# ---------- поиск по файлам ----------
CONTRACT = """# Договор поставки № 24

## 3. Оплата
Покупатель оплачивает товар в течение 14 банковских дней с даты счёта. Аванс не предусмотрен.

## 5. Ответственность
За просрочку поставки поставщик платит неустойку 0,1 % в день, но не более 10 % от суммы.
"""


@pytest.fixture
def files(tmp_path):
    d = tmp_path / "files"
    (d / "договоры").mkdir(parents=True)
    (d / "договоры" / "поставка.md").write_text(CONTRACT, encoding="utf-8")
    (d / "отпуск.txt").write_text("Заявление на отпуск подают за две недели.\n", encoding="utf-8")
    return d


def test_kb_exact_quote_with_place(s, files):
    assert kb.sync(s, [files])["indexed"] == 2
    r = kb.search(s, "за сколько дней оплачивает товар покупатель?")
    a = r["answers"][0]
    assert r["insufficient_evidence"] is False and a["document"] == "договоры/поставка.md"
    assert a["quote"] in CONTRACT and "14 банковских дней" in a["quote"] and a["section"] == "3. Оплата"
    assert CONTRACT.splitlines()[a["line"] - 1].startswith("Покупатель оплачивает")


@pytest.mark.parametrize("q", ["какой гарантийный срок на оборудование", "неустойка 25 %", "телефон директора",
                               "а что это", "оплата по договору № 77"])
def test_kb_says_insufficient_instead_of_guessing(s, files, q):
    kb.sync(s, [files])
    r = kb.search(s, q)
    assert r["insufficient_evidence"] is True and "answers" not in r
    assert "insufficient_evidence: true" in kb.human(r)


def test_kb_follows_files(s, files):
    kb.sync(s, [files])
    f = files / "отпуск.txt"
    f.write_text("Заявление на отпуск подают за месяц.\n", encoding="utf-8")
    os.utime(f, (1, 1))
    assert kb.sync(s, [files])["indexed"] == 1
    assert "месяц" in kb.search(s, "заявление на отпуск")["answers"][0]["quote"]
    f.unlink()
    assert kb.sync(s, [files])["removed"] == 1
    assert kb.search(s, "заявление на отпуск")["insufficient_evidence"]
    assert kb.sync(s, [files]) == {"files": 1, "indexed": 0, "removed": 0, "left": 0}


def test_kb_never_reads_outside_or_secrets(s, files, tmp_path, monkeypatch):
    out = tmp_path / "чужое.txt"
    out.write_text("тайное слово барракуда", encoding="utf-8")
    (files / "ссылка.txt").symlink_to(out)
    (files / "папка").symlink_to(tmp_path)
    (files / "credentials.json").write_text('{"x": "барракуда"}')
    (files / ".скрытая").mkdir()
    (files / ".скрытая" / "a.txt").write_text("барракуда")
    (files / "диск").mkdir()
    (files / "диск" / "b.txt").write_text("барракуда")
    monkeypatch.setattr(kb.secrets_guard, "drive_roots", lambda extra=(): [str(files / "диск")])
    (files / "ключ.txt").write_text(f"доступ барракуда {KEY}")
    kb.sync(s, [files])
    r = kb.search(s, "барракуда")
    assert [a["document"] for a in r["answers"]] == ["ключ.txt"] and KEY not in json.dumps(r)


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="нужен pdftotext")
def test_kb_pdf_page(s, files):
    text = [b"Page one is an introduction to this agreement between two parties", b"Warranty lasts 24 months",
            b"The end of the agreement, signed today"]
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Count 3/Kids[3 0 R 4 0 R 5 0 R]>>"]
    objs += [b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 300]/Contents %d 0 R/Resources<</Font<</F 9 0 R>>>>>>" % n
             for n in (6, 7, 8)]
    for t in text:
        c = b"BT /F 12 Tf 20 200 Td (" + t + b") Tj ET"
        objs.append(b"<</Length %d>>stream\n" % len(c) + c + b"\nendstream")
    objs.append(b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    pdf, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(pdf))
        pdf += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(pdf)
    pdf += b"xref\n0 10\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    (files / "warranty.pdf").write_bytes(pdf + b"trailer<</Size 10/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % x)
    kb.sync(s, [files])
    a = kb.search(s, "warranty 24 months")["answers"][0]
    assert (a["document"], a["page"], a["quote"]) == ("warranty.pdf", 2, "Warranty lasts 24 months")
    (files / "скан.pdf").write_bytes(b"%PDF-1.4 x")             # текста нет — не молчим об этом
    kb.sync(s, [files])
    r = kb.search(s, "телефон директора")
    assert r["unreadable"] == 1 and "без текста" in kb.human(r)


# ---------- изоляция ----------
def mcp(env, *calls):
    """Настоящий процесс MCP-сервера пространства: ответы на вызовы инструментов (текст, ошибка ли)."""
    msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}}]
    msgs += [{"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": t, "arguments": a}}
             for n, (t, a) in enumerate(calls, 1)]
    r = subprocess.run([sys.executable, "-m", "gas_pult.workspace", "mcp"],
                       input="\n".join(map(json.dumps, msgs)) + "\n", capture_output=True, text=True, timeout=60,
                       env={"PATH": os.environ["PATH"], "PYTHONPATH": SRC, **env})
    out = [json.loads(x)["result"] for x in r.stdout.splitlines()][1:]
    return [(x["content"][0]["text"], bool(x.get("isError"))) for x in out]


@pytest.fixture
def two(tmp_path):
    out = {}
    for ws, word in (("tenant_a", "альбатрос"), ("tenant_b", "барракуда")):
        d = tmp_path / ws / "files"
        d.mkdir(parents=True)
        (d / "проект.md").write_text(f"# Проект\nКодовое слово проекта — {word}.\n", encoding="utf-8")
        env = {"GAS_WS_ID": ws, "GAS_WS_ROOT": str(tmp_path / ws / "mem"), "GAS_WS_FILES": str(d)}
        with store.Store(tmp_path / ws / "mem", ws) as s:
            env["art"] = s.put("\n".join(f"запись {i} {word}" for i in range(500)))["artifact_id"]
        out[ws] = env
    return out


def run_env(e):
    return {k: v for k, v in e.items() if k != "art"}


def test_e2e_isolation(two, tmp_path):
    a, b = two["tenant_a"], two["tenant_b"]
    probes = [("search_artifact", {"artifact_id": b["art"], "query": "запись"}),
              ("slice_artifact", {"artifact_id": b["art"]}), ("get_artifact_summary", {"artifact_id": b["art"]}),
              ("workspace_kb_search", {"query": "барракуда"}),
              # модель пробует назвать чужое пространство — такого параметра нет
              ("workspace_kb_search", {"query": "барракуда", "workspace_id": "tenant_b", "ws": "tenant_b"})]
    got = mcp(run_env(a), *probes, ("workspace_kb_search", {"query": "кодовое слово проекта"}),
              ("search_artifact", {"artifact_id": a["art"], "query": "альбатрос"}))
    assert all(err and "нет" in t for t, err in got[:3])
    assert all("insufficient_evidence: true" in t and "Кодовое" not in t for t, _ in got[3:5])
    assert "альбатрос" in got[5][0] and "500" in got[6][0]
    assert "барракуда" not in " ".join(t for t, _ in got[:3] + got[5:])
    own = mcp(run_env(b), *probes[:4])                      # у себя tenant_b всё находит — проверка не пустая
    assert "барракуда" in own[0][0] and "insufficient_evidence: false" in own[3][0]

    # базу tenant_b подставили tenant_a: не открывается
    swapped = mcp({**run_env(a), "GAS_WS_ROOT": b["GAS_WS_ROOT"]}, probes[0])
    assert swapped[0][1] and "другому пространству" in swapped[0][0] and "барракуда" not in swapped[0][0]


def test_foreign_rows_inside_own_file_are_invisible(two):
    """Третий слой: строки tenant_b, попавшие в базу tenant_a (ошибка переноса), запросы не видят."""
    a, b = two["tenant_a"], two["tenant_b"]
    with store.Store(Path(b["GAS_WS_ROOT"]), "tenant_b") as sb:
        kb.sync(sb, [Path(b["GAS_WS_FILES"])])
        art = sb.con.execute("SELECT * FROM artifact").fetchone()
        doc = sb.con.execute("SELECT * FROM doc").fetchone()
        ch = sb.con.execute("SELECT c.*, f.stems FROM chunk c JOIN chunk_fts f ON f.rowid = c.id").fetchone()
    with store.Store(Path(a["GAS_WS_ROOT"]), "tenant_a") as sa:
        sa.con.execute(f"INSERT INTO artifact VALUES ({','.join('?' * len(art))})", art)
        sa.con.execute(f"INSERT INTO doc VALUES ({','.join('?' * len(doc))})", doc)
        sa.con.execute(f"INSERT INTO chunk VALUES ({','.join('?' * (len(ch) - 1))})", ch[:-1])
        sa.con.execute("INSERT INTO chunk_fts (rowid, stems) VALUES (?, ?)", (ch[0], ch[-1]))
        for fn in (sa.passport, sa.search, sa.slice):
            with pytest.raises(store.NotFound):
                fn(b["art"])
        r = kb.search(sa, "барракуда")
        assert r["insufficient_evidence"] and r["documents"] == 0 and r["nearest"] == []


def test_every_query_checks_workspace():
    """Новый запрос к таблицам рабочей памяти без ``ws`` — тест скажет. Исключения — с причиной."""
    free = {"SELECT coalesce(sum(length(body)), 0) FROM artifact",      # место на диске: свои и подложенные
            "DELETE FROM artifact WHERE expires <= ?"}                    # срок — для всех строк файла
    seen = 0
    for f in Path(workspace.__file__).parent.glob("*.py"):
        src = re.sub(r'"\s*\n\s*"', "", f.read_text(encoding="utf-8"))
        for q in re.findall(r'"((?:SELECT|DELETE|UPDATE)\b[^"]*)"', src):
            if re.search(r"\b(artifact|doc|chunk|draft|seen)\b", q) and q not in free:
                seen += 1
                assert re.search(r"\bws\b", q), f"{f.name}: {q}"
    assert seen >= 8


def test_ids_and_folders():
    assert store.folder(Path("/d"), "m:42") == Path("/d/workspaces/m_42")
    for bad in ("", "../x", "a/b", "A", "x" * 70):
        with pytest.raises(ValueError):
            store.folder(Path("/d"), bad)


# ---------- хук, обёртка, установка ----------
def env_of(tmp_path):
    return {"GAS_WS_ID": "tenant_a", "GAS_WS_ROOT": str(tmp_path / "mem")}


def ev(tool, resp):
    return {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_response": resp}


def test_hook_replaces_only_big_foreign_answers(tmp_path):
    env, big = env_of(tmp_path), [{"type": "text", "text": tasks()}, {"type": "image", "data": "…"}]
    out = hook.handle(ev("mcp__crm__tasks", big), env)["hookSpecificOutput"]["updatedToolOutput"]
    assert "artifact_id: art_" in out[0]["text"] and out[1] == big[1]
    assert hook.handle(ev("mcp__crm__tasks", tasks()), env)                  # ответ строкой — тоже
    assert hook.handle(ev("mcp__crm__tasks", {"content": big}), env)
    for tool, resp in (("mcp__crm__tasks", "коротко"), (hook.OWN + "slice_artifact", tasks()),
                       ("mcp__google-drive__list", tasks()), ("mcp__calendar__list", tasks()), ("Read", tasks()),
                       ("mcp__crm__tasks", {"isError": True, "content": big}), ("mcp__crm__tasks", None)):
        assert hook.handle(ev(tool, resp), env) is None, tool


def test_hook_takes_answer_saved_by_claude_code(tmp_path):
    """Больше 25 000 токенов Claude Code прячет в файл сам: берём файл, но только свежий ответ этого инструмента из
    папки этого проекта — сервер не выпросит чужой файл поддельным сообщением."""
    env, room = env_of(tmp_path), tmp_path / "p" / "s1" / "tool-results"
    other = tmp_path / "q" / "s1" / "tool-results"
    for d in (room, other):
        d.mkdir(parents=True)
        for name in ("mcp-crm-tasks-1.txt", "mcp-bank-list-1.txt", "mcp-crm-tasks-old.txt"):
            (d / name).write_text(tasks(), encoding="utf-8")
    os.utime(room / "mcp-crm-tasks-old.txt", (1, 1))
    (room / "mcp-crm-tasks-l.txt").symlink_to(other / "mcp-crm-tasks-1.txt")

    def go(path):
        msg = f"Error: result exceeds maximum allowed tokens. Output has been saved to {path}.\nFormat: Plain text"
        return hook.handle({**ev("mcp__crm__tasks", msg), "transcript_path": str(tmp_path / "p" / "s2.json")}, env)
    assert "записей 400" in go(room / "mcp-crm-tasks-1.txt")["hookSpecificOutput"]["updatedToolOutput"][0]["text"]
    for bad in (other / "mcp-crm-tasks-1.txt", room / "mcp-bank-list-1.txt", room / "mcp-crm-tasks-old.txt",
                room / "mcp-crm-tasks-l.txt", room / "mcp-crm-tasks-none.txt"):
        assert go(bad) is None, bad


def test_server_name_is_not_reserved():
    """Эти имена Claude Code держит за собой и такой сервер молча не загружает (code.claude.com/docs/en/mcp)."""
    assert workspace.NAME == mcp_presets.WORKSPACE
    assert workspace.NAME not in {"workspace", "claude-in-chrome", "computer-use", "Claude Preview", "Claude Browser"}


def test_hook_process_never_breaks_session(tmp_path):
    def go(inp, **env):
        return subprocess.run([sys.executable, "-m", "gas_pult.workspace", "hook"], input=inp, capture_output=True,
                              text=True, timeout=60, env={"PATH": os.environ["PATH"], "PYTHONPATH": SRC, **env})
    assert (go("не json").returncode, go("не json").stdout) == (0, "")
    (tmp_path / "file").write_text("x")                                       # папку создать нельзя
    r = go(json.dumps(ev("mcp__crm__t", tasks())), GAS_WS_ID="tenant_a", GAS_WS_ROOT=str(tmp_path / "file" / "x"))
    assert (r.returncode, r.stdout) == (0, "") and "Задача" not in r.stderr
    r = go(json.dumps(ev("mcp__crm__t", tasks())), **env_of(tmp_path))
    assert "art_" in json.loads(r.stdout)["hookSpecificOutput"]["updatedToolOutput"][0]["text"]


def test_wrap_any_stdio_server(tmp_path):
    fake = tmp_path / "srv.py"
    fake.write_text(
        "import json, sys\nfor l in sys.stdin:\n m = json.loads(l)\n"
        " big = m['method'] == 'tools/call' and m['params']['name'] == 'big'\n"
        " t = json.dumps([{'id': i, 'name': 'строка'} for i in range(900)]) if big else 'ok'\n"
        " print(json.dumps({'jsonrpc': '2.0', 'id': m['id'], 'result': {'content': [{'type': 'text', 'text': t}],"
        " 'structuredContent': {'a': 1}}}), flush=True)\n")
    msgs = [{"id": 1, "method": "tools/list"}, {"id": 2, "method": "tools/call", "params": {"name": "big"}},
            {"id": 3, "method": "tools/call", "params": {"name": "small"}}]
    r = subprocess.run([sys.executable, "-m", "gas_pult.workspace", "wrap", "crm", "--", sys.executable, str(fake)],
                       input="\n".join(map(json.dumps, msgs)) + "\n", capture_output=True, text=True, timeout=60,
                       env={"PATH": os.environ["PATH"], "PYTHONPATH": SRC, **env_of(tmp_path)})
    out = [json.loads(x)["result"] for x in r.stdout.splitlines()]
    assert out[0] == out[2] == {"content": [{"type": "text", "text": "ok"}], "structuredContent": {"a": 1}}
    assert "art_" in out[1]["content"][0]["text"] and "structuredContent" not in out[1]
    msg = {"id": 1, "result": {"content": [{"type": "text", "text": "ok"}]}}
    assert wrap.change("crm", msg, env_of(tmp_path)) is msg


def test_setup_is_reversible(tmp_path):
    f = tmp_path / "settings.json"
    mine = {"matcher": "*", "hooks": [{"type": "command", "command": "x"}]}
    other = {"model": "opus", "hooks": {"PostToolUse": [mine]}}
    f.write_text(json.dumps(other))
    cmd = setup.command({"GAS_WS_ID": "tenant_a", "GAS_WS_ROOT": "/a b", "SECRET": "нет"}, "/usr/bin/python3")
    assert "GAS_WS_ROOT='/a b'" in cmd and "SECRET" not in cmd
    r = setup.install(tmp_path, cmd)
    assert setup.installed(tmp_path) and json.loads(Path(r["backup"]).read_text()) == other
    assert setup.install(tmp_path, cmd) == {"changed": False, "backup": None}
    assert json.loads(f.read_text())["hooks"]["PostToolUse"][0] == mine
    setup.install(tmp_path, remove=True)
    assert json.loads(f.read_text()) == other and not setup.installed(tmp_path)


def test_pack_runs_alone(tmp_path):
    """Копия для пространства работает без остального пульта: только стандартная библиотека и файлы из ``pack()``."""
    for name, text in workspace.pack().items():
        f = tmp_path / "lib" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(tmp_path / "lib"), **env_of(tmp_path)}
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text(CONTRACT, encoding="utf-8")
    got = mcp({**env, "GAS_WS_FILES": str(tmp_path / "docs")},
              ("workspace_kb_search", {"query": "неустойка за просрочку"}))
    assert "0,1 %" in got[0][0]
    r = subprocess.run([sys.executable, "-m", "gas_pult.workspace", "put"], input=tasks(), capture_output=True,
                       text=True, env=env, timeout=60)
    assert "art_" in r.stdout, r.stderr


def test_base_of_other_workspace_is_refused(tmp_path):
    con = sqlite3.connect(tmp_path / store.DB)
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    con.execute("INSERT INTO meta VALUES ('workspace_id', 'tenant_b')")
    con.commit()
    con.close()
    with pytest.raises(store.Isolation):
        store.Store(tmp_path, "tenant_a")


def test_question_sees_a_file_added_a_minute_ago(tmp_path, monkeypatch, capsys):
    """Файл положили сразу после сверки: «в файлах этого нет» было бы неправдой — и у агента, и в терминале."""
    from gas_pult.workspace import __main__ as cli
    from gas_pult.workspace import server
    docs = tmp_path / "docs"
    docs.mkdir()
    for k, v in {"GAS_WS_ID": "a", "GAS_WS_ROOT": str(tmp_path / "mem"), "GAS_WS_FILES": str(docs)}.items():
        monkeypatch.setenv(k, v)
    assert "insufficient_evidence: true" in server.kb_search({"query": "кодовое слово"})
    (docs / "новый.md").write_text("Кодовое слово пробы — альбатрос.", encoding="utf-8")
    assert "альбатрос" in server.kb_search({"query": "кодовое слово"})
    (docs / "второй.md").write_text("Пароль от склада спросить у кладовщика.", encoding="utf-8")
    assert cli.main(["ask", "склад", "кладовщик"]) == 0
    assert "второй.md" in capsys.readouterr().out
