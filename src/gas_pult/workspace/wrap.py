"""Обёртка над чужим stdio MCP-сервером — выгрузка больших ответов для любого агента (Codex, OpenCode, Hermes, Pi…).

``gas-pult workspace wrap <имя> -- <команда сервера…>``: сообщения идут насквозь, меняется только результат
``tools/call`` длиннее порога — вместо него паспорт (правила — ``hook.handle``: Google и ошибки как есть).
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading

from gas_pult.workspace import hook


def change(name: str, msg: dict, env=None) -> dict:
    """Ответ сервера → тот же ответ, большой текст — паспортом."""
    res = msg.get("result")
    if not isinstance(res, dict) or not isinstance(res.get("content"), list) or res.get("isError"):
        return msg
    got = hook.handle({"hook_event_name": "PostToolUse", "tool_name": f"mcp__{name}__call", "tool_response": res}, env)
    if not got:
        return msg
    new = {k: v for k, v in res.items() if k != "structuredContent"}      # та же выгрузка второй копией — не нужна
    return {**msg, "result": {**new, "content": got["hookSpecificOutput"]["updatedToolOutput"]}}


def run(name: str, cmd: list[str], inp=None, out=None) -> int:
    inp, out = inp or sys.stdin, out or sys.stdout
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    calls: set = set()

    def feed():
        for line in inp:
            try:
                m = json.loads(line)
                if isinstance(m, dict) and m.get("method") == "tools/call":
                    calls.add(json.dumps(m.get("id")))
            except ValueError:
                pass
            try:
                p.stdin.write(line)
                p.stdin.flush()
            except OSError:
                return
        p.stdin.close()

    threading.Thread(target=feed, daemon=True).start()
    for line in p.stdout:
        try:
            m = json.loads(line)
            key = json.dumps(m.get("id")) if isinstance(m, dict) else ""
            if key in calls and "method" not in m:
                calls.discard(key)
                new = change(name, m)
                line = line if new is m else json.dumps(new, ensure_ascii=False) + "\n"
        except Exception as e:                             # выгрузка не вышла — ответ идёт как был
            print(f"gas-pult-offload: {type(e).__name__}", file=sys.stderr)
        out.write(line)
        out.flush()
    return p.wait()
