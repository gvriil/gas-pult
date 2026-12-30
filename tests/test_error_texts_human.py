"""T716: ошибки отправки — через errText, а не сырой e.message."""
import pathlib
import re

JS = pathlib.Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "js"


def test_no_raw_message_in_toasts():
    for name in ("hub.js", "decision.js", "inbox.js"):
        s = (JS / name).read_text(encoding="utf-8")
        assert not re.search(r"toast\((e|err)\.message", s), name
        assert not re.search(r'"(Not sent|Не отправл\w*): "\)? ?\+ ?\(?(e|err)\.message', s), name
