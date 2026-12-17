"""Документ, который прислал человек, прочитает любая модель: текст извлекает пульт (doctext.py; P0 16.12, T16)."""

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from gas_pult import chat_trash, context, doctext, drive_inbox, models, secrets_guard, transcripts, uploads, webapp
from gas_pult.config import Config
from gas_pult.conversation import Row

CHAT, OTHER = "0cf4a7d2-3b1e-4f5a-9c86-2d7e8f901a2b", "1df5b8e3-4c2f-4a6b-8d97-3e8f9a012b3c"
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def archive(f: Path, parts: dict[str, str]) -> Path:
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return f


def docx(f: Path, head: str = "Договор № 77") -> Path:
    p = lambda t: f'<w:p><w:r><w:t xml:space="preserve">{t}</w:t></w:r></w:p>'                  # noqa: E731
    cell = lambda t: f"<w:tc>{p(t)}</w:tc>"                                                     # noqa: E731
    rows = "".join(f"<w:tr>{cell(a)}{cell(b)}</w:tr>" for a, b in (("Товар", "Цена"), ("Плитка", "1 200 ₽")))
    return archive(f, {"word/document.xml": f"""<?xml version="1.0"?><w:document {W}><w:body>{p(head)}{
        p("Стороны &amp; сроки")}<w:tbl>{rows}</w:tbl>{p("Подпись")}</w:body></w:document>"""})


def xlsx(f: Path) -> Path:
    one = ('<row r="1"><c r="A1" t="s"><v>1</v></c><c r="B1" s="3"/><c r="C1"><v>42</v></c></row>',
           '<cols><col min="1"/>')
    two = ('<row r="2"><c r="A2" t="s"><v>0</v></c><c r="B2"><f>SUM(1,2)</f><v>1240000</v></c>'
           '<c r="D2" t="inlineStr"><is><t>план</t></is></c></row>', "<cols>")
    return archive(f, {
        "xl/workbook.xml": '<workbook xmlns:r="r"><sheets><sheet name="Итоги" sheetId="1" r:id="rId2"/>'
                           '<sheet name="Склад" sheetId="2" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
                                      '<Relationship Target="/xl/worksheets/sheet2.xml" Id="rId2"/></Relationships>',
        "xl/sharedStrings.xml": "<sst><si><t>Выручка</t></si><si><r><t>Код </t></r><r><t>К-17</t></r></si></sst>",
        **{f"xl/worksheets/sheet{n}.xml": f"<worksheet>{cols}</cols><sheetData>{rows}</sheetData></worksheet>"
           for n, (rows, cols) in enumerate((one, two), 1)}})


def pdf(f: Path, lines: list[str]) -> Path:
    body = "BT /F1 12 Tf 40 700 Td " + " ".join(f"({x}) Tj 0 -16 Td" for x in lines) + " ET"
    objs = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
            "<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 760]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            f"<</Length {len(body)}>>stream\n{body}\nendstream", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, at = "%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{n} 0 obj{o}endobj\n"
    table = "".join(f"{x:010d} 00000 n \n" for x in at)
    end = f"xref\n0 6\n0000000000 65535 f \n{table}trailer<</Size 6/Root 1 0 R>>\nstartxref\n{len(out)}\n%%EOF"
    f.write_bytes((out + end).encode())
    return f


def test_office_files_become_text(tmp_path):
    text, how = doctext.extract(docx(tmp_path / "договор.docx"))
    assert "Договор № 77\nСтороны & сроки" in text and "Плитка | 1 200 ₽" in text and text.endswith("Подпись")
    assert how == "Извлечён без изменений"
    text, _ = doctext.extract(xlsx(tmp_path / "отчёт.xlsx"))                       # порядок листов — как в книге
    assert text == ("--- лист «Итоги» ---\nA2=Выручка | B2=1240000 | D2=план\n\n"
                    "--- лист «Склад» ---\nA1=Код К-17 | C1=42")
    slides = {f"ppt/slides/slide{n}.xml": f"<p:sld><a:p><a:t>Слайд {n}</a:t></a:p></p:sld>" for n in (1, 10, 2)}
    text, _ = doctext.extract(archive(tmp_path / "план.pptx", slides))
    assert [x for x in text.split("\n") if x.startswith("Слайд")] == ["Слайд 1", "Слайд 2", "Слайд 10"]
    odt = {"content.xml": "<o><text:h>Заголовок</text:h><text:p>Абзац<text:tab/>с отступом</text:p></o>"}
    assert doctext.extract(archive(tmp_path / "a.odt", odt))[0] == "Заголовок\nАбзац\tс отступом"


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="нужен pdftotext")
def test_pdf_text_and_scan(tmp_path):
    text, how = doctext.extract(pdf(tmp_path / "a.pdf", ["Contract 77", "Warehouse code K-17, meeting on Wednesday"]))
    assert "--- страница 1 ---" in text and "K-17, meeting" in text and how == "Извлечён без изменений"
    assert doctext.extract(pdf(tmp_path / "scan.pdf", [])) == ("", "")                # скан, а модель видит сама


@pytest.mark.skipif(not (shutil.which("tesseract") and shutil.which("pdftoppm")), reason="нужен tesseract")
def test_scan_and_photo_for_a_model_without_eyes(tmp_path):
    img = pytest.importorskip("PIL.Image")
    draw, font = pytest.importorskip("PIL.ImageDraw"), pytest.importorskip("PIL.ImageFont")
    im = img.new("RGB", (900, 260), "white")
    draw.Draw(im).text((40, 80), "INVOICE 00417", fill="black", font=font.load_default(size=72))
    im.save(tmp_path / "photo.png")
    im.save(tmp_path / "scan.pdf")
    assert doctext.extract(tmp_path / "photo.png") == ("", "")                        # видит картинки — не распознаём
    text, how = doctext.extract(tmp_path / "photo.png", blind=True)
    assert "00417" in text and "возможны ошибки" in how
    text, how = doctext.extract(tmp_path / "scan.pdf", blind=True)
    assert "00417" in text and how == "Скан: распознано страниц — 1 из 1, возможны ошибки"


def test_bad_files_do_not_break_the_upload(tmp_path, capsys):
    broken = tmp_path / "битый.docx"
    broken.write_bytes(b"PK\x03\x04 not a zip")
    assert doctext.keep(tmp_path, CHAT, broken) is None and "BadZipFile" in capsys.readouterr().err
    bomb = archive(tmp_path / "бомба.docx", {"word/document.xml": "<w:t>" + "0" * (doctext.MAX_PART + 10) + "</w:t>"})
    assert doctext.keep(tmp_path, CHAT, bomb) is None
    outside = '<!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]>'
    entity = archive(tmp_path / "xxe.docx", {"word/document.xml": f"{outside}<w:p><w:t>текст &a; конец</w:t></w:p>"})
    assert "root:" not in doctext.extract(entity)[0] and "текст" in doctext.extract(entity)[0]
    plain = tmp_path / "заметка.txt"
    plain.write_text("обычный текст", encoding="utf-8")
    assert doctext.keep(tmp_path, CHAT, plain) is None                                # и так читается любой моделью


# ---------- куда ложится файл ----------
@pytest.fixture
def place(tmp_path):
    drive, data = tmp_path / "drive" / "shop", tmp_path / "data"
    drive.mkdir(parents=True)
    (data / "inbox").mkdir(parents=True)

    def put(name="20261216-101500-ab12cd-договор.docx"):
        return docx(data / "inbox" / name)
    return drive, data, put


def test_file_goes_to_drive_and_its_text_to_the_chat(place):
    drive, data, put = place
    got = drive_inbox.settle(put(), drive, data=data, chat=CHAT)
    assert got.parent == drive / "Входящие" and got.name.endswith("-договор.docx")
    assert not list((data / "inbox").iterdir())
    text = doctext.twin(data, CHAT, got)
    assert text == data / "files" / CHAT / f"{got.name}.txt" and "Договор № 77" in text.read_text(encoding="utf-8")
    assert [oct(x.stat().st_mode)[-3:] for x in (text.parent, text)] == ["700", "600"]
    assert doctext.twin(data, OTHER, got) is None and doctext.twin(data, "", got) is None   # другому чату — не виден


def test_closed_drive_keeps_the_file_readable(place, monkeypatch):
    """T16/T17: чат ведёт модель, которой Диск закрыт. Файл человека — в папке чата, на Диск — копия владельцу."""
    drive, data, put = place
    monkeypatch.setattr(drive_inbox.threading, "Thread", lambda target, args, daemon: type(
        "T", (), {"start": lambda self: target(*args)})())
    got = drive_inbox.settle(put(), drive, data=data, chat=CHAT, google_ok=False)
    assert got.parent == data / "files" / CHAT and got.is_file() and not list((data / "inbox").iterdir())
    assert [x.name.split("-", 3)[3] for x in (drive / "Входящие").iterdir()] == ["договор.docx"]
    assert "Договор № 77" in doctext.twin(data, CHAT, got).read_text(encoding="utf-8")
    for folder in (drive, None):                                                      # чата ещё нет — ждёт в inbox
        local = put()
        assert drive_inbox.settle(local, folder, data=data, google_ok=False) == local and local.is_file()
    got = drive_inbox.settle(put(), None, data=data, chat=CHAT)                       # у проекта нет Диска
    assert got.parent == data / "files" / CHAT and doctext.twin(data, CHAT, got)


def test_drive_refused_the_file_text_follows(place, monkeypatch):
    drive, data, put = place
    monkeypatch.setattr(drive_inbox, "move", lambda *a: (_ for _ in ()).throw(OSError("нет места")))
    local = put()
    got = drive_inbox.settle(local, drive, data=data, chat=CHAT)
    assert got == local and doctext.twin(data, CHAT, got) and len(list((data / "files").rglob("*.txt"))) == 1


# ---------- что получает агент и что видит человек ----------
def test_agent_gets_the_text_path_and_the_feed_does_not_show_it(place):
    drive, data, put = place
    got = drive_inbox.settle(put(), drive, data=data, chat=CHAT)
    said = f"Что в договоре?\n\nФайл из панели: {got}\nФайл из панели: /tmp/фото.jpg"
    sent = uploads.with_text(said, lambda p: doctext.twin(data, CHAT, p))
    assert f"{got}\n{uploads.HINT}{doctext.twin(data, CHAT, got)}\nФайл из панели: /tmp/фото.jpg" in sent
    assert uploads.shown(sent) == said and transcripts.shown(sent) == said


def test_new_model_learns_how_to_read_old_files(place):
    """T15/T16: чат продолжает другая модель — в контексте путь к тексту; закрытый файл без текста назван закрытым."""
    drive, data, put = place
    got, old = drive_inbox.settle(put(), drive, data=data, chat=CHAT), drive / "Входящие" / "старый.pdf"
    rows = [Row("a", "user", f"Посмотри\n\nФайл из панели: {got}\nФайл из панели: {old}", "2026-12-16T10:00:00Z"),
            Row("b", "assistant", "Посмотрел", "2026-12-16T10:01:00Z")]
    kw = {"twin": lambda p: doctext.twin(data, CHAT, p), "roots": (str(drive.parent),)}
    text = context.build(rows, "c1", google_ok=False, **kw).text
    assert f"{got} — этой модели открыт только текст: {doctext.twin(data, CHAT, got)}" in text
    assert f"{old} — на Google Диске, этой модели закрыт" in text
    assert "закрыт" not in context.build(rows, "c1", **kw).text.split("## Файлы")[1]


@pytest.fixture
def panel(tmp_path, monkeypatch):
    """Панель с проектом /p/a; окно ``@1`` ведёт чат CHAT своей второй сессией OTHER (модель уже меняли)."""
    monkeypatch.setenv("GAS_PULT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(transcripts, "CLAUDE_PROJECTS", tmp_path / "claude" / "projects")
    p = webapp.Panel(Config(token="1:T", owners=[1]))
    monkeypatch.setattr(p.pult, "projects", lambda: ["/p/a"])
    p.projects.supersede(CHAT, OTHER, "")
    p.win = {"id": "@1", "path": "/p/a", "sid": OTHER, "profile": "deepseek"}
    return p


def test_new_chat_gets_the_text_with_the_first_message(panel):
    """Файл загрузили до того, как появился чат: текст извлекаем при отправке — только из папки входящих пульта и только
    тому, кто его загрузил (рецензия 17.12): путь в сообщении может написать и чужой человек."""
    data, pult = panel.cfg.data, panel.pult
    f = Path(panel.upload("договор.docx", docx(data.parent / "договор.docx").read_bytes(), who="1::"))
    assert f.parent == data / "inbox" and not (data / "files").exists()               # окна нет — класть некуда
    for who in ("", "1::гость", "2::"):
        assert pult.with_files(panel.win, f"Файл из панели: {f}", who) == f"Файл из панели: {f}"
    assert not (data / "files").exists()
    sent = pult.with_files(panel.win, f"Что в нём?\n\nФайл из панели: {f}", "1::")
    text = data / "files" / CHAT / f"{f.name}.txt"                                    # номер чата — не id сессии
    assert sent.endswith(f"{f}\n{uploads.HINT}{text}") and "Договор № 77" in text.read_text(encoding="utf-8")
    alien = docx(data.parent / "чужой.docx")
    for said in (f"Файл из панели: {alien}", f"Файл из панели: {data}/inbox/../чужой.docx", "просто текст"):
        assert pult.with_files(panel.win, said, "1::") == said
    assert pult.with_files({**panel.win, "space": "acme"}, f"Файл из панели: {f}", "1::") == f"Файл из панели: {f}"


def test_two_files_with_one_name_keep_their_own_texts(place, monkeypatch):
    """Два «договор.docx» одновременно: на Диске у второго другое имя, а текст ложился под именем первого."""
    drive, data, put = place
    real, place_ = drive_inbox.place, []

    def slow(local, *, folder, day=None):                                # второй файл приходит, пока первый переносят
        if not place_:
            place_.append(1)
            place_.append(drive_inbox.settle(docx(local.parent / "20261216-101501-ab12ce-договор.docx", "Второй № 88"),
                                             drive, data=data, chat=CHAT))
        return real(local, folder=folder, day=day)
    monkeypatch.setattr(drive_inbox, "place", slow)
    first = drive_inbox.settle(put(), drive, data=data, chat=CHAT)
    second, texts = place_[1], {}
    for f in (first, second):
        texts[f] = doctext.twin(data, CHAT, f).read_text(encoding="utf-8")
    assert first.name != second.name and "№ 77" in texts[first] and "№ 88" in texts[second]
    assert "№ 88" not in texts[first] and len(list((data / "files" / CHAT).glob("*.txt"))) == 2


def test_launch_lets_the_agent_only_read_the_files_of_this_chat(tmp_path, capsys):
    data = tmp_path / "мои данные"
    assert doctext.open_flag(data, CHAT) == f" --allowedTools 'Read(/{data}/files/{CHAT}/**)'"     # «//» — от корня
    assert (data / "files" / CHAT).is_dir()
    assert doctext.open_flag(data, "") == "" and doctext.open_flag(data, "../../etc") == ""
    (tmp_path / "занято").write_text("файл вместо папки")
    assert doctext.open_flag(tmp_path / "занято", CHAT) == "" and "файлы чата" in capsys.readouterr().err


def test_purged_chat_takes_its_files_with_it(panel, monkeypatch):
    """Корзина стирает чат окончательно (30 дней) — его документы на сервере не остаются; остальные чаты целы."""
    data, other = panel.cfg.data, OTHER.replace("2", "3")
    panel.projects.set_chat(OTHER, "", hidden=True)                      # чат (его вторая сессия) удалён человеком
    for chat in (CHAT, other):
        doctext.room(data, chat).joinpath("a.txt").write_text("текст", encoding="utf-8")
    monkeypatch.setattr(chat_trash, "purge", lambda *a: [f"-p-a__{OTHER}"])
    assert panel.purge_trash() and not (data / "files" / CHAT).exists() and (data / "files" / other / "a.txt").exists()
    for bad in ("", "..", "../inbox", None):
        doctext.forget(data, bad)
    assert (data / "files" / other / "a.txt").exists()


def test_who_sees_pictures():
    assert models.sees("claude") and models.sees("openrouter") and models.sees("codex")
    assert not models.sees("zai") and not models.sees("deepseek") and not models.sees("gigachat")


def test_tools_are_called_without_a_shell(tmp_path, monkeypatch):
    """Имя файла задаёт человек — в оболочку оно не попадает."""
    calls = []
    monkeypatch.setattr(doctext.shutil, "which", lambda x: "/usr/bin/" + x)
    page = "текст страницы, длинный и понятный, без скана\f".encode()
    monkeypatch.setattr(doctext.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or
                        subprocess.CompletedProcess(cmd, 0, page, b""))
    f = tmp_path / "a; rm -rf ~.pdf"
    f.write_bytes(b"%PDF")
    assert doctext.extract(f)[0] and calls[0][0][2] == str(f) and not calls[0][1].get("shell")


def test_hidden_sheet_is_named_but_not_shown(tmp_path):
    """Человек мог не знать о скрытом листе: его содержимое не уходит модели, а о самом листе сказано."""
    f = xlsx(tmp_path / "итоги.xlsx")
    with zipfile.ZipFile(f) as z:
        parts = {n: z.read(n).decode() for n in z.namelist()}
    parts["xl/workbook.xml"] = parts["xl/workbook.xml"].replace('name="Склад"', 'name="Склад" state="veryHidden"')
    text, _ = doctext.extract(archive(tmp_path / "скрытый.xlsx", parts))
    assert "B2=1240000" in text and "К-17" not in text and "лист «Склад» скрыт — не показан" in text


def test_huge_workbook_does_not_eat_the_memory(tmp_path, monkeypatch):
    f = xlsx(tmp_path / "итоги.xlsx")
    monkeypatch.setattr(doctext, "MAX_TEXT", 5)                           # первого листа хватило — дальше не разбираем
    assert "Склад" not in doctext.extract(f)[0]
    monkeypatch.setattr(doctext, "MAX_ALL", 100)
    assert doctext.keep(tmp_path, CHAT, f) is None


def test_text_that_could_not_be_saved_does_not_break_the_upload(tmp_path, monkeypatch, capsys):
    def full(*a):
        raise OSError("диск полон")
    monkeypatch.setattr(doctext, "write_private", full)
    assert doctext.keep(tmp_path, CHAT, docx(tmp_path / "договор.docx")) is None
    assert "OSError" in capsys.readouterr().err


def test_photo_is_recognized_for_the_next_model(place, monkeypatch):
    """Снимок прислали модели с глазами, он лёг на Диск. Чат продолжает модель, которая снимков не видит и Диска не
    открывает: текст уже распознан — в фоне, загрузку не задержал."""
    drive, data, _ = place
    jobs = []
    monkeypatch.setattr(doctext.threading, "Thread", lambda target, args, kwargs, daemon: type("T", (), {
        "start": lambda self: jobs.append((target, args, kwargs))})())
    monkeypatch.setattr(doctext, "_ocr", lambda img: "СЧЁТ 00417")
    (src := data / "inbox/20261217-101010-ab12cd-счёт.png").write_bytes(b"png")
    put = drive_inbox.settle(src, drive, data=data, chat=CHAT, eyes=True)
    assert put.parent.parent == drive and doctext.twin(data, CHAT, put) is None and len(jobs) == 1
    for target, args, kwargs in jobs:
        target(*args, **kwargs)
    assert "СЧЁТ 00417" in doctext.twin(data, CHAT, put).read_text(encoding="utf-8")


def test_agent_reads_without_a_question_only_what_the_person_sent(place):
    """Файл прислал сам человек — Claude Code не спрашивает «разрешить чтение?». Соседний файл в той же папке, файл
    другого чата и другой инструмент — по обычным вопросам."""
    drive, data, _ = place
    (src := data / "inbox/20261217-101010-ab12cd-счёт.png").write_bytes(b"png")
    put = drive_inbox.settle(src, drive, data=data, chat=CHAT)
    (other := put.with_name("чужое.png")).write_bytes(b"png")

    def ask(path, session=CHAT, tool="Read"):
        got = secrets_guard.handle({"hook_event_name": "PreToolUse", "tool_name": tool, "session_id": session,
                                    "cwd": str(drive), "tool_input": {"file_path": str(path)}},
                                   str(data / doctext.DIR))
        return got and got["hookSpecificOutput"]["permissionDecision"]
    assert ask(put) == "allow" and ask(f"Входящие/{put.name}") == "allow"
    assert [ask(other), ask(put, OTHER), ask(put, tool="Edit"), ask(put.with_name("нет.png"))] == [None] * 4


def test_seeing_model_gets_the_picture_not_its_text(panel, monkeypatch):
    """Текст снимка распознан для следующей модели; нынешней, которая видит сама, его не подсовываем."""
    pult = panel.pult
    w = {"id": "@1", "sid": CHAT, "path": "/p", "profile": "claude", "harness": "claude"}
    d = doctext.room(pult.cfg.data, CHAT)
    (d / "счёт.png.txt").write_text("СЧЁТ 00417")
    text = f"Что тут?\n\nФайл из панели: {d / 'счёт.png'}"
    assert pult.with_files(w, text) == text
    assert "счёт.png.txt" in pult.with_files({**w, "profile": "deepseek"}, text)
