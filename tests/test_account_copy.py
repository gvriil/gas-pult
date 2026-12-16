"""Смена аккаунта или поставщика в том же чате (16.12): второй вопрос Claude Code, копия разговора — тот же чат, подпись
модели — по нынешнему поставщику. Ни сети, ни tmux, ни настоящего claude; образцы экранов сняты со стенда без сети."""

import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from gas_pult import chatlog, humanize, models, projects, tmux, transcripts
from gas_pult.botparts.base import AwaitsChoice
from gas_pult.botparts.windows import WindowsPart
from gas_pult.panel.sessions import SessionsPart
from gas_pult.routes import sessions as routes

SCREENS = Path(__file__).parent / "fixtures/cc_screens"
FIRST, SECOND, TO_KEY, AUTO = ((SCREENS / f"{n}.txt").read_text(encoding="utf-8") for n in
                               ("account", "account_copy", "account_key", "automode"))
OLD_OWNER, NEW_OWNER, KEY = "aaaaaaaa-1", "bbbbbbbb-2", "ANTHROPIC_AUTH_TOKEN"


def by_key(screen):
    ask = humanize.parse(screen)
    return ask, {o["key"]: o for o in ask["options"]}


# ---------- экраны ----------
def test_second_question_is_known_and_never_answers_go_back():
    """Раньше второй экран был «незнакомым»: «Разрешить» нажимало Enter на «Go Back», человек ходил по кругу."""
    ask, opt = by_key(SECOND)
    assert ask["kind"] == "account-copy" and ask["known"]
    assert opt["account-share"]["send"] == {"text": "Continue"} and opt["account-back"]["send"] == {"text": "Go Back"}
    assert not any(o["send"] in ({"key": "Enter"}, {"key": "Escape"}) for o in ask["options"])


def test_consent_is_shown_before_the_button():
    """Что именно разрешает человек — рядом с кнопкой, без адреса почты. Сам пульт не соглашается."""
    ask, opt = by_key(SECOND)
    note = opt["account-share"]["note_ru"]
    assert "история" in note and "файлы" in note and "администраторы" in note
    assert "example.com" not in json.dumps(ask, ensure_ascii=False)


def test_subscription_to_key_has_the_copy_button():
    """Подписка → ключ поставщика: в пункте не почта, а «API key (…)» — раньше оставалась одна кнопка «Выйти»."""
    ask, opt = by_key(TO_KEY)
    assert ask["kind"] == "account"
    assert opt["account-copy"]["send"] == {"text": "Copy to API key (ANTHROPIC_AUTH_TOKEN) and continue"}


@pytest.mark.parametrize("screen", [FIRST, SECOND, TO_KEY])
def test_both_questions_are_dialogs_for_the_status(screen):
    assert humanize.DIALOG.search(screen)


def test_unknown_menu_without_numbers_does_not_guess():
    menu = " Something happened\n\n  Retry later\n❯ Go Back\n\n Enter to confirm · Esc to cancel"
    ask = humanize.parse(menu)
    assert ask["kind"] == "choose" and not ask["known"] and [o["key"] for o in ask["options"]] == ["details"]
    ask = humanize.parse(menu.replace("Retry later", "Continue anyway"))
    assert {o["key"]: o["send"] for o in ask["options"]}["allow"] == {"text": "Continue anyway"}


# ---------- меню «авторежим для всех сессий» (стенд 16.12) ----------
@pytest.mark.parametrize("screen", [FIRST, SECOND, TO_KEY, AUTO,
                                    AUTO.replace("enter to confirm · esc to decline",
                                                 "Not answered yet · ↑/↓ to choose · esc to decline")])
def test_text_is_never_typed_into_a_menu(screen):
    """Раньше «❯» в меню принимали за поле ввода: текст человека вставлялся, и Enter мог согласиться за него."""
    pressed = []
    part = WindowsPart.__new__(WindowsPart)
    part.tmux = SimpleNamespace(window=lambda wid: {"id": wid, "harness": "claude"}, keys=lambda *a: pressed.append(a),
                                screen=lambda wid, n=40: screen.splitlines())
    with pytest.raises(AwaitsChoice):
        part.ready_for_text("@1", limit=2)
    assert pressed == [] and humanize.DIALOG.search(screen)


def test_auto_mode_for_everyone_is_the_owners_decision():
    ask, opt = by_key(AUTO)
    assert ask["kind"] == "automode" and ask["selected"] == "automode-yes"
    assert opt["automode-yes"]["level"] == 2 and opt["automode-no"]["level"] == 1
    yes = opt["automode-yes"]["send"]["text"]

    def handler(role, focused):
        panel = SimpleNamespace(tmux=SimpleNamespace(screen=lambda wid, n: AUTO.splitlines()))
        return SimpleNamespace(panel=panel, focused=focused, who=lambda: ("x", role, 7))
    for role, focused in (("member", None), ("admin", None), ("owner", "ссылка")):
        for pick in ({"text": yes}, {"key": "Enter"}):
            with pytest.raises(PermissionError):
                routes.owner_decides(handler(role, focused), {"id": "@1"}, **pick)
        routes.owner_decides(handler(role, focused), {"id": "@1"}, text=opt["automode-no"]["send"]["text"])
    routes.owner_decides(handler("owner", None), {"id": "@1"}, key="Enter")


def test_pick_goes_to_the_journal_without_the_address():
    ask = humanize.parse(FIRST)
    rec = chatlog.pick_fields(ask, text="Copy to second@example.com and continue")
    assert rec["opt"] == "Скопировать и продолжить" and "example.com" not in json.dumps(rec)


def test_select_prefers_the_menu_item_over_the_same_word_above():
    """Слово «Continue» есть и в переписке над меню: пункт — точная строка снизу."""
    screen, pressed = SECOND.splitlines(), []

    def keys(wid, *k):
        pressed.extend(k)
        if k == ("Up",):                                  # ❯ переехал на «Continue»
            screen[:] = [x.replace("❯ Go Back", "  Go Back").replace("    Continue", "  ❯ Continue") for x in screen]

    part = SimpleNamespace(tmux=SimpleNamespace(screen=lambda wid, n: list(screen), keys=keys),
                           pult=SimpleNamespace(hold=lambda wid: __import__("contextlib").nullcontext()))
    SessionsPart.select(part, {"id": "@1", "harness": "claude"}, "Continue")
    assert pressed == ["Up", "Enter"]


# ---------- копия разговора — тот же чат ----------
def journal(tmp_path, sid, owner, forked="", extra=()):
    d = transcripts.project_dir(str(tmp_path / "shop"))
    d.mkdir(parents=True, exist_ok=True)
    msg = {"type": "user", "uuid": str(uuid.uuid4()), "message": {"role": "user", "content": "привет"}}
    if forked:
        msg["forkedFrom"] = {"sessionId": forked, "messageUuid": msg["uuid"]}
    rows = [{"type": "session-owner", "accountUuid": owner, "sessionId": sid}, msg, *extra]
    text = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)
    (d / f"{sid}.jsonl").write_text(text, encoding="utf-8")
    return sid


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "projects")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    return tmp_path


def test_copy_branch_and_clear_are_told_apart(home):
    old = journal(home, str(uuid.uuid4()), OLD_OWNER)
    path = str(home / "shop")
    assert transcripts.account_copy(path, old, journal(home, str(uuid.uuid4()), NEW_OWNER, forked=old))
    assert transcripts.account_copy(path, old, journal(home, str(uuid.uuid4()), KEY, forked=old))
    assert not transcripts.account_copy(path, old, journal(home, str(uuid.uuid4()), OLD_OWNER, forked=old))   # /branch
    assert not transcripts.account_copy(path, old, journal(home, str(uuid.uuid4()), NEW_OWNER))               # /clear
    alien = journal(home, str(uuid.uuid4()), NEW_OWNER, forked=str(uuid.uuid4()))                  # копия другого чата
    assert not transcripts.account_copy(path, old, alien)
    assert not transcripts.account_copy(path, old, old) and not transcripts.account_copy(path, "", old)


def test_owner_reads_the_last_record(home):
    sid = journal(home, str(uuid.uuid4()), OLD_OWNER, extra=[
        {"type": "user", "message": {"content": 'в тексте тоже "session-owner"'}},
        {"type": "session-owner", "accountUuid": NEW_OWNER}, {"type": "user", "message": {"content": "конец"}}])
    f = transcripts.current(str(home / "shop"), None, sid)
    assert transcripts.owner(f) == NEW_OWNER and transcripts.owner(f, first=True) == OLD_OWNER
    f.write_text("")
    assert transcripts.owner(f) == ""


class Panel(SessionsPart):
    """Ровно то, что нужно ``follow_sid``: настоящий ``projects.json``, записанные вызовы ссылок и tmux."""

    def __init__(self, root):
        self.projects = projects.Store(root / "projects.json", str(root))
        self.cfg, self._proj, self.moved, self.sets = SimpleNamespace(data=root), (0.0, {}), [], []
        self.focus = SimpleNamespace(adopt_copy=lambda a, b, r=(): self.moved.append((a, b, list(r))))
        self.tmux = SimpleNamespace(set_sid=lambda wid, sid: self.sets.append((wid, sid)))
        self.pult = SimpleNamespace(home_of=lambda w: None)

    def project_data(self, *a, **kw):
        return self.projects.read()


def live(home, tag, sid, **kw):
    return {"id": "@1", "path": str(home / "shop"), "harness": "claude", "tag": tag, "sid": sid, "live": True, **kw}


def test_account_copy_keeps_the_chat(home):
    """T03: человек подтвердил копию — номер чата, название и ссылка те же, журнал прежнего аккаунта на месте."""
    old = journal(home, str(uuid.uuid4()), OLD_OWNER)
    new = journal(home, str(uuid.uuid4()), NEW_OWNER, forked=old)
    panel = Panel(home)
    panel.projects.set_chat(old, "", title="Мелкие задачи")
    cid = projects.chat_id_of(panel.projects.read(), old)
    assert panel.follow_sid(live(home, old, new, focus="r1 r2"), [], None) == new
    d = panel.projects.read()
    assert projects.chat_id_of(d, new) == cid and projects.canonical_sid(d, old) == new
    assert d["sessions"][new]["title"] == "Мелкие задачи"
    assert panel.moved == [(old, new, ["r1", "r2"])] and panel.sets == [("@1", new)]
    assert transcripts.current(str(home / "shop"), None, old).is_file()


def test_new_conversation_after_clear_is_another_chat(home):
    old = journal(home, str(uuid.uuid4()), OLD_OWNER)
    new = journal(home, str(uuid.uuid4()), OLD_OWNER)
    panel = Panel(home)
    assert panel.follow_sid(live(home, old, new), [], None) == new
    assert panel.moved == [] and "replaced_by" not in (panel.projects.read()["sessions"].get(old) or {})


# ---------- подпись модели ----------
@pytest.mark.parametrize("profile,name,ok", [
    ("claude", "Opus 5.5", True), ("claude", "claude-sonnet-5-5", True), ("claude", "", True),
    ("claude", "moonshotai/kimi-k2.7-code", False), ("claude", "glm-5.3[1m]", False),
    ("openrouter", "moonshotai/kimi-k2.7-code", True), ("openrouter", "Opus 5.5", False),
    ("openrouter", "anthropic/claude-sonnet-5.5", True), ("zai", "glm-5.3[1m]", True),
    ("zai", "deepseek-v4-pro", False),
    ("deepseek", "deepseek-v4-pro[1m]", True), ("deepseek", "deepseek/deepseek-v4.1-flash", False),
    ("gigachat", "GigaChat-2-Max", True), ("gigachat", "Opus 5.5", False)])
def test_model_fits_its_provider(profile, name, ok):
    assert models.fits(profile, name) is ok


def shown(w, snap=None, journal_model=""):
    part = SimpleNamespace(model_of=lambda *a: journal_model)
    return SessionsPart.shown_model(part, {"path": "/p", "harness": "claude", **w}, {}, snap, "", "r", None, "s")


def test_window_on_claude_is_not_signed_kimi():
    """T24: процесс — подписка Claude, а последний ответ журнала — Kimi. Раньше подпись была «Kimi»."""
    assert shown({"profile": "claude", "asked": "sonnet"}, journal_model="moonshotai/kimi-k2.7-code") == "sonnet"
    stale = {"model": "moonshotai/kimi-k2.7-code", "model_id": "moonshotai/kimi-k2.7-code"}
    assert shown({"profile": "claude", "asked": "claude-opus-5-5"}, stale) == "Opus 5.5"
    assert shown({"profile": "claude", "asked": ""}, stale) == ""


def test_provider_window_shows_its_own_model():
    assert shown({"profile": "zai", "asked": ""}, journal_model="Opus 5.5") == "glm-5.3[1m]"
    assert shown({"profile": "zai", "asked": ""}, journal_model="glm-5.3-flash") == "glm-5.3-flash"
    assert shown({"profile": "openrouter"}, {"model": "Sonnet 5.5", "model_id": "anthropic/claude-sonnet-5.5"}) \
        == "Sonnet 5.5"


def test_model_from_command_line():
    assert tmux.model_arg(["claude", "--model", "sonnet", "--resume", "x"]) == "sonnet"
    assert tmux.model_arg(["claude", "--model=opus"]) == "opus" and tmux.model_arg(["claude"]) == ""
