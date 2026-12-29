"""Н1 аудита 06.12: подтверждение агента у человека пространства — по-русски, а не сырое меню Claude на английском.

Настоящий tmux пространства (фикстура ``world``): в окне тестировщика висит английский вопрос Claude Code. Сервер
отдаёт в ``/api/screen`` разобранную карточку (``ask``). После ответа панель не у владельца сама берёт её из
``/api/screen`` (index.html, ``askHuman``), поэтому ``/api/select`` и ``/api/key`` не меняются."""

import stat

from fakeproc import guard
from test_tenant_testers import TESTER, call, q, wait, world  # noqa: F401

from gas_pult import spaces, tenants

DIALOG = (" Bash command\n\n   rm -rf dist\n\n Do you want to proceed?\n ❯ 1. Yes\n"
          "   2. Yes, and don't ask again for rm commands in /srv/x\n"
          "   3. No, and tell Claude what to do differently (esc)\n\n Esc to cancel\n")


def dialog_window(w, tmp_path):
    f = tmp_path / "dialog.txt"
    f.write_text(DIALOG, encoding="utf-8")
    script = tmp_path / "dlg" / "claude"                          # окно сессии — только если команда «claude»
    script.parent.mkdir(exist_ok=True)
    script.write_text(f"#!/usr/bin/env bash\ncat {f}\nwhile true; do sleep 1; done\n")
    guard(script)
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    t = tenants.tmux_of("demo")
    wid = spaces.wid_of("demo", t.new_window("dlg", str(w["root"] / "demo" / "home"), str(script)))
    assert wait(lambda: any(s["id"] == wid for s in call(w, "/api/sessions")[1]["sessions"]))
    assert wait(lambda: "Do you want to proceed" in "\n".join(call(w, f"/api/screen?w={q(wid)}")[1].get("lines", [])))
    return wid


def russian(a):
    assert a["known"] is True and a["kind"] == "bash"
    labels = [o["label_ru"] for o in a["options"]]
    assert labels[0] == "Да" and "Нет" in labels and any("больше не спрашивать" in x for x in labels)
    assert not any(ord(c) < 128 and c.isalpha() for c in a["title_ru"])               # заголовок без латиницы


def test_tester_screen_has_russian_card(world, tmp_path):  # noqa: F811
    wid = dialog_window(world, tmp_path)
    code, d = call(world, f"/api/screen?w={q(wid)}")
    assert code == 200
    russian(d["ask"])
