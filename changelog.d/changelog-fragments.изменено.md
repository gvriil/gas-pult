[инструмент] Записи об изменениях — файлами-фрагментами (владелец 19.12): `changelog.d/<тема>.<тип>.md` и
`src/gas_pult/web/whatsnew.d/<id>.json` вместо правки общих `CHANGELOG.md` и `whatsnew.json` — параллельные PR больше
не конфликтуют. Панель читает фрагменты «Что нового» сразу (`whatsnew.load`), выпуск собирает их скриптом
`tools/changelog_build.py --apply`. Правила — `changelog.d/README.md`, `CONTRIBUTING.md`, `CLAUDE.md`.
