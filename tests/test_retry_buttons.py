"""T717: у сбоя загрузки «Поручений» и «Подключений» есть «Повторить», у карточки сбоя сервиса — «Проверить»."""
import pathlib

WEB = pathlib.Path(__file__).resolve().parents[1] / "src" / "gas_pult" / "web"


def read(p):
    return (WEB / p).read_text(encoding="utf-8")


def test_retry_everywhere():
    t = read("js/tasks.js")
    assert "data-trk-retry" in t and "const trkLoad" in t
    s = read("js/spaceviews.js")
    assert 'data-retry="1"' in s and 'label: "Повторить", run: () => loadMcp(true)' in s
    assert 'data-recheck="1"' in read("js/connections.js")
    assert "[data-recheck]" in read("index.html")
