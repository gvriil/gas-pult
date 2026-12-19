"""Почта: подключение через шлюз (``connect``) и честное «письмо не ушло» на экране входа."""
import socket
import ssl

from gas_pult import emailcode
from gas_pult.people import People

SMTP = {"host": "mail.example.test", "user": "pult@example.test", "password": "x"}


def test_connect_default_empty():
    assert emailcode.smtp_settings(SMTP).connect == ""
    assert emailcode.smtp_settings({**SMTP, "connect": " 192.0.2.1 "}).connect == "192.0.2.1"


def test_send_connects_to_gateway_but_checks_host(monkeypatch):
    seen = {}

    def fake_conn(addr, timeout=None, source_address=None):
        seen["addr"] = addr
        return object()

    class Ctx:
        def wrap_socket(self, sock, server_hostname=None):
            seen["sni"] = server_hostname
            raise OSError("стоп: дальше сети нет")

    monkeypatch.setattr(socket, "create_connection", fake_conn)
    monkeypatch.setattr(ssl, "create_default_context", lambda: Ctx())
    smtp = emailcode.smtp_settings({**SMTP, "connect": "192.0.2.1"})
    try:
        emailcode.send(smtp, emailcode.message(smtp, "a@b.test", "т", "т"))
    except OSError:
        pass
    assert seen == {"addr": ("192.0.2.1", 465), "sni": "mail.example.test"}


def test_send_without_connect_uses_host(monkeypatch):
    seen = {}

    class Fake:
        def __init__(self, host, port, **kw):
            seen["host"] = host
            raise OSError("стоп")

    monkeypatch.setattr(emailcode.smtplib, "SMTP_SSL", Fake)
    smtp = emailcode.smtp_settings(SMTP)
    try:
        emailcode.send(smtp, emailcode.message(smtp, "a@b.test", "т", "т"))
    except OSError:
        pass
    assert seen["host"] == "mail.example.test"


class Clock:
    t = 1_000.0

    def __call__(self):
        return self.t


def test_down_after_failed_send_same_for_any_address(tmp_path):
    clock = Clock()
    people = People(tmp_path / "p.json", [1])
    s = emailcode.Service(SMTP, people, tmp_path / "c.json", key=b"k" * 32, clock=clock, background=False)
    assert s.down() is False

    def boom(smtp, msg):
        raise TimeoutError

    s.sender = boom
    s.login_start("nobody@example.test")      # чужой адрес — письма нет, флаг не трогаем
    assert s.down() is False
    s.deliver("ivan@example.test", "т", "т")
    assert s.down() is True
    clock.t += 700                              # старая беда не висит вечно
    assert s.down() is False
    s.fail_at = clock.t
    s.sender = lambda smtp, msg: None
    s.deliver("ivan@example.test", "т", "т")
    assert s.down() is False


def test_config_with_connect_loads_and_emailcode_sees_it(monkeypatch, tmp_path):
    from gas_pult import config
    d = tmp_path / "cfg"
    d.mkdir()
    monkeypatch.setenv("GAS_PULT_CONFIG_DIR", str(d))
    (d / "token").write_text("1:T")
    (d / "config.toml").write_text('owners = [1]\n\n[email]\nhost = "mail.example.test"\nuser = "a@example.test"\n'
                                   'connect = "192.0.2.1"\n')
    cfg = config.load()
    assert cfg.email["connect"] == "192.0.2.1"
    smtp = emailcode.smtp_settings(cfg.email, {"smtp": "x"})
    assert smtp.connect == "192.0.2.1" and smtp.host == "mail.example.test"
