"""T688: тестам запрещены запросы наружу (conftest.no_external_network); локальный 127.0.0.1 работает."""
import socket
import urllib.request

import pytest
from conftest import ExternalNetworkBlocked


def test_resolving_external_host_is_blocked_with_clear_message():
    with pytest.raises(ExternalNetworkBlocked, match=r"api\.telegram\.org") as e:
        urllib.request.urlopen("https://api.telegram.org/bot123:SECRET/getMe", timeout=1)
    assert "SECRET" not in str(e.value) and "123:" not in str(e.value)


def test_connecting_to_external_ip_is_blocked():
    s = socket.socket()
    try:
        with pytest.raises(ExternalNetworkBlocked, match=r"203\.0\.113\.7:443"):
            s.connect(("203.0.113.7", 443))
    finally:
        s.close()


def test_loopback_still_works():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.create_connection(("127.0.0.1", srv.getsockname()[1]), timeout=2)
    c.close()
    srv.close()
