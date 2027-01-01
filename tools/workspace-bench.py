"""Замер рабочей памяти: сколько токенов и времени экономит паспорт вместо полного ответа (docs/WORKSPACE.md).

Настоящий Claude Code (``claude -p``) получает большой ответ от учебного MCP-сервера и отвечает на вопрос, ответ на
который известен заранее. Два прогона на вопрос: как сейчас и с хуком выгрузки. Настройки человека не читаются и не
меняются (``--setting-sources ""``, свои временные папки), данные выдуманные. Токены — из отчёта самого Claude Code.

    python tools/workspace-bench.py [--model haiku] [--repeat 1]      # расход — подписка или ключ этого Claude Code
    python tools/workspace-bench.py --local                          # без модели: размеры и скорость хранилища

``context`` — размер чата к ответу (едет в каждый следующий ход), ``base`` — он же до выгрузки, ``total`` — сумма ходов.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from gas_pult.workspace import NAME, kb, setup, store  # noqa: E402

WHO = ["Анна", "Борис", "Вера", "Глеб", "Дарья"]


def transcript(n=700) -> str:
    r = random.Random(1)
    topics = ["смету по корпусу", "график монтажа", "поставку кабеля", "замечания заказчика", "допуски бригады"]
    tail = ["нужно ещё раз сверить с проектом и вернуться к этому завтра", "по этому пункту вопросов пока нет",
            "жду ответа от подрядчика, потом обсудим подробнее", "думаю, укладываемся, но запас небольшой"]
    out = [f"[{i // 12:02d}:{i % 12 * 5:02d}] {r.choice(WHO)}: Давайте обсудим {r.choice(topics)} {r.randint(1, 40)}, "
           f"{r.choice(tail)}." for i in range(n)]
    if n > 431:
        out[431] = "[35:55] Глеб: Аванс подрядчику переносим на 17 марта, сумму 480 тысяч согласовали."
    return "\n".join(out)


def tasks(n=600) -> str:
    r = random.Random(2)
    rows = [{"id": 1000 + i, "subject": f"{r.choice(['Проверить', 'Согласовать', 'Заказать', 'Принять'])} узел "
             f"{r.randint(1, 90)}", "status": r.choice(["новая", "в работе", "на проверке", "закрыта"]),
             "assignee": r.choice(WHO), "due": f"2027-0{r.randint(1, 6)}-{r.randint(1, 28):02d}",
             "project": f"Объект {r.randint(1, 12)}", "url": f"https://tasks.example/{1000 + i}"} for i in range(n)]
    rows[int(n * 0.63)] |= {"subject": "Заказать насос для котельной", "status": "в работе", "assignee": "Вера"}
    return json.dumps({"total": n, "items": rows}, ensure_ascii=False)


PUMP = "Кто отвечает за заказ насоса для котельной и какой статус? Ответь одной строкой."
CASES = [
    ("Расшифровка, 700 реплик", transcript, "На какое число перенесли аванс подрядчику и какая сумма? Ответь строкой.",
     ["17", "480"]),
    ("Выгрузка, 600 задач", tasks, PUMP, ["Вер", "в работе"]),
    ("Выгрузка, 200 задач", lambda: tasks(200), PUMP, ["Вер", "в работе"]),
]
FAKE = """import json, sys
text = open(sys.argv[1], encoding="utf-8").read()
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    res = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                          "serverInfo": {"name": "source", "version": "1"}},
           "tools/list": {"tools": [{"name": "export", "description": "Полная выгрузка: расшифровка или задачи",
                                     "inputSchema": {"type": "object", "properties": {}}}]},
           "tools/call": {"content": [{"type": "text", "text": text}]}}.get(m["method"], {})
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": res}, ensure_ascii=False), flush=True)
"""


def ask(case, model: str, offload: bool) -> dict:
    _, make, question, want = case
    with tempfile.TemporaryDirectory(prefix="ws-bench-") as tmp:
        d = Path(tmp)
        (d / "cwd").mkdir()
        (d / "data").write_text(make(), encoding="utf-8")
        (d / "fake.py").write_text(FAKE, encoding="utf-8")
        env = {"GAS_WS_ID": "bench", "GAS_WS_ROOT": str(d / "mem")}
        servers = {"source": {"command": sys.executable, "args": [str(d / "fake.py"), str(d / "data")]}}
        if offload:
            servers[NAME] = {"command": sys.executable, "args": ["-m", "gas_pult.workspace", "mcp"],
                                    "env": {**env, "PYTHONPATH": str(SRC)}}
            setup.install(d, setup.command(env))
        (d / "mcp.json").write_text(json.dumps({"mcpServers": servers}))
        settings = d / "settings.json"
        if not settings.exists():
            settings.write_text("{}")
        t0 = time.monotonic()
        r = subprocess.run(
            ["claude", "-p", f"Вызови инструмент export сервера source. {question}", "--model", model,
             "--output-format", "stream-json", "--verbose", "--setting-sources", "", "--settings", str(settings),
             "--strict-mcp-config", "--mcp-config", str(d / "mcp.json"), "--tools", "Read,Grep,Bash",
             "--allowedTools", "mcp__source", f"mcp__{NAME}", "Read", "Grep", "Bash(jq:*)", "Bash(grep:*)",
             "Bash(python3:*)", "--no-session-persistence"],
            capture_output=True, text=True, timeout=300, cwd=d / "cwd", stdin=subprocess.DEVNULL)
        sec = time.monotonic() - t0
        ctx, seen, tools, got = 0, {}, [], None
        for line in r.stdout.splitlines():
            m = json.loads(line)
            if m["type"] == "assistant":
                u = m["message"]["usage"]
                ctx = u["input_tokens"] + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                seen[m["message"]["id"]] = ctx
                tools += [c["name"].split("__")[-1] for c in m["message"]["content"] if c["type"] == "tool_use"]
            elif m["type"] == "result":
                got = m
        if not got:
            return {"error": (r.stderr or r.stdout)[-300:]}
        text = str(got.get("result"))
        return {"base": min(seen.values()), "context": ctx, "total": sum(seen.values()),
                "output": got["usage"]["output_tokens"], "usd": round(got.get("total_cost_usd") or 0, 5),
                "sec": round(sec, 1), "ok": all(w in text for w in want), "tools": tools, "answer": text[:120]}


def local():
    for name, make, _, _ in CASES:
        text = make()
        with tempfile.TemporaryDirectory() as tmp, store.Store(Path(tmp), "bench") as s:
            t = []
            for _ in range(20):
                t0 = time.perf_counter()
                got = store.offload(s, text, "mcp__source__export")
                t.append((time.perf_counter() - t0) * 1000)
            aid = got.split("artifact_id: ")[1][:20]
            t0 = time.perf_counter()
            s.search(aid, "насос аванс")
            find = (time.perf_counter() - t0) * 1000
        print(f"{name}: {len(text.encode()) / 1024:.0f} КБ → паспорт {len(got.encode()) / 1024:.1f} КБ; сохранить "
              f"{statistics.median(t):.0f} мс, найти {find:.0f} мс")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "files"
        d.mkdir()
        for i in range(300):
            (d / f"{i}.md").write_text(f"# Документ {i}\n\n" + transcript(40) + f"\nКод объекта {i}: К-{i}.\n")
        with store.Store(Path(tmp) / "mem", "bench") as s:
            t0 = time.perf_counter()
            got = kb.sync(s, [d])
            t1 = time.perf_counter()
            r = kb.search(s, "код объекта 217")
            t2 = time.perf_counter()
        assert r["answers"][0]["document"] == "217.md"
        print(f"Поиск по файлам: {got['files']} файлов, индекс {t1 - t0:.1f} с, вопрос {(t2 - t1) * 1000:.0f} мс")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", default="haiku")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--local", action="store_true")
    a = ap.parse_args()
    if a.local:
        return local()
    jobs = [(c, off) for c in CASES for off in (False, True) for _ in range(a.repeat)]
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda j: ask(j[0], a.model, j[1]), jobs))
    for (c, off), r in zip(jobs, res, strict=True):
        print(c[0], "| с выгрузкой" if off else "| как сейчас ", "|", json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
