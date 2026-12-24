"""Время у сообщения — на языке интерфейса (жучок 90c790fe: в английском интерфейсе было «вчера 02:12»)."""
from pathlib import Path

HTML = (Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web" / "index.html").read_text(encoding="utf-8")


def test_local_ts_follows_interface_language():
    i = HTML.index("const localTs = (t) => {")
    body = HTML[i:HTML.index("\n};", i)]
    assert 'LANG === "en"' in body and '"en-GB" : "ru-RU"' in body
    assert '(en ? "yesterday " : "вчера ")' in body
    assert 'toLocaleTimeString("ru-RU"' not in body
