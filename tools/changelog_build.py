#!/usr/bin/env python3
"""Сборка записей об изменениях при выпуске (19.12: фрагменты вместо общей правки — PR не конфликтуют в CHANGELOG.md).

Каждый PR кладёт свои файлы:
- ``changelog.d/<тема>.<тип>.md`` — пункт для CHANGELOG.md; ``тип`` — добавлено | изменено | исправлено | удалено |
  безопасность; текст — один пункт списка (первая строка может начинаться с «- »; продолжение — с отступом);
- ``src/gas_pult/web/whatsnew.d/<id>.json`` — запись «Что нового» ``{"id", "title", "items"}`` (``id`` с даты).

Команды:
  changelog_build.py --check   проверить фрагменты (CI, ``tests/test_changelog_fragments.py``)
  changelog_build.py --apply   при выпуске: перенести пункты в раздел «Не выпущено» CHANGELOG.md (в конец раздела
                               типа), записи — в начало whatsnew.json; файлы фрагментов удалить
Без аргументов — только показать, что будет перенесено."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRAG = ROOT / "changelog.d"
WHATS = ROOT / "src/gas_pult/web/whatsnew.d"
KINDS = {"добавлено": "Добавлено", "изменено": "Изменено", "исправлено": "Исправлено", "удалено": "Удалено",
         "безопасность": "Безопасность"}
NAME = re.compile(r"^(?P<topic>[\w.-]+)\.(?P<kind>[^.]+)\.md$")


def fragments(folder: Path = FRAG) -> list[tuple[str, str, str]]:
    """(тип, имя файла, пункт списка) по порядку имён; ошибка формата — ValueError с именем файла."""
    out = []
    for f in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        if f.name == "README.md":
            continue
        m = NAME.match(f.name)
        if not m or m["kind"] not in KINDS:
            raise ValueError(f"{f.name}: имя должно быть <тема>.<{'|'.join(KINDS)}>.md")
        text = f.read_text(encoding="utf-8").strip()
        if not text:
            raise ValueError(f"{f.name}: пустой фрагмент")
        lines = text.splitlines()
        lines[0] = "- " + lines[0].removeprefix("- ")
        lines[1:] = [("  " + x.strip()) if x.strip() else x for x in lines[1:]]
        out.append((m["kind"], f.name, "\n".join(lines)))
    return out


def whatsnew_fragments(folder: Path = WHATS) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as err:
            raise ValueError(f"{f.name}: не JSON ({err})") from None
        if not (isinstance(e, dict) and e.get("id") and e.get("title") and isinstance(e.get("items"), list)):
            raise ValueError(f"{f.name}: нужен объект с id, title и items (список)")
        if f.stem != e["id"]:
            raise ValueError(f"{f.name}: имя файла должно совпадать с id ({e['id']})")
        out.append(e)
    return out


def merge_changelog(text: str, frags: list[tuple[str, str, str]]) -> str:
    """Пункты — в конец раздела своего типа внутри «Не выпущено» (нет раздела — создаётся в конце)."""
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith("## [Не выпущено]"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## [")), len(lines))
    for kind in KINDS:
        items = [t for k, _, t in frags if k == kind]
        if not items:
            continue
        title = f"### {KINDS[kind]}"
        heads = [i for i in range(start + 1, end) if lines[i] == title]
        if heads:
            nxt = next((i for i in range(heads[-1] + 1, end) if lines[i].startswith("### ")), end)
            at = nxt
            while lines[at - 1] == "":
                at -= 1
            lines[at:at] = "\n".join(items).split("\n")
            end += sum(t.count("\n") + 1 for t in items)
        else:
            at = end
            while lines[at - 1] == "":
                at -= 1
            new = ["", title, *"\n".join(items).split("\n")]
            lines[at:at] = new
            end += len(new)
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    try:
        frags, news = fragments(), whatsnew_fragments()
    except ValueError as e:
        print(f"ОШИБКА: {e}", file=sys.stderr)
        return 1
    if "--check" in argv:
        print(f"фрагментов: {len(frags)} · записей «Что нового»: {len(news)}")
        return 0
    if "--apply" not in argv:
        for k, name, t in frags:
            print(f"[{k}] {name}\n{t}\n")
        for e in news:
            print(f"что нового: {e['id']} — {e['title']}")
        return 0
    cl = ROOT / "CHANGELOG.md"
    cl.write_text(merge_changelog(cl.read_text(encoding="utf-8"), frags), encoding="utf-8")
    wn = ROOT / "src/gas_pult/web/whatsnew.json"
    base = json.loads(wn.read_text(encoding="utf-8"))
    have = {e["id"] for e in base}
    new = sorted((e for e in news if e["id"] not in have), key=lambda e: e["id"], reverse=True)
    wn.write_text(_dump([*new, *base]), encoding="utf-8")
    for f in [*FRAG.glob("*.md"), *WHATS.glob("*.json")]:
        if f.name != "README.md":
            f.unlink()
    print(f"перенесено: {len(frags)} пунктов, {len(new)} записей")
    return 0


def _dump(entries: list[dict]) -> str:
    """Формат whatsnew.json — по записи на строку (как раньше), чтобы diff остался читаемым."""
    return "[\n" + ",\n".join(" " + json.dumps(e, ensure_ascii=False) for e in entries) + "\n]\n"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
