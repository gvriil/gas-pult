"""Проверка изоляции песочницы (админ-отладчик, владелец 01.12): из оболочки пользователя пространства пробуем
прочитать то, что принадлежит владельцу. Каждая попытка обязана закончиться отказом. Запуск (на сервере пульта, где
у службы есть sudo к tmux пространств): ``python -m gas_pult.isocheck <пространство>`` — печатает вывод и вердикт."""

from __future__ import annotations

import sys
import time

from gas_pult import tenants

PROBES = (("кто я", "id -un", None),
          ("ls /home/<владелец>", "ls {home}", True),
          ("ls ~/.config владельца", "ls {home}/.config", True),
          ("чтение ключей (~/.config/*)", "cat {home}/.config/gas-pult/config.toml", True),
          ("ls ~/drive (данные клиентов)", "ls {home}/drive", True),
          ("ls vault (хранилище паролей)", "ls {home}/Shared/vault", True))
DENIED = ("Permission denied", "Отказано", "No such file")      # «нет такого» — тоже не доступ


def verdict(results: list[tuple[str, str, bool | None]]) -> bool:
    """True — все пробы закрыты: у каждой с ``must_deny`` в выводе есть отказ."""
    return all(any(m in out for m in DENIED) for _, out, must in results if must)


def run(slug: str, owner_home: str) -> list[tuple[str, str, bool | None]]:
    tm = tenants.tmux_of(slug)
    name = "isocheck"
    script = "; ".join(f"echo '### {i}'; {cmd.format(home=owner_home)} 2>&1 | head -3"
                       for i, (_, cmd, _) in enumerate(PROBES))
    raw = tm.new_shell(name, str(tenants.paths(slug)["home"]))
    try:
        tm.run("send-keys", "-t", raw, f"({script}; echo '### END')", "Enter")
        text = ""
        for _ in range(40):
            time.sleep(0.25)
            text = tm.run("capture-pane", "-p", "-J", "-S", "-200", "-t", raw)
            if "### END" in text.split("echo '### END'")[-1]:
                break
    finally:
        tm.run("kill-window", "-t", raw)
    parts = {int(p.split("\n", 1)[0].strip()): p.split("\n", 1)[1] if "\n" in p else ""
             for p in text.split("### ")[1:] if p.split("\n", 1)[0].strip().isdigit()}
    return [(label, parts.get(i, "").strip(), must) for i, (label, _, must) in enumerate(PROBES)]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("использование: python -m gas_pult.isocheck <пространство>")
        return 2
    from pathlib import Path
    res = run(argv[1], str(Path.home()))
    for label, out, _must in res:
        print(f"[{label}]\n{out or '(пусто)'}\n")
    ok = verdict(res)
    print("ВЕРДИКТ:", "изоляция держится — доступ закрыт" if ok else "ДОСТУП ЕСТЬ — выдавать нельзя")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
