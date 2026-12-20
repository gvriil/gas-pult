# Notion (ключ интеграции)

Коннектор `connectors/notion_mcp.py`: поиск и чтение страниц и баз — сразу; запись (дописать текст, создать страницу)
— только черновиком и после «Да» человека. Не зависит от harness и от OAuth claude.ai.

**Подключение клиентом, без терминала:** «Подключения» → «Notion (ключ интеграции)» → вставить ключ. Ключ создаётся в
notion.so/profile/integrations → New integration (Internal). Дальше клиент открывает нужные страницы интеграции:
страница → «…» → Connections. Интеграция видит только то, чем поделились.

Ключ — файл 0600 на сервере (`GAS_NOTION_KEY_FILE`), в ответах и журнале скрыт. Версия API `2022-06-28`.
Инструменты: `notion_search`, `notion_get_page`, `notion_query_database`, `notion_propose_append`,
`notion_propose_page`, `notion_apply`. Источник: https://developers.notion.com/reference/intro (сверено 20.12.2026).
Не проверено на живом пространстве клиента (нужен его ключ); проверено на двойнике API.
