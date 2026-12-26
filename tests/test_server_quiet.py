"""Клиент ушёл посреди ответа — службе не сбой: без трассировки в журнале (T114)."""
import contextlib
import io

from gas_pult import webapp


def _call(exc):
    srv = webapp.Server.__new__(webapp.Server)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            raise exc
        except Exception:
            srv.handle_error(None, ("127.0.0.1", 1))
    return err.getvalue()


def test_client_gone_is_silent():
    for e in (BrokenPipeError(32, "Broken pipe"), ConnectionResetError(104, "reset")):
        assert _call(e) == ""


def test_real_errors_still_logged():
    assert "ValueError" in _call(ValueError("boom"))
