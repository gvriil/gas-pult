"""#987 (20.12): мосты ставятся и обновляются сами; причина отказа WhatsApp — человеческим текстом; ложные тревоги
«Состояние подключений» (отказ человека, двойные строки, английские ошибки)."""

import json

import pytest

from gas_pult import connhealth as ch
from gas_pult import messengers as M
from gas_pult.messengers import install, wa


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_MSG_DIR", str(tmp_path / "msg"))
    monkeypatch.setenv("GAS_MSG_NODE", "/usr/bin/true")


def fake_baileys(version):
    d = M.baileys_dir() / "node_modules" / "@whiskeysockets" / "baileys"
    d.mkdir(parents=True)
    (d / "package.json").write_text(json.dumps({"version": version}))


def test_old_baileys_is_updated_automatically(monkeypatch):
    fake_baileys("7.0.0-rc14")                                  # боевая копия 20.12: WhatsApp отклоняет (405)
    assert M.need_install("whatsapp") is None and install.outdated("whatsapp")
    ran = []

    def fake_run(cmd, cwd, timeout, what):
        ran.append(cmd)
        (M.baileys_dir() / "node_modules" / "@whiskeysockets" / "baileys" / "package.json").write_text(
            json.dumps({"version": M.BAILEYS.rsplit("@", 1)[1]}))
    monkeypatch.setattr(install, "_run", fake_run)
    monkeypatch.setattr(M, "stop", lambda svc: None)
    assert install.ensure("whatsapp") is True and M.BAILEYS in ran[0]
    assert not install.outdated("whatsapp") and install.ensure("whatsapp") is False


def test_missing_baileys_is_installed_not_shown_as_command(monkeypatch):
    assert M.need_install("whatsapp")["what"].startswith("Baileys")
    monkeypatch.setattr(install, "_run", lambda *a, **k: fake_baileys(M.BAILEYS.rsplit("@", 1)[1]))
    monkeypatch.setattr(M, "stop", lambda svc: None)
    install.ensure("whatsapp")
    assert M.need_install("whatsapp") is None and M.BAILEYS.endswith("7.2.4")


def test_whatsapp_close_reason_is_human():
    assert "версию клиента" in wa.why_closed("405") and "отвязал" in wa.why_closed("401")
    assert "код 999" in wa.why_closed("999") and "нет связи" not in wa.why_closed("405")


def call(err, text):
    return (err, text)


def test_human_refusal_is_not_a_connection_failure(tmp_path):
    assert ch.NOT_BROKEN.search("The user doesn't want to proceed with this tool use. The tool use was rejected")
    assert not ch.NOT_BROKEN.search("401 Unauthorized")


def test_english_errors_are_not_shown_to_people():
    assert ch.ru_error("### Error TimeoutError: browserBackend.callTool: Timeout 30000ms") == \
        "инструмент не ответил вовремя (таймаут)"
    assert "журнале" in ch.ru_error("Some English failure text")
    assert ch.ru_error("не удалось войти") == "не удалось войти"


def test_one_row_per_service_and_gateway_wins_over_old_failure(tmp_path):
    t = [1_000_000.0]
    h = ch.Health(tmp_path, clock=lambda: t[0], sleep=lambda s: None)
    h.register("mail", "claude")
    h.register("mail", "gateway")
    st = h.state()
    st["conns"]["claude:mail"].update(status="failed", last_check=t[0] - 5 * 86400)   # пять дней назад
    h._save(st)
    rows = [r for r in h.listing() if r["service"] == "mail"]
    assert len(rows) == 1 and rows[0]["status"] != "failed"
