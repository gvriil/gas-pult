"""Владелец 20.11: чат не заканчивается. Спит, остановлен или завершён — для человека обычный чат с тихой точкой «спит»;
первое сообщение будит его само, без «Перезапустить» и «Продолжить»; не проснулся — причина и «Попробовать ещё»."""
from pathlib import Path

from webtext import read_page

WEB = Path(__file__).resolve().parents[1] / "src/gas_pult/web"
INDEX = read_page(WEB / "index.html") + (WEB / "js/projviews.js").read_text(encoding="utf-8")


def test_one_quiet_sleep_state():
    assert 'stopped: { label: "спит", cls: "s-idle s-sleep" }' in INDEX
    assert 'sleep: { label: "спит", cls: "s-idle s-sleep" }' in INDEX
    assert "💤" not in INDEX and "label: \"остановлена\"" not in INDEX


def test_no_restart_or_continue_buttons():
    assert "Перезапустить — продолжить разговор" not in INDEX
    assert "data-revive" not in INDEX
    assert "сначала «Перезапустить»" not in INDEX
    assert "Продолжить этот чат" not in INDEX
    assert 'placeholder="Напишите — чат продолжится"' in INDEX


def test_message_wakes_the_chat():
    body = INDEX[INDEX.index("async function deliver(p, restore) {"):]
    assert body.index("if (!await wakeChat(p.w))") < body.index('await api("/api/send"')
    outbox = (WEB / "js" / "outbox.js").read_text(encoding="utf-8")         # подписи состояний — там
    assert 'waking: "чат просыпается' in outbox and "Попробовать ещё" in outbox
    cards = (WEB / "js" / "cards.js").read_text(encoding="utf-8")        # карточка «не проснулся» — часть cards.js
    assert 'Разбудить снова</button>' in cards and "data-rewake" in INDEX
    assert "if (WAKING.has(id)) return WAKING.get(id);" in INDEX        # одно пробуждение на окно


def test_review_fixes():
    """Слепая проверка #344: «уже проснулся» — не провал; ждём готовности; текст не теряется; слова «спит»."""
    w = INDEX[INDEX.index("function wakeChat(id) {"):INDEX.index("const wakeOnOpen")]
    assert "catch (err) { await refresh(); if (asleep(id))" in w
    assert '["idle", "dialog", undefined].includes(' in w and "WAKE_ERR.delete(id); return true;" in w
    proj = (WEB / "js" / "projviews.js").read_text(encoding="utf-8")        # resumeWith вынесена из ядра
    r = proj[proj.index("async function resumeWith("):]
    assert r.index("catch (e)") < r.index("bg?.remove()")                    # шторка закрывается только после успеха
    c = INDEX[INDEX.index("async function loadContent() {"):INDEX.index("// Экран — контрастный терминал")]
    assert c.index('else part("cards")') < c.index("renderChat(true)")      # причина — под перепиской, а не вместо
    assert "Чат не проснулся" not in c[c.index("} catch (e) {"):]               # неё: сообщения видны (17.12)
    assert "Убрать все спящие (" in INDEX and 'label: "Продолжить", sub' not in INDEX
    assert '${vb(n("stopped"), "спит", "спят")}</span>' in INDEX
