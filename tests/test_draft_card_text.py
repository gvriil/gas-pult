"""Карточка черновика «Да / Изменить / Нет»: видно ВЕСЬ текст и что именно произойдёт, правка без потерь (владелец
26.12: «при исправлении не весь текст съедается»). Формы черновиков — как у настоящих коннекторов (mail, whatsapp,
telegram-self, tgbiz, notion), данные вымышленные."""
from pathlib import Path

from gas_pult import drafts
from gas_pult.connectors import _core

JS = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js" / "drafts.js").read_text("utf-8")


def one(tmp_path, monkeypatch, svc, action, params, summary):
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    _core.propose(svc, action, params, summary)
    got = [d for d in drafts.listing(None)["drafts"] if d["svc"] == svc]
    return got[-1]


def test_mail_over_4000_keeps_subject_box_action_and_whole_body(tmp_path, monkeypatch):
    body = "Пункт договора: оплата в срок. " * 400                                # ≈12 400 знаков (бывает до 20 000)
    summary = (f"ОТПРАВИТЬ письмо «Рабочая»: кому ira@example.org; тема «Допсоглашение №2»; "
               f"текст ({len(body)} зн.): {body[:300]}…")
    prm = {"box": "Рабочая", "from": "me@example.org", "to": ["ira@example.org"], "subject": "Допсоглашение №2",
           "body": body}
    d = one(tmp_path, monkeypatch, "mail", "send", prm, summary)
    assert d["text"] == body.strip() and d["text_cut"] is False                  # весь текст, а не 4000
    assert "ОТПРАВИТЬ письмо" in d["head"] and "Рабочая" in d["head"] and "Допсоглашение №2" in d["head"]
    assert "Пункт договора" not in d["head"]                                      # текст в шапке не дублируется
    assert d["to_id"] == "ira@example.org" and "[" not in d["to_id"]              # список адресов — строкой, без ['..']


def test_mail_draft_to_folder_says_so(tmp_path, monkeypatch):
    s = ("положить черновик в «Черновики» ящика «Рабочая»: кому a@example.org, b@example.org; тема «Т»; "
         "текст (6 зн.): Привет")
    prm = {"box": "Рабочая", "to": ["a@example.org", "b@example.org"], "subject": "Т", "body": "Привет"}
    d = one(tmp_path, monkeypatch, "mail", "draft", prm, s)
    assert "Черновики" in d["head"] and d["to_id"] == "a@example.org, b@example.org"


def test_whatsapp_keeps_name_and_shows_id(tmp_path, monkeypatch):
    text = "Условия аренды: " + "ставка 185 000 ₽. " * 100
    prm = {"chat": "79001234567@s.whatsapp.net", "text": text}
    summ = "Отправить в WhatsApp «Анна · аренда»: " + text[:300]
    d = one(tmp_path, monkeypatch, "whatsapp", "send", prm, summ)
    assert d["head"] == "Отправить в WhatsApp «Анна · аренда»"           # имя осталось, текст не продублирован
    assert d["to_id"] == "79001234567@s.whatsapp.net" and d["text"] == text.strip()


def test_telegram_self_and_tgbiz_show_target(tmp_path, monkeypatch):
    d = one(tmp_path, monkeypatch, "telegram", "send", {"chat": "@ivan_example", "text": "Увидимся в пятницу"},
            "Telegram → @ivan_example: Увидимся в пятницу")
    assert d["to_id"] == "@ivan_example" and d["text"] == "Увидимся в пятницу"
    assert d["head"].startswith("Telegram")
    prm = {"connection_id": "c1", "chat_id": 777001, "text": "Заказ отправили"}
    summ = "ответ в Telegram от имени Магазина в чат 777001: «Заказ отправили»"
    b = one(tmp_path, monkeypatch, "tgbiz", "reply", prm, summ)
    assert b["to_id"] == "777001" and "777001" in b["head"] and b["text"] == "Заказ отправили"


def test_notion_shows_action_and_page(tmp_path, monkeypatch):
    long = "Итоги встречи. " * 60
    d = one(tmp_path, monkeypatch, "notion", "append", {"page_id": "pg123", "text": long},
            f"ДОПИСАТЬ в страницу «Протокол 26.12»: {long[:300]}…")
    assert d["head"] == "ДОПИСАТЬ в страницу «Протокол 26.12»" and d["to_id"] == "pg123" and d["text"] == long.strip()


def test_over_the_limit_is_marked_cut(tmp_path, monkeypatch):
    prm = {"chat": "1@s.whatsapp.net", "text": "я" * 20500}
    d = one(tmp_path, monkeypatch, "whatsapp", "send", prm, "Отправить: я")
    assert d["text_cut"] is True and len(d["text"]) == 20000


def test_draft_without_text_still_shows_summary(tmp_path, monkeypatch):
    d = one(tmp_path, monkeypatch, "moysklad", "set_order_state", {"order": 1043, "state": "Отгружен"},
            "Заказ №1043 «Кафе у моря» → статус «Отгружен»")
    assert d["head"] == d["summary"] and d["text"] == ""


def test_card_blocks_yes_and_edit_when_not_everything_is_shown():
    assert "d.text_cut" in JS and "disabled" in JS and "«Да» и «Изменить» закрыты" in JS
    assert "Прочитать полностью" in JS and "Кому (id)" in JS


def test_edit_keeps_draft_and_never_overwrites_chat_input():
    redo = JS[JS.index("async function redo"):]
    assert "inp.value" not in JS and "$(SIM?.on" not in JS                        # поле ввода чата не трогаем
    assert redo.index('api("/api/send"') < redo.index('api("/api/drafts/no"')     # черновик снимаем ПОСЛЕ правки
    assert "Черновик остался как был" in redo and "не снялся" in redo              # правка ушла, а «Нет» упало — честно
    assert "[data-drf-cancel]" in JS and "edits.delete(key); after?.(); return;" in JS
    pick = JS[JS.index("const pick ="):JS.index("const b = e.target.closest(")]
    assert 'api("/api/drafts/no"' not in pick                                      # «Изменить» черновик не снимает


def test_identical_drafts_collapse_and_can_be_hidden_not_deleted():
    """Жалоба 94e55a80 (владелец 26.12): три одинаковых карточки, убрать нельзя."""
    assert "export function groups(" in JS and "×${d.n} одинаковых" in JS
    assert "const dupKey =" in JS and 'd.text || ""' in JS and 'd.to_id || ""' in JS   # сервис, шапка, текст, кому
    assert "data-drf-hide" in JS and "Убрать с экрана" in JS and "data-drf-unhide" in JS
    hide = JS[JS.index("const hd ="):JS.index("const more =")]
    assert "api(" not in hide                                                         # скрытие — только флаг у человека
    no = JS[JS.index("const gone = dupsOf(d)"):JS.index("toast(gone.length > 1")]
    assert no.count('api("/api/drafts/no"') == 1 and "for (const x of gone)" in no    # «Нет» снимает все одинаковые
    assert "export function cards(items = groups())" in JS                            # и в простом режиме


def test_reply_to_is_listed_so_replies_to_different_letters_are_not_merged(tmp_path, monkeypatch):
    d = one(tmp_path, monkeypatch, "mail", "send",
            {"box": "Рабочая", "to": ["ira@example.org"], "body": "Ок", "reply_to_uid": "4411"}, "ОТПРАВИТЬ письмо: Ок")
    assert d["reply_to"] == "4411"
    key = JS[JS.index("const dupKey ="):JS.index("\n", JS.index("const dupKey ="))]
    assert "d.w" in key and "d.reply_to" in key              # чат и «ответ на» разделяют одинаковый текст


def _fp(d):
    return d["fp"]


def test_fingerprint_matches_between_draft_and_its_outcome_without_leaking_text(tmp_path, monkeypatch):
    """Итог «Да» сверяется по отпечатку с сервера: на другом устройстве тоже; текст в recent не попадает."""
    secret = "Секретный текст письма 12345"
    d = one(tmp_path, monkeypatch, "mail", "send", {"box": "Р", "to": ["a@example.org"], "body": secret},
            f"ОТПРАВИТЬ: {secret}")
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    f = next(tmp_path.glob("mail/*.json"))
    f.rename(f.with_suffix(".done"))                                              # успех
    r = drafts.listing(None)
    assert r["drafts"] == [] and r["recent"][0]["state"] == "done"
    assert r["recent"][0]["fp"] == _fp(d) and "text" not in r["recent"][0]         # тот же ключ; полного текста нет


def test_outcome_states_decide_the_card():
    gate = JS[JS.index("const sentOf ="):JS.index("const again")]
    assert '"done"' in gate and '"running"' in gate and "failed" not in gate        # сбой/истекло — обычная карточка
    assert "localStorage" not in gate and "okeys" not in JS and "markOk" not in JS  # текст и итог в браузере не копятся
    assert "sent: sentOf(g[0])" in JS                                              # итог — с сервера, любое устройство
    assert "Такое уже отправлено" in JS and "Такое уже выполняется" in JS
    assert "data-drf-rest" in JS and "Убрать остальные" in JS
    stale = JS[JS.index("const sentOf ="):JS.index("const again")]
    assert 'x.state === "stale"' in stale and 'isStale(r) ? "stale"' in stale     # завис — не «выполняется»
    assert "Итог неизвестен — проверьте, ушло ли" in JS
    assert 'd.sent === "running" ? \'<button' in JS                                 # у running — только «Убрать»
    assert "again.add(keyOf(d))" in JS and "Точно отправить ещё раз?" in JS
    assert JS.index("again.has(keyOf(d))") < JS.index("await yes(d)")  # повтор после «done» — со вторым вопросом


def test_failed_and_expired_stay_ordinary_cards(tmp_path, monkeypatch):
    d = one(tmp_path, monkeypatch, "mail", "send", {"to": ["a@example.org"], "body": "Привет"}, "ОТПРАВИТЬ: Привет")
    monkeypatch.setenv("GAS_CONFIRM_DIR", str(tmp_path))
    f = next(tmp_path.glob("mail/*.json"))
    f.rename(f.with_suffix(".failed"))
    r = drafts.listing(None)
    assert r["recent"][0]["state"] == "failed" and r["recent"][0]["fp"] == _fp(d)
    # в JS failed не даёт sent: карточка остаётся обычной, с «Да»
    assert 'x.state === "done" || x.state === "running"' in JS


def test_hide_says_it_is_on_this_device_only():
    assert "на этом устройстве" in JS and "Убрать с экрана (на этом устройстве)" in JS
