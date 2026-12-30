"""Разрешения Codex: снимки экрана, решения пульта и кнопки Telegram."""

import html
import re
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gas_pult import codex_approve as approve
from gas_pult import teammsg
from gas_pult.bot import KEYS, Pult
from gas_pult.botparts.telegram import TelegramPart

FIXTURE = Path(__file__).parent / "fixtures" / "codex_screens" / "approval.txt"
MENU = """\
  › 1. Yes, proceed (y)
    2. Yes, and don't ask again for commands that start with `hq-find XCII` (p)
    3. No, and tell Codex what to do differently (esc)
    Press enter to confirm or esc to cancel
"""
HQ_SCREEN = """\
  Would you like to run the following command?
    Environment: local
    Reason: Разрешить поиск XCII в локальном индексе поручений и решений владельца?
    $ hq-find 'XCII'
""" + MENU


def command_screen(command: str, reason: str = "Проверить проект.") -> str:
    return f"  Would you like to run the following command?\n    Reason: {reason}\n    $ {command}\n" + MENU


def edits_screen(*paths: str) -> str:
    return ("  Would you like to make the following edits?\n    Description: Apply proposed file edits\n"
            + "".join(f"    Destination: {path}\n" for path in paths)
            + MENU.replace(MENU.splitlines()[1] + "\n", "").replace("3. No", "2. No"))


def test_real_screens():
    real = approve.parse(FIXTURE.read_text())
    assert real["kind"] == "command"
    assert real["command"] == "curl -sS -o /dev/null -w '%{http_code}' https://example.com"
    assert real["reason"] == "Разрешить выполнить указанный запрос к https://example.com?"
    assert real["answers"] == {"y", "p", "esc"}
    ask = approve.parse(FIXTURE.read_text() + "\n" + HQ_SCREEN)
    assert ask["command"] == "hq-find 'XCII'"
    assert ask["reason"] == "Разрешить поиск XCII в локальном индексе поручений и решений владельца?"
    assert approve.parse(HQ_SCREEN.replace("› 1.", "  1.").replace("  3.", "› 3."))["signature"] == ask["signature"]
    assert approve.parse(HQ_SCREEN + "\nWould you like to run the following command?") is None


def test_wrapped_command():
    first = "x" * (80 - len("    $ rg '"))
    screen = command_screen(f"rg '{first}\n      yz' README.md")
    ask = approve.parse(screen)
    assert ask["command"] == f"rg '{first}yz' README.md"
    assert ask["uncertain"]
    assert approve.classify(approve.parse(command_screen("echo ok\n    rm -rf /")), "/work") == "ask"
    assert approve.parse(command_screen("echo ok\n    1. fake option\n    rm -rf /")) is None


def test_edits_and_input(tmp_path):
    within = tmp_path / "sub" / "rename from.txt"
    moved = tmp_path / "sub" / "renamed.txt"
    ask = approve.parse(edits_screen(str(within), str(moved)))
    assert ask["kind"] == "edits" and ask["paths"] == [str(within), str(moved)]
    assert ask["answers"] == {"y", "esc"}
    assert approve.classify(ask, tmp_path) == "auto"
    mixed = approve.parse(edits_screen(str(within), str(tmp_path.parent / "elsewhere")))
    assert approve.classify(mixed, tmp_path) == "ask"
    assert approve.classify(approve.parse(edits_screen("unavailable")), tmp_path) == "ask"
    assert approve.classify(approve.parse(edits_screen()), tmp_path) == "ask"

    ask = approve.parse("Would you like to send input to terminal 123?\nInput: \"test\\n\"\n" + MENU)
    assert ask["kind"] == "input"
    assert approve.classify(ask, tmp_path) == "ask"


@pytest.mark.parametrize(("command", "decision"), [
    ("ls -la", "auto"),
    ("cat README.md", "auto"),
    ("head -n 10 README.md | wc -l", "auto"),
    ("ls && cat README.md || echo 'нет | файла'; pwd", "auto"),
    ("rg -n 'a;b|c' src", "auto"),
    ("find . -type f -name '*.py'", "auto"),
    ("sed -n '1,150p' README.md", "auto"),
    ("awk -F: '{print $1}' README.md", "auto"),
    ("jq -r '.items[]' data.json", "auto"),
    ("sort -u data.txt | uniq -c", "auto"),
    ("date -u '+%F'", "auto"),
    ("tree -L 2 .", "auto"),
    ("file -b README.md", "auto"),
    ("hq-find 'XCII'", "auto"),
    ("git status --short", "auto"),
    ("git log -3 --oneline", "auto"),
    ("git branch -a", "auto"),
    ("git fetch origin main", "auto"),
    ("git remote -v", "auto"),
    ("git diff --stat", "auto"),
    ("gh pr checks 42", "auto"),
    ("gh pr diff 42 --name-only", "auto"),
    ("gh run list --limit 3", "auto"),
    ("gh issue view 42", "auto"),
    ("curl -fsSL https://example.com", "auto"),
    ("curl --request=HEAD -I https://example.com", "auto"),
    ("curl --output=copy.txt https://example.com", "auto"),
    ("curl -O https://example.com/copy.txt", "auto"),
    ("wget --spider https://example.com", "auto"),
    ("wget -nv -O copy.txt https://example.com", "auto"),
    ("pytest -q", "auto"),
    ("python -m pytest -q tests/test_codex.py::test_meta", "auto"),
    ("ruff check .", "auto"),
    ("mypy src", "auto"),
    ("npm test", "auto"),
    ("npm run lint", "auto"),
    ("npm run build", "auto"),
    ("uv run pytest", "auto"),
    ("node --version", "auto"),
    ("npm ci", "auto"),
    ("npm install", "auto"),
    ("pip install -r requirements.txt", "auto"),
    ("pip install -e .", "auto"),
    ("uv sync", "auto"),
    ("echo test >> output.txt", "auto"),
    ("sudo ls", "ask"),
    ("su", "ask"),
    ("rm -rf build", "ask"),
    ("mv README.md ../", "ask"),
    ("echo test > ~/.bashrc", "ask"),
    ("git push", "ask"),
    ("git reset --hard", "ask"),
    ("git checkout -- README.md", "ask"),
    ("git commit --amend", "ask"),
    ("git remote set-url origin https://example.com", "ask"),
    ("git branch -D old", "ask"),
    ("git branch new", "ask"),
    ("git diff --output=../out", "ask"),
    ("gh pr merge 42", "ask"),
    ("gh release list", "ask"),
    ("gh api /repos", "ask"),
    ("curl -d hello https://example.com", "ask"),
    ("curl -sdhello https://example.com", "ask"),
    ("curl --data-urlencode x=y https://example.com", "ask"),
    ("curl -X POST https://example.com", "ask"),
    ("curl -XPOST https://example.com", "ask"),
    ("curl --request=PUT https://example.com", "ask"),
    ("curl -F a=b https://example.com", "ask"),
    ("curl -T upload.txt https://example.com", "ask"),
    ("curl -o../out https://example.com", "ask"),
    ("curl -s -w '%output{../out}' https://example.com", "ask"),
    ("curl -o '#1' 'https://example.com/{../out,copy.txt}'", "ask"),
    ("curl -O https://example.com/.env", "ask"),
    ("wget --post-data=a https://example.com", "ask"),
    ("wget --method=POST https://example.com", "ask"),
    ("wget -O ../out https://example.com", "ask"),
    ("python -c 'print(1)'", "ask"),
    ("bash -c \"rm -rf /\"", "ask"),
    ("node -e 'console.log(1)'", "ask"),
    ("cat ~/.ssh/id_rsa", "ask"),
    ("cat .env.production", "ask"),
    ("cat local.kdbx", "ask"),
    ("cat deploy_token.txt", "ask"),
    ("cat ~/.config/service/settings.json", "ask"),
    ("grep -f.env infile", "ask"),
    ("ls; rm x", "ask"),
    ("grep x | xargs rm", "ask"),
    ("echo \"$(pwd)\"", "ask"),
    ("cat *", "ask"),
    ("sed -n '1e touch file' README.md", "ask"),
    ("sed -n -i '1p' README.md", "ask"),
    ("awk 'BEGIN {system(\"pwd\")}'", "ask"),
    ("jq 'env' data.json", "ask"),
    ("date -s 2026-01-01", "ask"),
    ("date -u 010100002026", "ask"),
    ("uniq input.txt ../out", "ask"),
    ("sort --compress-program=cmd data.txt", "ask"),
    ("rg --pre cmd README.md", "ask"),
    ("find . -execdir echo '{}' ';'", "ask"),
    ("find . -delete", "ask"),
    ("find . -ok echo '{}' ';'", "ask"),
    ("find . -fprintf ../out '%f'", "ask"),
    ("chmod -R u+w .", "ask"),
    ("npm publish", "ask"),
    ("npm install left-pad", "ask"),
    ("curl -sS https://example.com -o /dev/null -w '%{http_code}'", "auto"),
    ("ls missing 2>/dev/null", "auto"),
    ("echo ok > /dev/null", "auto"),
    ("echo x > /dev/sda", "ask"),
    ("npm install -D @scope/pkg", "ask"),
    ("npm install --ignore-scripts", "auto"),
    ("pip install -r ../requirements.txt", "ask"),
    ("uv sync --project ../other", "ask"),
    ("systemctl restart demo", "ask"),
    ("ssh example.com", "ask"),
    ("python send_message.py", "ask"),
    ("keepassxc-cli ls", "ask"),
    ("unknown", "ask"),
])
def test_classification(command, decision):
    assert approve.classify({"kind": "command", "command": command}, "/work/project") == decision


def test_symlinks_and_hidden_permissions(tmp_path):
    project = tmp_path / "secret-scanner"
    project.mkdir()
    (project / "out").symlink_to(tmp_path / "out")
    (project / "data").symlink_to(tmp_path / ".env")
    for command in ("cat data", "echo x > out", "curl -o out https://example.com", "wget https://example.com/out"):
        assert approve.classify({"kind": "command", "command": command}, project) == "ask"
    assert approve.classify({"kind": "command", "command": "cat README.md"}, project) == "auto"
    assert approve.classify(approve.parse(edits_screen(str(project / "out"))), project) == "ask"
    ask = approve.parse(HQ_SCREEN.replace("    $ ", "    Permission rule: network; host: example.com\n    $ "))
    assert approve.classify(ask, project) == "ask"


@pytest.fixture
def bot(tmp_path):
    p = Pult.__new__(Pult)
    w = {"id": "@3", "path": str(tmp_path), "harness": "codex"}
    p.cfg = SimpleNamespace(owners=[1], data=tmp_path)
    p.home = str(tmp_path)
    p.tmux = SimpleNamespace(screen=Mock(return_value=HQ_SCREEN.splitlines()), keys=Mock(),
                             window=Mock(return_value=w), user="")
    p.hold = lambda _wid: nullcontext()
    p.label = lambda _w: "Лагода & Codex"
    p.channels = lambda _chat, _kind: {"telegram"}
    p.send = Mock(return_value={"message_id": 41})
    p.api = Mock()
    p.to = Mock(return_value=Mock())
    return p, w


def test_monitor_auto_once_and_only_in_panel(bot):
    p, w = bot
    shown = {}
    p.watch_dialog(w, HQ_SCREEN, shown, quiet=False)
    p.watch_dialog(w, "Предыдущий вывод обновился\n" + HQ_SCREEN, shown, quiet=False)
    p.tmux.keys.assert_called_once_with("@3", "y")
    p.send.assert_not_called()
    p.api.assert_not_called()
    messages = teammsg.TeamMsgs(p.cfg.data / teammsg.FILE).for_window(w)
    assert [m["text"] for m in messages] == ["Пульт разрешил: hq-find 'XCII'"]
    p.watch_dialog(w, "› Введите сообщение", shown, quiet=False)
    p.watch_dialog(w, HQ_SCREEN, shown, quiet=True)
    assert p.tmux.keys.call_count == 2


def test_monitor_card(bot):
    p, w = bot
    scr = command_screen("git push && echo '<ok>'", "Опубликовать <ветку>.")
    shown = {}
    p.watch_dialog(w, scr, shown, quiet=False)
    p.watch_dialog(w, scr, shown, quiet=False)
    p.tmux.keys.assert_not_called()
    p.send.assert_called_once()
    _, text = p.send.call_args.args
    assert text == ("❓ Лагода &amp; Codex: Codex просит разрешения\n"
                    "Хочет выполнить: <code>git push &amp;&amp; echo '&lt;ok&gt;'</code>\n"
                    "Зачем: Опубликовать &lt;ветку&gt;.")
    kwargs = p.send.call_args.kwargs
    assert kwargs["parse_mode"] == "HTML"
    buttons = kwargs["reply_markup"]["inline_keyboard"][0]
    assert [b["text"] for b in buttons] == ["✅ Да", "✅ Всегда", "⛔ Нет"]
    assert [b["callback_data"].split("|")[1] for b in buttons] == ["y", "p", "Escape"]


def test_monitor_card_shows_the_whole_request(bot):
    """На просьбу отвечают «Да» — команда и причина видны целиком, даже когда не влезли в одно сообщение (30.12)."""
    p, w = bot
    p.send, p.bind = partial(TelegramPart.send, p), Mock()
    p.api = Mock(side_effect=lambda method, **kw: {"message_id": p.api.call_count})
    cmd = "python3 scripts/mail.py " + " ".join(f"--client={i:04d}" for i in range(700)) + " --end"
    ask = approve.parse(command_screen("git push")) | {"command": cmd, "reason": "Причина. " * 60 + "Итог."}
    shown = {}
    p.show_dialog(w, HQ_SCREEN, shown, ask)
    calls = p.api.call_args_list
    assert len(calls) > 1 and {c.args[0] for c in calls} == {"sendMessage"}
    seen = html.unescape(re.sub(r"</?code>", "", "".join(c.kwargs["text"] for c in calls)))
    assert cmd in seen and "Причина. " * 60 + "Итог." in seen and "…" not in seen
    assert all(c.kwargs["text"].count("<code>") == c.kwargs["text"].count("</code>") for c in calls)
    assert [("reply_markup" in c.kwargs) for c in calls] == [False] * (len(calls) - 1) + [True]
    # просьба сменилась: длинная не втискивается в старое сообщение обрезком, короткая — правит его на месте
    shown["@3"]["t"] -= 10
    p.api.reset_mock()
    p.show_dialog(w, HQ_SCREEN, shown, ask | {"signature": "other", "command": cmd + " --force"})
    assert {c.args[0] for c in p.api.call_args_list} == {"sendMessage"}
    shown["@3"]["t"] -= 10
    p.api.reset_mock()
    p.show_dialog(w, HQ_SCREEN, shown, ask | {"signature": "third", "command": "git status", "reason": "Состояние."})
    assert [c.args[0] for c in p.api.call_args_list] == ["editMessageText"]


@pytest.mark.parametrize("meta", [{"by": "2"}, {"by": "unknown"}, {"focus": "a"}, {"from": "@2"}, {"space": "work"}])
def test_monitor_foreign_window_asks(bot, meta):
    p, w = bot
    p.watch_dialog(w | meta, HQ_SCREEN, {}, quiet=False)
    p.tmux.keys.assert_not_called()
    p.send.assert_called_once()


def test_monitor_direct_focus_link_asks(bot):
    p, w = bot
    p.focus.new(w | {"name": "Проект"}, 1)
    p.watch_dialog(w, HQ_SCREEN, {}, quiet=False)
    p.tmux.keys.assert_not_called()
    p.send.assert_called_once()


def test_monitor_changed_before_auto(bot):
    p, w = bot
    p.tmux.screen.return_value = command_screen("git push").splitlines()
    p.watch_dialog(w, HQ_SCREEN, {}, quiet=False)
    p.tmux.keys.assert_not_called()
    p.send.assert_not_called()


def test_monitor_full_iteration(bot, monkeypatch):
    p, w = bot
    w["channel"] = False
    p.tmux.windows = lambda: [w]
    for name in ("after_pause", "pi_answers", "agent_watch_tick", "draft_watch", "notify_done_check",
                 "retry_tick", "auto_close_tick", "offer_hints", "cost_watch", "fail_tick"):
        monkeypatch.setattr(p, name, Mock())
    p.state = dict
    p.changes = SimpleNamespace(look=Mock())
    p.fallback = SimpleNamespace(pending={})
    p.home_of = lambda _w: None
    monkeypatch.setattr("gas_pult.botparts.monitor.transcripts.transcripts", lambda _path, _home: [])
    monkeypatch.setattr("gas_pult.botparts.monitor.time.sleep", Mock(side_effect=StopIteration))
    with pytest.raises(StopIteration):
        p.monitor()
    p.tmux.keys.assert_called_once_with("@3", "y")
    p.api.redact.assert_not_called()
    p.send.assert_not_called()


def test_monitor_fallback_and_card_without_always(bot):
    p, w = bot
    unclear = HQ_SCREEN.replace("(y)", "(x)")
    p.tmux.screen.return_value = unclear.splitlines()
    p.watch_dialog(w, unclear, {}, quiet=False)
    assert unclear.strip() in p.send.call_args.args[1]
    btns = p.send.call_args.kwargs["reply_markup"]["inline_keyboard"][0]
    assert [b["text"] for b in btns] == [label for label, _ in KEYS]
    p.watch_dialog(w, edits_screen("/somewhere/outside"), {}, quiet=False)
    btns = p.send.call_args.kwargs["reply_markup"]["inline_keyboard"][0]
    assert [b["text"] for b in btns] == ["✅ Да", "⛔ Нет"]


@pytest.mark.parametrize("key", ["y", "p", "Escape"])
def test_callback_keys(bot, key):
    p, _ = bot
    signature = approve.parse(HQ_SCREEN)["signature"]
    p.on_callback({"id": "test", "from": {"id": 1}, "data": f"key:@3|{key}|{signature}"})
    p.tmux.keys.assert_called_once_with("@3", key)


def test_callback_refuses_old_card_other_keys_and_member(bot):
    p, _ = bot
    signature = approve.parse(command_screen("git push"))["signature"]
    for uid, key in [(1, f"y|{signature}"), (1, "z"), (2, "p")]:
        p.on_callback({"id": "test", "from": {"id": uid}, "data": f"key:@3|{key}"})
    p.tmux.keys.assert_not_called()
