"""``python -m gas_pult.workspace`` (она же ``gas-pult workspace``): сервер, хук и те же действия из терминала."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from gas_pult.workspace import drafts, hook, kb, server, setup, store, worker, wrap


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["hook"]:
        return hook.main()
    if argv[:1] == ["mcp"]:
        server._core.serve(server.SERVER)
        return 0
    if argv[:1] == ["wrap"]:
        if len(argv) < 4 or argv[2] != "--":
            print("использование: workspace wrap <имя> -- <команда MCP-сервера…>", file=sys.stderr)
            return 2
        return wrap.run(argv[1], argv[3:])
    ap = argparse.ArgumentParser(prog="gas-pult workspace",
                                 description="Рабочая память пространства (docs/WORKSPACE.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="сколько артефактов и документов")
    p = sub.add_parser("put", help="сохранить текст со стандартного ввода артефактом, вывести паспорт")
    p.add_argument("--title", default="")
    p = sub.add_parser("search", help="найти записи артефакта")
    p.add_argument("id")
    p.add_argument("query", nargs="*")
    p.add_argument("--where", default="", help='JSON: {"status": "open"}')
    p.add_argument("--limit", type=int, default=8)
    p = sub.add_parser("slice", help="записи артефакта подряд")
    p.add_argument("id")
    p.add_argument("start", nargs="?", type=int, default=0)
    p.add_argument("count", nargs="?", type=int, default=20)
    sub.add_parser("index", help="сверить индекс файлов с папками GAS_WS_FILES")
    p = sub.add_parser("ask", help="вопрос по файлам: цитаты или insufficient_evidence")
    p.add_argument("query", nargs="+")
    p = sub.add_parser("digest", help="один проход фонового разбора: новые чаты и заметки → черновики")
    p.add_argument("--chats", help="папка журналов Claude Code (…/projects)")
    p.add_argument("--report", choices=["week", "day"], default="week")
    sub.add_parser("drafts", help="черновики разбора")
    p = sub.add_parser("draft", help="решение по черновику")
    p.add_argument("id")
    p.add_argument("act", choices=sorted(drafts.ACTS))
    p = sub.add_parser("offload", help="хук Claude Code «длинный ответ MCP → паспорт»: on | off | status")
    p.add_argument("action", choices=["on", "off", "status"])
    p.add_argument("--config-dir", help="папка Claude Code (по умолчанию $CLAUDE_CONFIG_DIR или ~/.claude)")
    a = ap.parse_args(argv)
    if a.cmd == "offload":
        d = Path(a.config_dir or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
        try:
            res = {"changed": False} if a.action == "status" else setup.install(
                d, setup.command(dict(os.environ)), remove=a.action == "off")
        except (OSError, ValueError) as e:
            print(e, file=sys.stderr)
            return 1
        print(json.dumps({"installed": setup.installed(d), **res}, ensure_ascii=False))
        return 0
    try:
        s, roots = server.context()
        with s:
            if a.cmd == "status":
                one = lambda q: s.con.execute(q, (s.ws,)).fetchone()  # noqa: E731
                n, size = one("SELECT count(*), coalesce(sum(length(body)), 0) FROM artifact WHERE ws = ?")
                res = {"workspace": s.ws, "artifacts": n, "stored_bytes": size,
                       "documents": one("SELECT count(*) FROM doc WHERE ws = ?")[0],
                       "folders": [str(r) for r in roots], "offload_min": store.threshold()}
            elif a.cmd == "put":
                res = store.human(s.put(sys.stdin.read(), "терминал", a.title))
            elif a.cmd == "search":
                res = s.search(a.id, " ".join(a.query), json.loads(a.where) if a.where else None, a.limit)
            elif a.cmd == "slice":
                res = s.slice(a.id, a.start, a.count)
            elif a.cmd == "index":
                res = kb.sync(s, roots)
            elif a.cmd == "digest":                          # задачи для сверки — JSON-списком на стандартный ввод
                tasks = None if sys.stdin.isatty() else worker.tasks_from(sys.stdin.read())
                res = worker.run(s, Path(a.chats) if a.chats else None, roots, tasks, report=a.report)
            elif a.cmd == "drafts":
                res = worker.overview(s)
            elif a.cmd == "draft":
                res = drafts.act(s, a.id, a.act)
            else:
                res = kb.ask(s, roots, " ".join(a.query), fresh=0)
    except (store.NotFound, store.Isolation, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    print(res if isinstance(res, str) else json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
