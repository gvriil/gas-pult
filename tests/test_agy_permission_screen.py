"""Живой экран запроса разрешения Antigravity (снят 26.12 в тестовом окне, режим accept-edits, agy 1.6.4) → карточка
панели (ac2289e8: «терминал несогласован с чатом»). Фикстура — реальный вид экрана, а не придуманный."""
from gas_pult import humanize

SCREEN = """\
  Ran (echo probe2 > /tmp/t-agy-probe2.txt && rm /tmp/...) (ctrl+o to expand)

Command
────────────────────────────────────────────────────────────────────────────────

Requesting permission for:
   echo probe2 > /tmp/t-agy-probe2.txt && rm /tmp/t-agy-probe2.txt

Run this command?
> 1. Yes, run command
  2. Yes, and always allow in this conversation for commands that start with 'rm
/tmp/t-agy-probe2.txt'
  3. Yes, and always allow for commands that start with 'rm /tmp/t-agy-
probe2.txt' (Persist to settings.json)
  4. No, cancel

  ↑/↓ Navigate · tab Amend · ctrl+g edit/expand command
esc to cancel   accept-edits · Gemini Neon · high · ⚑ 1 needs you · alt+[ agents
""".splitlines()


def test_live_agy_permission_screen_becomes_a_card():
    ask = humanize.parse(SCREEN, target=True)
    assert ask and ask["kind"] == "bash" and ask["known"] is True
    assert "компьютере" in ask["title_ru"]
    keys = [o["key"] for o in ask["options"]]
    assert keys[:4] == ["yes", "yes-session", "yes-always", "no"]
    assert [o["send"].get("n") for o in ask["options"] if o["key"].startswith("yes")] == ["1", "2", "3"]
    assert "echo probe2" in ask.get("target", "")                      # что именно разрешаем — видно человеку
