"""#987 (20.12): мосты ставятся и обновляются сами; причина отказа WhatsApp — человеческим текстом; ложные тревоги
«Состояние подключений» (отказ человека, двойные строки, английские ошибки)."""

import json
import re
from pathlib import Path

import pytest

from gas_pult import connhealth as ch
from gas_pult import messengers as M
from gas_pult.messengers import install, wa


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GAS_MSG_DIR", str(tmp_path / "msg"))
    monkeypatch.setenv("GAS_MSG_NODE", "/usr/bin/true")


def packages(d):
    (d / "node_modules/@whiskeysockets/baileys").mkdir(parents=True)


def old_set():
    """Папка моста с прежним набором пакетов (боевая копия 20.12: WhatsApp отклоняет её кодом 405)."""
    packages(d := M.baileys_dir())
    (d / "package-lock.json").write_text("прежний")
    return d


@pytest.fixture
def npm(monkeypatch):
    """Подделка npm: ``npm.fail`` — чем ответить вместо установки; ``npm.ran`` — что запускали."""
    class Npm:
        fail, ran = None, []

        def __call__(self, cmd, cwd, timeout, what):
            assert cwd != M.baileys_dir()                       # рядом, а не поверх папки, из которой работает мост
            self.ran = [*self.ran, cmd[1:]]
            if self.fail:
                raise self.fail
            packages(cwd)
    monkeypatch.setattr(install, "_run", fake := Npm())
    monkeypatch.setattr(M, "stop", lambda svc: None)
    return fake


def test_old_set_is_replaced_by_the_locked_one(npm):
    d = old_set()
    assert M.need_install("whatsapp") is None and install.outdated("whatsapp")
    assert install.ensure("whatsapp") is True
    assert npm.ran[0][0] == "ci" and "--ignore-scripts" in npm.ran[0]
    assert (d / "package-lock.json").read_bytes() == (M.WA_NODE / "package-lock.json").read_bytes()
    assert (d.with_name("node.prev") / "package-lock.json").read_text() == "прежний"     # из неё могут работать другие
    assert install.ensure("whatsapp") is False and len(npm.ran) == 1
    assert sorted(x.name for x in d.parent.iterdir()) == ["node", "node.prev"]           # временных папок не осталось
    (d / "package-lock.json").write_text("снова другой")                                  # второе обновление подряд
    assert install.ensure("whatsapp") is True and not install.outdated("whatsapp")


def test_missing_baileys_is_installed_not_shown_as_command(npm):
    assert M.need_install("whatsapp")["what"].startswith("Baileys")
    assert install.ensure("whatsapp") is True and M.need_install("whatsapp") is None


@pytest.mark.parametrize("fail", [M.NotInstalled("нет сети"), OSError(28, "нет места")])
def test_failed_update_leaves_the_working_bridge(npm, fail, capsys):
    d, npm.fail = old_set(), fail
    assert install.ensure("whatsapp") is False and "нет " in capsys.readouterr().err
    assert M.need_install("whatsapp") is None and (d / "package-lock.json").read_text() == "прежний"


def test_failed_first_install_says_why(npm):
    npm.fail = M.NotInstalled("нет сети")
    with pytest.raises(M.NotInstalled, match="нет сети"):
        install.ensure("whatsapp")
    assert M.need_install("whatsapp") and not M.baileys_dir().exists()


def test_lock_is_exact_and_matches_the_code():
    asked = json.loads((M.WA_NODE / "package.json").read_text())
    lock = json.loads((M.WA_NODE / "package-lock.json").read_text())["packages"]
    assert lock.pop("")["dependencies"] == asked["dependencies"]            # иначе npm ci откажется ставить
    name, version = M.BAILEYS.rsplit("@", 1)
    assert asked["dependencies"][name] == lock[f"node_modules/{name}"]["version"] == version
    for at, p in lock.items():                                              # всё — из npm и с контрольной суммой
        assert p["resolved"].startswith("https://registry.npmjs.org/") and p["integrity"].startswith("sha512-"), at
    bridge = Path(M.__file__).with_name("wa_bridge.mjs").read_text(encoding="utf-8")
    assert set(re.findall(r'import\("([^"]+)"\)', bridge)) == set(asked["dependencies"])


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
