"""Перезапуск окон людей по фокус-ссылкам без подключений владельца (01.12). Чаты целы: тот же разговор (``--resume``).

``python -m gas_pult.guest_restart`` — только предпросмотр (что и у кого изменится);
``--apply [id …]`` — перезапустить свободные окна (занятые, ждущие ответа и спящие пропускаются: их перезапустит
следующий заход человека — «Продолжить» уже по новым правилам). Только после «да» владельца."""

from __future__ import annotations

import sys

from gas_pult import webapp
from gas_pult.config import load


def plan(panel) -> list[dict]:
    sess = {s["id"]: s for s in panel.sessions()}
    out = []
    for w in panel.tmux.windows():
        if w.get("space") or not panel.guest_window(w):
            continue
        s = sess.get(w["id"]) or {}
        out.append({"id": w["id"], "name": w["name"], "status": s.get("status", "?"), "sid": (w.get("sid") or "")[:8],
                    "can": s.get("status") == "idle"})
    return out


def main(argv: list[str]) -> int:
    panel = webapp.Panel(load())
    rows = plan(panel)
    only = [a for a in argv[1:] if a != "--apply"]
    for r in rows:
        do = "перезапустить" if r["can"] else "пропустить (не свободно)"
        print(f"{r['id']:>5} {r['name']:<22} {r['status']:<8} {do}")
    if "--apply" not in argv:
        print("\nпредпросмотр; применить: --apply [id …]")
        return 0
    for r in rows:
        if not r["can"] or (only and r["id"] not in only):
            continue
        w = panel.tmux.window(r["id"])
        profile = w.get("profile") or w.get("mark") or "claude"
        print(r["id"], "→", panel.restart(w, profile, keep=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
