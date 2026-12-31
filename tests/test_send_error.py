"""Ошибка отправки — у поля ввода: текст ответа сервера и «Повторить»; текст в поле не теряется."""

from pathlib import Path

_SIMPLE = (Path(__file__).resolve().parents[1] / "src/gas_pult/web/js/simple.js").read_text(encoding="utf-8")   # T752

WEB = Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8") + _SIMPLE
NEWCHAT = (WEB / "js" / "newchat.js").read_text(encoding="utf-8")
CARDS = (WEB / "js" / "cards.js").read_text(encoding="utf-8")       # строка ошибки — часть по требованию (размер ядра)


def test_simple_send_shows_error_line_with_retry():
    body = INDEX.split("async function sSend()", 1)[1].split("function sNudge", 1)[0]
    retry = "sendError(e, () => (w === SIM.w ? sSend() : sQueue(w, text)), true)"
    assert retry in body and "t.value = text" in body        # текст вернулся в поле
    fn = CARDS.split("function sendError", 1)[1].split("\n}\n", 1)[0]
    assert "textContent = msg" in fn and "se-retry" in fn and "${msg}" not in fn           # текст — не HTML


def test_new_chat_error_is_not_a_toast():
    send = NEWCHAT.split("export async function send()", 1)[1].split("\n}\n", 1)[0]
    assert "sendError(e, send)" in send and "Не вышло" not in send


def test_create_chat_sheets_show_server_text():
    sheets = (WEB / "js" / "sheets.js").read_text(encoding="utf-8")
    assert "failText(e, T(" in sheets and "function failText(" in INDEX               # sProjects — в sheets.js
    assert ".send-err" in (WEB / "css" / "components.css").read_text(encoding="utf-8")
