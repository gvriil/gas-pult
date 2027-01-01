"""MCP-серверы Claude Code из панели: список со статусом, подключение в одно касание, по ключу или вручную.

Три пути — от простого к сложному:
1. **Коннекторы claude.ai** (``CONNECTORS``): человек жмёт «Подключить» в claude.ai и входит как обычно; Claude Code
   сам подтягивает подключённые коннекторы аккаунта — панель только ждёт, когда в ``claude mcp list`` появится
   «claude.ai <Сервис>» со статусом ✔. Ничего не копируется, ключей нет.
2. **По ключу** (``PRESETS`` с полями): кнопка открывает страницу, где сервис выдаёт ключ, ключ — в одно поле.
3. **Для продвинутых**: свой адрес или своя программа (``add-json -s user``).
4. **Свои серверы пульта** (``type: builtin``, ``base_mcp.py``): веб-поиск и Google Диск через rclone — stdio, только
   стандартная библиотека Python. Календарь iCloud — коннектор ``connectors/calendar_mcp.py`` (CalDAV).
   Ключ или токен rclone — в файл 0600 (``secrets_dir``), в настройки Claude Code — команда и путь
   к файлу, сам ключ туда не попадает.
Пути 2 и 3 — MCP-серверы в папке Claude Code человека: Claude Code сам MCP-клиент, поэтому они работают на любом
поставщике модели (GLM, DeepSeek, OpenRouter…). Коннекторы claude.ai — только в сессиях Claude: с чужим ключом
Claude Code их выключает (ADR-0002, ``docs/PROVIDERS.md``). Поле ``providers``: «all» или «claude».
Вход по OAuth (Notion, Linear, Atlassian, Google Диск) — один раз на папку Claude Code человека: токен там же, и его
видят сессии любого поставщика. Своё OAuth-приложение (Google): поле ``oauth_client`` — id клиента в настройке
сервера, секрет — в ``MCP_CLIENT_SECRET`` для ``add-json --client-secret`` (Claude Code кладёт его в своё хранилище
ключей, не в ``.claude.json``).
Ключи сохраняются в настройках Claude Code на сервере: у владельца — ``~/.claude.json``, у человека из people.json —
в его папке (``home`` = ``CLAUDE_CONFIG_DIR``, ``people.claude_dir``): интеграции у каждого свои.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from gas_pult import config

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
LINE = re.compile(r"^(?P<name>.+?): (?P<target>.+) - (?P<mark>[✔✘⚠!])\s*(?P<state>.*)$")
TIMEOUT = 90

CONNECTORS_URL = "https://claude.ai/customize/connectors"

# Подключение в одно касание через claude.ai: match — как сервис называется в «claude mcp list» (claude.ai <match>).
CONNECTORS = [
    {"id": "notion", "title": "Notion", "icon": "📝", "match": "Notion", "about": "Заметки, страницы и базы",
     "example": "Найди в Notion мои заметки за последнюю неделю и сделай краткую сводку"},
    {"id": "gmail", "title": "Gmail", "icon": "✉️", "match": "Gmail",
     "about": "Почта: найти, прочитать, подготовить ответ",
     "example": "Какие важные письма пришли сегодня в Gmail? Коротко по каждому"},
    {"id": "gcal", "title": "Google Календарь", "icon": "📅", "match": "Calendar", "about": "Встречи и планы",
     "example": "Что у меня в календаре на завтра?"},
    {"id": "gdrive", "title": "Google Диск", "icon": "🗂", "match": "Drive", "about": "Документы и таблицы на Диске",
     "example": "Найди на Google Диске последний договор и перескажи главное"},
    {"id": "slack", "title": "Slack", "icon": "💬", "match": "Slack", "about": "Каналы и сообщения команды",
     "example": "Что важного обсуждали сегодня в Slack?"},
    {"id": "linear", "title": "Linear", "icon": "✅", "match": "Linear", "about": "Задачи и проекты",
     "example": "Какие задачи в Linear назначены на меня и что срочно?"},
    {"id": "atlassian", "title": "Jira и Confluence", "icon": "🧩", "match": "Atlassian", "about": "Задачи и вики",
     "example": "Покажи мои открытые задачи в Jira"},
    {"id": "figma", "title": "Figma", "icon": "🎨", "match": "Figma", "about": "Макеты и дизайн",
     "example": "Опиши последний макет в Figma"},
]
# Коннекторы claude.ai работают только в сессиях Claude (подписка); замена для других поставщиков — шаблон ``alt``.
ALT = {"notion": "notion-key", "gdrive": "drive", "linear": "linear", "atlassian": "atlassian", "gmail": "mail",
       "gcal": "gcal"}
# Раздел каталога «Подключений» (владелец 23.11): ``CATS`` — порядок разделов, ``cat`` — у каждого пункта.
CATS = [{"id": "ai", "title": "ИИ-модели и агенты"}, {"id": "messengers", "title": "Мессенджеры"},
        {"id": "mail", "title": "Почта"}, {"id": "docs", "title": "Документы и диски"},
        {"id": "research", "title": "Исследования"}, {"id": "other", "title": "Прочее"}]
CAT_OF = {"notion": "docs", "gmail": "mail", "gcal": "other", "gdrive": "docs", "slack": "messengers",
          "linear": "other", "atlassian": "other", "figma": "other"}
for _c in CONNECTORS:
    _c.update(providers="claude", alt=ALT.get(_c["id"], ""), cat=CAT_OF.get(_c["id"], "other"))

# Свой поиск пульта (``base_mcp.py search``): сервис и страница, где взять ключ.
SEARCH_ENGINES = [
    {"v": "yandex", "t": "Яндекс — лучше по-русски, оплата в рублях",
     "key_url": "https://console.yandex.cloud/folders"},
    {"v": "brave", "t": "Brave — весь мир, дешевле всех", "key_url": "https://api-dashboard.search.brave.com/"},
    {"v": "tavily", "t": "Tavily — 1000 запросов в месяц бесплатно",
     "key_url": "https://app.tavily.com/home"},
    {"v": "exa", "t": "Exa — поиск по смыслу", "key_url": "https://dashboard.exa.ai/api-keys"},
]
BASE_SERVER = Path(__file__).with_name("base_mcp.py")
CAL_SERVER = Path(__file__).with_name("connectors") / "calendar_mcp.py"
MAIL_SERVER = Path(__file__).with_name("connectors") / "mail_mcp.py"
NOTION_SERVER = Path(__file__).with_name("connectors") / "notion_mcp.py"
DOCS_SERVER = Path(__file__).with_name("connectors") / "docs_mcp.py"     # «Документы» (GAS-16, RAG)
WORKSPACE = "lagoda-memory"                 # «Рабочая память»: название сервера одно на всех
# Пароль приложения Apple: 16 строчных латинских букв, на странице Apple — четыре группы через дефис
APPLE_PW = re.compile(r"^[a-z]{4}-?[a-z]{4}-?[a-z]{4}-?[a-z]{4}$")

# Шаблоны: что это, куда подключаемся и какие поля спросить у человека (с подсказкой, где взять значение).
PRESETS = [
    # ВкусВилл (владелец 19.11: «чтобы домохозяйки с радостью пользовались пультом»): официальный MCP-сервер
    # магазина (mcp.vkusvill.ru — «официальный MCP-сервер ВкусВилла»). Без входа — поиск, состав и КБЖУ, аналоги,
    # скидки, магазины, рецепты, ссылка на корзину; заказ человек оформляет сам на сайте по ссылке. Личное (история
    # заказов, персональные скидки) — по OAuth: клиент регистрируется на vkusvill.ru/oauth/registration/.
    {"id": "vkusvill", "title": "ВкусВилл", "icon": "🥕", "about": "Продукты: найти, состав и КБЖУ, аналоги, скидки, "
     "рецепты — и ссылка на готовую корзину. Заказ и оплату вы подтверждаете сами на сайте ВкусВилла",
     "type": "http", "url": "https://mcp.vkusvill.ru/mcp", "key_url": "https://vkusvill.ru/oauth/registration/",
     "fields": [{"key": "client_id", "label": "ID клиента OAuth (необязательно)", "optional": True,
                 "oauth_client": True, "placeholder": "из письма ВкусВилла",
                 "hint": "Без него работают поиск, состав, скидки и корзина. Для истории заказов и личных скидок: "
                         "войдите на vkusvill.ru, откройте кнопкой выше регистрацию OAuth-клиента — данные придут на "
                         "почту."},
                {"key": "client_secret", "label": "Секрет клиента (необязательно)", "secret": True, "optional": True,
                 "oauth_secret": True, "placeholder": "из того же письма",
                 "hint": "Хранится в хранилище ключей Claude Code на сервере."}],
     "after": "Перезапустите открытые сессии — агент сможет подобрать продукты и дать ссылку на корзину."},
    {"id": "context7", "title": "Context7", "about": "Свежая документация библиотек и фреймворков — Claude меньше "
     "ошибается в API", "type": "http", "url": "https://mcp.context7.com/mcp", "fields": [], "after": ""},
    {"id": "github", "title": "GitHub", "icon": "🐙",
     "about": "Репозитории, issues, PR — читать, комментировать, создавать",
     "key_url": "https://github.com/settings/personal-access-tokens/new",
     "type": "http", "url": "https://api.githubcopilot.com/mcp/",
     "fields": [{"key": "token", "label": "Токен GitHub", "secret": True, "header": "Authorization",
                 "format": "Bearer {}", "placeholder": "github_pat_…",
                 "hint": "github.com → Settings → Developer settings → Personal access tokens → Fine-grained: "
                         "выберите нужные репозитории и права (Contents, Issues, Pull requests)."}], "after": ""},
    {"id": "linear", "title": "Linear", "about": "Задачи и проекты Linear — брать задачу, менять статус, "
     "комментировать", "type": "http", "url": "https://mcp.linear.app/mcp",
     "fields": [{"key": "token", "label": "API-ключ Linear", "secret": True, "optional": True,
                 "header": "Authorization", "format": "Bearer {}", "placeholder": "lin_api_…",
                 "hint": "Linear → Settings → Security & access → Personal API keys → New key. Только чтение — "
                         "выберите право Read. Без ключа — вход через браузер (см. ниже)."}],
     "after": "Если ключ не вводили — вход через Linear: сессия → ☰ → ⚡ Команды → /mcp → linear → Authenticate."},
    {"id": "notion", "title": "Notion", "about": "Страницы и базы Notion — читать и обновлять", "type": "http",
     "url": "https://mcp.notion.com/mcp", "fields": [],
     "after": "Вход через Notion: сессия → ☰ → ⚡ Команды → /mcp → notion → Authenticate — с компьютера."},
    {"id": "homeassistant", "title": "Home Assistant", "icon": "🏠", "about": "Умный дом: свет, отопление, датчики, "
     "сценарии", "key_url": "{base}/profile/security", "type": "http", "url": "{base}/api/mcp",
     "fields": [{"key": "base", "label": "Адрес Home Assistant", "placeholder": "https://home.example.com:8123",
                 "hint": "Тот адрес, по которому открываете Home Assistant в браузере. В самом HA включите "
                         "интеграцию «Model Context Protocol Server»."},
                {"key": "token", "label": "Долгосрочный токен", "secret": True, "header": "Authorization",
                 "format": "Bearer {}", "placeholder": "eyJ…",
                 "hint": "Home Assistant → профиль (внизу слева) → Безопасность → Долгосрочные токены → Создать."}],
     "after": ""},
    {"id": "atlassian", "title": "Jira и Confluence", "about": "Задачи Jira и страницы Confluence — официальный "
     "сервер Atlassian", "type": "http", "url": "https://mcp.atlassian.com/v1/mcp", "fields": [],
     "after": "Вход через Atlassian: «Войти» ниже — откроется страница входа, потом адрес страницы — сюда."},
    {"id": "gdrive", "title": "Google Диск", "about": "Найти, прочитать, создать файлы на Диске — официальный "
     "сервер Google (превью)", "key_url": "https://console.cloud.google.com/auth/clients",
     "type": "http", "url": "https://drivemcp.googleapis.com/mcp/v1",
     "fields": [{"key": "client_id", "label": "ID клиента OAuth", "oauth_client": True,
                 "placeholder": "123….apps.googleusercontent.com",
                 "hint": "Google Cloud → включите Google Drive API и Drive MCP API → Google Auth Platform → Clients → "
                         "Create client → тип «Desktop app». Нужен свой проект Google Cloud — у Google нет "
                         "автоматической регистрации клиентов."},
                {"key": "client_secret", "label": "Секрет клиента", "secret": True, "oauth_secret": True,
                 "placeholder": "GOCSPX-…", "hint": "Там же, в созданном клиенте. Хранится в хранилище ключей "
                                                    "Claude Code на сервере."}],
     "after": "Вход через Google: «Войти» ниже. Сервер Google — в превью: доступ может быть закрыт для вашего "
              "аккаунта или проекта."},
    {"id": "websearch", "title": "Веб-поиск", "icon": "🔎", "about": "Поиск в интернете для любой модели — свой "
     "сервер пульта: Яндекс, Brave, Tavily или Exa по вашему ключу", "type": "builtin", "server": "search",
     "fields": [{"key": "engine", "label": "Сервис поиска", "options": SEARCH_ENGINES,
                 "hint": "Для русского — Яндекс; для мира — Brave. Запросы и найденное уходят в выбранный сервис."},
                {"key": "token", "label": "API-ключ", "secret": True, "placeholder": "ключ сервиса",
                 "hint": "Кнопка выше открывает страницу ключей выбранного сервиса. Ключ хранится в файле 0600 на "
                         "сервере; в настройки Claude Code попадает только путь к файлу."},
                {"key": "folder", "label": "ID каталога Yandex Cloud", "optional": True, "placeholder": "b1g…",
                 "hint": "Только для Яндекса: консоль Yandex Cloud → каталог → ID (рядом с названием). Сервисному "
                         "аккаунту с ключом нужна роль search-api.webSearch.user."}],
     "after": "Перезапустите открытые сессии — инструмент web_search появится у любой модели."},
    {"id": "drive", "title": "Google Диск (rclone)", "icon": "🗂", "about": "Список, скачать в папку сессии, "
     "загрузить из неё — через rclone на сервере, без коннекторов claude.ai и без проекта Google Cloud",
     "type": "builtin", "server": "drive", "key_url": "https://rclone.org/remote_setup/",
     "fields": [{"key": "token", "label": "Ответ rclone authorize", "secret": True, "multiline": True,
                 "placeholder": "{\"access_token\":\"…\",\"refresh_token\":\"…\"}",
                 "hint": "На компьютере с браузером установите rclone (rclone.org/downloads) и выполните "
                         "rclone authorize \"drive\" — войдите в Google, вставьте сюда то, что rclone напечатает "
                         "между ---> и <---End paste. Хранится в своём rclone.conf (0600) на сервере."}],
     "after": "Перезапустите открытые сессии — появятся drive_list, drive_download, drive_upload."},
    {"id": "docs", "title": "Документы", "icon": "📄", "about": "Поиск по вашим файлам — договоры, инструкции, "
     "прайсы: агент отвечает цитатой с файлом и страницей, а не выдумывает. Файлы не уходят никуда, кроме модели чата",
     "type": "builtin", "server": "docs",
     "fields": [{"key": "folder", "label": "Папка с документами", "optional": True, "placeholder": "~/Документы",
                 "hint": "Папка на сервере. Можно папку Google Диска, если он подключён к серверу (~/drive/…). "
                         "Новые файлы найдутся сами. Форматы: PDF, Word, Excel, текст, таблицы CSV."}],
     "after": "Перезапустите открытые сессии — появится find_in_docs. Положите файлы в папку и спросите агента."},
    {"id": WORKSPACE, "title": "Рабочая память", "icon": "🧠", "about": "Большие ответы сервисов и расшифровки не "
     "забивают чат: агент видит краткий паспорт и достаёт нужное. Плюс ответы по вашим файлам — только точной цитатой "
     "или честным «в документах этого нет»", "type": "builtin", "server": WORKSPACE,
     "fields": [{"key": "folder", "label": "Папка с файлами", "optional": True, "placeholder": "documents",
                 "hint": "Где искать ответы. Файлы только читаются и никуда не уходят, кроме модели чата. Папки Google "
                         "Диска не читаются."}],
     "after": "Перезапустите открытые сессии. Отключите интеграцию — всё станет как раньше."},
    # Почта и календарь Google «через пульт» — без claude.ai (#1007, владелец 20.12: подключения автономны).
    {"id": "mail", "title": "Почта (Gmail, Яндекс, Mail.ru, iCloud, Yahoo, свой домен)", "icon": "✉️",
     "about": "Читать письма и готовить ответы; отправка — только после вашего «Да». Адрес → пароль приложения: "
              "серверы пульт находит сам", "type": "builtin", "server": "mail",
     "fields": [{"key": "user", "label": "Адрес почты", "placeholder": "name@gmail.com",
                 "hint": "Серверы IMAP и SMTP определяются по адресу."},
                {"key": "token", "label": "Пароль приложения", "secret": True, "placeholder": "abcd efgh ijkl mnop",
                 "hint": "Не пароль от почты. Gmail: myaccount.google.com/apppasswords (нужна двухэтапная проверка); "
                         "Яндекс: id.yandex.ru/security/app-passwords; Mail.ru: account.mail.ru → пароли для "
                         "внешних приложений; iCloud и Yahoo — в настройках безопасности аккаунта. Хранится в "
                         "файле 0600 на сервере."}],
     "after": "Перезапустите открытые сессии — появятся mail_list_messages, mail_get_message и черновики."},
    {"id": "gcal", "title": "Google Календарь (по ссылке iCal)", "icon": "📅",
     "about": "События календаря Google — только чтение, по секретной ссылке iCal, без входа в Google",
     "type": "builtin", "server": "calendar-ics", "key_url": "https://calendar.google.com/calendar/u/0/r/settings",
     "fields": [{"key": "token", "label": "Секретная ссылка iCal", "secret": True,
                 "placeholder": "https://calendar.google.com/calendar/ical/…/basic.ics",
                 "hint": "Google Календарь → Настройки → ваш календарь → «Интеграция календаря» → «Секретный адрес "
                         "в формате iCal». Ссылка — секрет: хранится в файле 0600 на сервере и в ответах не "
                         "показывается."}],
     "after": "Перезапустите открытые сессии — появятся calendar_list_events и calendar_list_calendars."},
    {"id": "notion-key", "title": "Notion (ключ интеграции)", "icon": "📝",
     "about": "Поиск и чтение страниц и баз; запись — только черновиком и после вашего «Да». Без OAuth и без "
              "терминала: ключ интеграции Notion", "type": "builtin", "server": "notion",
     "key_url": "https://www.notion.so/profile/integrations",
     "fields": [{"key": "token", "label": "Ключ интеграции Notion", "secret": True, "placeholder": "ntn_…",
                 "hint": "notion.so/profile/integrations → «New integration» (тип Internal) → скопируйте секрет. "
                         "Затем откройте нужные страницы в Notion → «…» → «Connections» → добавьте интеграцию: "
                         "она видит только то, чем вы поделились. Хранится в файле 0600 на сервере."}],
     "after": "Перезапустите открытые сессии — появятся notion_search, notion_get_page и черновики записи."},
    {"id": "icloud", "title": "Календарь iCloud", "icon": "📅", "about": "События календарей iCloud — читать; новое "
     "событие — только после вашего «Да». По паролю приложения Apple, без программ на Маке",
     "type": "builtin", "server": "calendar", "key_url": "https://account.apple.com",
     "fields": [{"key": "user", "label": "Apple ID (почта)", "placeholder": "name@icloud.com",
                 "hint": "Почта, с которой входите в iCloud."},
                {"key": "token", "label": "Пароль приложения Apple", "secret": True,
                 "placeholder": "abcd-efgh-ijkl-mnop",
                 "hint": "account.apple.com → «Вход и безопасность» → «Пароли приложений» → «+» → название «пульт» "
                         "→ скопируйте пароль. Нужна двухфакторная аутентификация. Обычный пароль Apple ID сюда не "
                         "подходит. Хранится в файле 0600 на сервере."},
                {"key": "write", "label": "Новые события", "options": [
                    {"v": "0", "t": "Только чтение"},
                    {"v": "1", "t": "Можно создавать — каждое после «Да» в пульте"}],
                 "hint": "Изменять и удалять события коннектор не умеет."}],
     "after": "Перезапустите открытые сессии — появятся calendar_list_events и calendar_list_calendars. Напоминания "
              "и Заметки iCloud так не видны — для них мост на Маке (docs/BRIDGE.md)."},
    # Elicit (владелец 23.11): официальный удалённый MCP-сервер, вход OAuth 2.0 — docs.elicit.com,
    # support.elicit.com/en/articles/14757404-use-elicit-via-mcp-server. Доступ — только на тарифах Pro, Scale,
    # Enterprise.
    # Официальный MCP Яндекса (yandex.ru/dev/yandex-360/mcp/ru/telemost, проверено 28.12): токен — по ссылке key_url
    {"id": "telemost", "title": "Яндекс Телемост", "icon": "🎥", "cat": "messengers",
     "about": "Создать встречу и дать ссылку, найти прошедшие, прочитать конспект и расшифровку, чаты Телемоста — "
              "официальный сервер Яндекса", "type": "http", "url": "https://mcp.360.yandex.net/v1/telemost/mcp",
     "key_url": "https://oauth.yandex.ru/authorize?client_id=80d9d53eb9c34b11baa4d76778fe5282&response_type=token",
     "plans": "Яндекс 360 — платная подписка, личная или для бизнеса",
     "fields": [{"key": "token", "label": "Токен Телемоста", "secret": True, "header": "Authorization",
                 "format": "OAuth {}", "placeholder": "y0_…",
                 "hint": "«Где взять ключ» → войдите в Яндекс → «Разрешить» → скопируйте токен со страницы. Нужна "
                         "платная подписка Яндекс 360, личная или для бизнеса."}], "after": ""},
    {"id": "elicit", "title": "Elicit", "about": "Научные статьи: поиск, отчёты, систематические обзоры, "
     "исследовательский агент — официальный сервер Elicit. Только на тарифах Elicit Pro, Scale и Enterprise",
     "type": "http", "url": "https://elicit.com/api/mcp",
     "key_url": "https://support.elicit.com/en/articles/14757404-use-elicit-via-mcp-server",
     "fields": [], "plans": "Elicit Pro, Scale, Enterprise",
     "after": "Вход через Elicit (OAuth 2.0): «Войти» ниже или в сессии /mcp → elicit → Authenticate — откроется "
              "страница входа Elicit. На бесплатном тарифе Elicit сервер не пустит."},
    {"id": "http", "title": "Свой сервер (адрес)", "about": "Любой MCP-сервер по адресу HTTPS", "type": "http",
     "url": "{url}",
     "fields": [{"key": "url", "label": "Адрес сервера", "placeholder": "https://mcp.example.com/mcp",
                 "hint": "Берётся из документации сервиса, обычно оканчивается на /mcp."},
                {"key": "token", "label": "Ключ (если нужен)", "secret": True, "optional": True,
                 "header": "Authorization", "format": "Bearer {}",
                 "hint": "Если сервис выдаёт API-ключ — вставьте его; если вход через браузер — оставьте пустым "
                         "и потом /mcp → Authenticate."}], "after": ""},
    {"id": "stdio", "title": "Своя программа (команда)", "about": "MCP-сервер, который запускается командой "
     "на этом сервере (npx, uvx, docker…)", "type": "stdio",
     "fields": [{"key": "command", "label": "Команда запуска", "placeholder": "npx -y @modelcontextprotocol/server-x",
                 "hint": "Как в документации сервера. Нужная программа (node, uv, docker) должна быть установлена."},
                {"key": "env", "label": "Переменные окружения", "secret": True, "optional": True, "multiline": True,
                 "placeholder": "API_KEY=…", "hint": "По одной на строку: ИМЯ=значение. Ключи — здесь."}],
     "after": ""},
]
PRESET_CAT = {"notion-key": "docs", "mail": "mail", "gcal": "other", "context7": "research", "websearch": "research",
              "elicit": "research", "notion": "docs", "gdrive": "docs",
              "drive": "docs", "docs": "docs", WORKSPACE: "docs"}
# Тот же сервис мог быть подключён до каталога, под другим именем. Плитка узнаёт его по любому имени из ``names`` —
# иначе пишет «не подключено» у сервиса, который работает, и зовёт подключить его второй раз.
SAME = {"drive": ("google-drive",), "notion-key": ("notion-api",), "websearch": ("searxng", "web-search")}
for _p in PRESETS:
    _p.setdefault("providers", "all")           # MCP-сервер в папке Claude Code — на любом поставщике (ADR-0002)
    _p.setdefault("cat", PRESET_CAT.get(_p["id"], "other"))
    _p["names"] = [_p["id"], *SAME.get(_p["id"], ())]

# Карточки без подключения из панели (владелец 23.11): официальный путь или «не поддерживается» — правила сервисов
# соблюдаем буквально. ``state``: info — как подключить официально, off — не поддерживается и почему.
# ``owner`` — про сервер пульта владельца: человеку по фокус-ссылке и участнику не показываем.
CARDS = [
    {"id": "claude", "cat": "ai", "title": "Claude Code", "state": "info",
     "about": "Ваш аккаунт Claude: вход на «Экране» сессии (/login) или ключ API Anthropic. Подписку не передавайте "
              "другим людям"},
    {"id": "openai", "cat": "ai", "title": "ChatGPT и OpenAI", "state": "info",
     "about": "Только официально: ключ API OpenAI (platform.openai.com) или официальный вход в Codex. Логин и пароль "
              "ChatGPT пульт не принимает"},
    {"id": "telegram", "cat": "messengers", "title": "Telegram (как пользователь)", "state": "info", "owner": True,
     "about": "Официальный API Telegram (MTProto): вход по номеру и коду; ключи приложения задаёт владелец один раз"},
    {"id": "whatsapp", "cat": "messengers", "title": "WhatsApp (личный)", "state": "info", "owner": True,
     "about": "Связанное устройство: QR (Связанные устройства → Привязка устройства); чтение и ответ после «Да» — "
              "раздел «Мессенджеры»"},
    {"id": "whatsapp-business", "cat": "messengers", "title": "WhatsApp Business Platform", "state": "info",
     "about": "Официальный путь для компаний — Cloud API от Meta: номер компании и бизнес-аккаунт. В пульте пока не "
              "подключается кнопкой — через «Свой сервер (адрес)», если у вас есть MCP-сервер к Cloud API"},
    {"id": "max", "cat": "messengers", "title": "MAX (бот)", "state": "info", "owner": True,
     "about": "Бот вашей организации по токену (Bot API MAX); у платформы нет API личного аккаунта — раздел "
              "«Мессенджеры»"},
    {"id": "vk", "cat": "messengers", "title": "VK (сообщество)", "state": "info", "owner": True,
     "about": "Сообщения сообщества по ключу сообщества (Bots Long Poll); личные сообщения VK новым приложениям "
              "недоступны — раздел «Мессенджеры»"},
]


def _claude(*args: str, home: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    """``env`` — добавочные переменные (секрет клиента OAuth): только этому процессу, в журнал не пишутся."""
    full = {**os.environ, **({"CLAUDE_CONFIG_DIR": str(home)} if home else {}), **(env or {})}
    try:
        return subprocess.run(["claude", "mcp", *args], capture_output=True, text=True, timeout=TIMEOUT,
                              env=full if home or env else None)  # None — окружение пульта (владелец)
    except FileNotFoundError:                    # Claude Code не установлен: список пуст, добавление — понятной ошибкой
        return subprocess.CompletedProcess(["claude", "mcp", *args], 127, "",
                                           "Claude Code не установлен — сначала «Войти в Claude» в боте или панели")


def claude_dir() -> Path:
    """Папка Claude Code владельца."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def secrets_dir(home: Path | None) -> Path:
    """Ключи своих серверов пульта: у владельца — ``~/.config/gas-pult/integrations``, у человека — рядом с его папкой
    Claude Code (``people/<id>/integrations``). Папка 0700, файлы 0600."""
    d = (home.parent if home else config.config_dir()) / "integrations"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    d.chmod(0o700)
    return d


def rclone_token(text: str) -> str:
    """Токен из ответа ``rclone authorize "drive"``: JSON с access/refresh_token (как есть или между ---> и <---),
    либо строка base64 с ним же. Возвращает JSON одной строкой."""
    text = str(text or "").strip()
    cands = []
    if "{" in text and "}" in text:
        cands.append(text[text.index("{"):text.rindex("}") + 1])
    for blob in re.findall(r"[A-Za-z0-9+/=_-]{40,}", text):
        try:
            cands.append(base64.urlsafe_b64decode(blob + "=" * (-len(blob) % 4)).decode())
        except (ValueError, UnicodeDecodeError):
            pass
    for c in cands:
        try:
            d = json.loads(c)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("token"), str):       # {"token": "{…}"} из base64 rclone
            try:
                d = json.loads(d["token"])
            except ValueError:
                continue
        if isinstance(d, dict) and (d.get("refresh_token") or d.get("access_token")):
            return json.dumps(d, separators=(",", ":"))
    raise ValueError("не похоже на ответ rclone authorize: нужен текст с access_token и refresh_token")


def rclone_bin() -> str:
    return shutil.which("rclone") or next((str(x) for x in (Path.home() / ".local/bin/rclone",) if x.is_file()), "")


def search_env(vals: dict, key_file: Path) -> tuple[dict, str]:
    """Веб-поиск (``base_mcp.py search``): проверка полей → (окружение сервера, ключ). Ключ — только в файл
    ``key_file``; в окружении — путь к нему."""
    engine = vals.get("engine") or SEARCH_ENGINES[0]["v"]
    if engine not in {e["v"] for e in SEARCH_ENGINES}:
        raise ValueError("выберите сервис поиска из списка")
    key = vals["token"]
    if len(key) > 400 or any(c.isspace() for c in key):
        raise ValueError("ключ — одна строка без пробелов")
    env = {}
    if engine == "yandex":
        if not re.match(r"^[a-z0-9]{6,40}$", vals.get("folder", "")):
            raise ValueError("для Яндекса нужен ID каталога Yandex Cloud (b1g…)")
        env["GAS_SEARCH_FOLDER"] = vals["folder"]
    return env | {"GAS_SEARCH_ENGINE": engine, "GAS_SEARCH_KEY_FILE": str(key_file)}, key


def own_folder(folder: str, home: Path) -> str:
    """Папка документов человека — только внутри его собственной папки (``people/<id>/``). Всё остальное — отказ:
    ``~``, ``..``, ссылки-обходы (проверка по realpath), несколько папок через «:». Возвращает абсолютный путь."""
    root = home.parent.resolve()
    if ":" in folder or folder.startswith("~"):
        raise ValueError("папка с документами — только внутри вашей папки на сервере; напишите имя, например documents")
    raw = Path(folder)
    target = (raw if raw.is_absolute() else root / raw).resolve()
    if target != root and root not in target.parents:
        raise ValueError("папка с документами — только внутри вашей папки на сервере")
    return str(target)


def icloud_creds(user: str, token: str) -> tuple[str, str]:
    """Apple ID и пароль приложения Apple (16 латинских букв) — проверка формата; общая для хозяина, человека и
    пространства (space_mcp) и для «Проверить» (calkeys.icloud_check). Пароль приводится к виду ``abcdefghijklmnop``."""
    user, pw = str(user or "").strip(), str(token or "").lower().replace(" ", "")
    if not re.match(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,}$", user, re.I):
        raise ValueError("Apple ID — адрес почты, например name@icloud.com")
    if not APPLE_PW.match(pw):
        raise ValueError("пароль приложения Apple — 16 латинских букв (abcd-efgh-ijkl-mnop); обычный пароль "
                         "Apple ID не подходит")
    return user, pw


GCAL_URL = re.compile(r"^https://calendar\.google\.com/calendar/ical/\S+\.ics$")


def gcal_url(raw: str) -> str:
    """Секретная ссылка iCal Google Календаря — или ValueError. Общая для хозяина и для пространства (space_mcp)."""
    url = str(raw or "").strip()
    if not GCAL_URL.match(url):
        raise ValueError("нужна секретная ссылка iCal: https://calendar.google.com/calendar/ical/…/basic.ics")
    return url


def docs_folder(vals: dict, home: Path | None) -> str:
    """Папка с файлами из формы: у человека — только внутри его папки (``people/<id>/``)."""
    folder = " ".join(str(vals.get("folder") or ("documents" if home is not None else "~/Документы")).split())
    if len(folder) > 300 or "\n" in folder or ".." in Path(folder).parts:
        raise ValueError("папка — путь на сервере, например ~/Документы")
    if home is not None:
        folder = own_folder(folder, home)
    Path(os.path.expanduser(folder)).mkdir(parents=True, exist_ok=True)
    return folder


def workspace_config(name: str, vals: dict, home: Path | None) -> dict:
    """«Рабочая память» (``workspace/``): MCP-сервер этого человека; хук выгрузки ставит ``Mcp.add`` после него."""
    from gas_pult.workspace import store
    if name != WORKSPACE:
        raise ValueError(f"у рабочей памяти одно название — {WORKSPACE}")      # по нему хук узнаёт свои инструменты
    ws = f"m:{home.parent.name}" if home else "owner"
    env = {"GAS_WS_ID": ws, "GAS_WS_ROOT": str(store.folder(config.data_dir(), ws)),
           "GAS_WS_FILES": os.path.expanduser(docs_folder(vals, home)),
           "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    return {"type": "stdio", "command": sys.executable or "python3", "args": ["-m", "gas_pult.workspace", "mcp"],
            "env": env}


def builtin(p: dict, name: str, vals: dict, home: Path | None) -> dict:
    """Свой сервер пульта (``base_mcp.py``): ключ — в файл 0600, в настройки Claude Code — команда и пути."""
    env: dict[str, str] = {}
    d = secrets_dir(home)
    if p["server"] == "search":
        f = d / f"{name}.key"
        env, key = search_env(vals, f)
        config.write_private(f, key + "\n")
    elif p["server"] == "docs":
        folder = docs_folder(vals, home)
        return {"type": "stdio", "command": sys.executable or "python3", "args": [str(DOCS_SERVER)],
                "env": {"GAS_DOCS_DIRS": folder, "GAS_DOCS_INDEX": str(d / f"{name}.docs.sqlite")}}
    elif p["server"] == WORKSPACE:
        return workspace_config(name, vals, home)
    elif p["server"] == "notion":
        from gas_pult.connectors import _core, notion_mcp
        key = vals["token"].strip()
        try:
            notion_mcp.check(key)
        except _core.ToolError as e:
            raise ValueError(str(e)) from None
        f = d / f"{name}.key"
        config.write_private(f, key + "\n")
        return {"type": "stdio", "command": sys.executable or "python3", "args": [str(NOTION_SERVER)],
                "env": {"GAS_NOTION_KEY_FILE": str(f)}}
    elif p["server"] == "mail":
        from gas_pult import mailsetup
        kd = d / f"{name}.mail"
        kd.mkdir(exist_ok=True, mode=0o700)
        kd.chmod(0o700)
        got = mailsetup.connect(vals["user"], vals["token"], kdir=kd)
        if got.get("state") != "connected":
            why = (got.get("receive") or {}).get("why") or got.get("why") or "почта не подключилась"
            raise ValueError(why)
        return {"type": "stdio", "command": sys.executable or "python3", "args": [str(MAIL_SERVER)],
                "env": {"GAS_MAIL_KEY_DIR": str(kd)}}
    elif p["server"] == "calendar-ics":
        url = gcal_url(vals["token"])
        kd = d / f"{name}.calendar"
        kd.mkdir(exist_ok=True, mode=0o700)
        kd.chmod(0o700)
        config.write_private(kd / "calendar-google.json", json.dumps({"kind": "ics", "url": url}) + "\n")
        return {"type": "stdio", "command": sys.executable or "python3", "args": [str(CAL_SERVER)],
                "env": {"GAS_CAL_KEY_DIR": str(kd), "GAS_CAL_WRITE": "0"}}
    elif p["server"] == "calendar":
        user, pw = icloud_creds(vals["user"], vals["token"])
        if vals.get("write") not in ("0", "1"):
            raise ValueError("выберите: только чтение или можно создавать")
        kd = d / f"{name}.calendar"
        kd.mkdir(exist_ok=True, mode=0o700)
        kd.chmod(0o700)
        config.write_private(kd / "calendar-icloud.json", json.dumps(
            {"kind": "caldav", "url": "https://caldav.icloud.com/", "user": user, "app_password": pw}) + "\n")
        return {"type": "stdio", "command": sys.executable or "python3", "args": [str(CAL_SERVER)],
                "env": {"GAS_CAL_KEY_DIR": str(kd), "GAS_CAL_WRITE": vals["write"]}}
    else:
        exe = rclone_bin()
        if not exe:
            raise ValueError("на сервере нет rclone: владелец ставит его один раз (rclone.org/install)")
        f = d / f"{name}.rclone.conf"
        config.write_private(f, f"[gdrive]\ntype = drive\nscope = drive\ntoken = {rclone_token(vals['token'])}\n")
        env |= {"RCLONE_CONFIG": str(f), "GAS_DRIVE_REMOTE": "gdrive", "GAS_DRIVE_RCLONE": exe}
    return {"type": "stdio", "command": sys.executable or "python3", "args": [str(BASE_SERVER), p["server"]],
            "env": env}


def values_of(p: dict, values: dict) -> dict:
    """Значения полей шаблона: пустое — первый вариант выбора; обязательное пустое — ошибка с названием поля."""
    vals = {f["key"]: str(values.get(f["key"], "")).strip() or (f["options"][0]["v"] if f.get("options") else "")
            for f in p["fields"]}
    for f in p["fields"]:
        if not vals[f["key"]] and not f.get("optional"):
            raise ValueError(f"заполните поле «{f['label']}»")
    return vals


def http_config(p: dict, vals: dict) -> dict:
    """Настройка сервера по адресу (``type: http``): адрес, заголовок с ключом, id клиента OAuth."""
    url = p["url"].format(**{k: v.rstrip("/") for k, v in vals.items()})
    if not url.startswith("https://") and not re.match(r"^http://(localhost|127\.|192\.168\.|10\.)", url):
        raise ValueError("адрес должен начинаться с https://")
    cfg: dict = {"type": "http", "url": url}
    headers = {f["header"]: f["format"].format(vals[f["key"]]) for f in p["fields"]
               if f.get("header") and vals[f["key"]]}
    if headers:
        cfg["headers"] = headers
    oauth = next((vals[f["key"]] for f in p["fields"] if f.get("oauth_client")), "")
    if oauth:
        if not re.match(r"^[\w.-]{4,200}$", oauth):
            raise ValueError("ID клиента OAuth — без пробелов, как в консоли сервиса")
        cfg["oauth"] = {"clientId": oauth}
    return cfg


class Mcp:
    def __init__(self):
        self.cache: tuple[float, list[dict]] = (0, [])          # владелец (~/.claude.json)
        self.caches: dict[str, tuple[float, list[dict]]] = {}   # люди: папка → (когда, список)
        self._busy: set[str] = set()                            # папки, где фоновое обновление уже идёт

    def connected(self, match: str, home: Path | None = None) -> dict | None:
        """Коннектор claude.ai подключён? Ищем «claude.ai …match…» со статусом ✔ (свежий список)."""
        return next((s for s in self.list(fresh=True, home=home)
                     if s["name"].startswith("claude.ai ") and match.lower() in s["name"].lower()), None)

    def _cached(self, home: Path | None) -> tuple[float, list[dict]]:
        return self.caches.get(str(home), (0, [])) if home else self.cache

    def _store(self, home: Path | None, value: tuple[float, list[dict]]):
        if home:
            self.caches[str(home)] = value
        else:
            self.cache = value

    def age(self, home: Path | None = None) -> int | None:
        """Сколько секунд назад опрошены серверы; None — ещё не опрашивали."""
        at = self._cached(home)[0]
        return int(time.time() - at) if at else None

    def _refresh_bg(self, home: Path | None):
        key = str(home)
        if key not in self._busy:
            self._busy.add(key)

            def go():
                try:
                    self.list(fresh=True, home=home)
                except Exception:      # фоновое обновление не должно ничего ронять
                    pass
                finally:
                    self._busy.discard(key)
            threading.Thread(target=go, daemon=True).start()

    def list(self, fresh: bool = False, home: Path | None = None) -> list[dict]:
        """``fresh`` — опросить серверы сейчас. Иначе: список моложе 30 с — отдать; старше, но есть — отдать сразу, а
        статусы обновить фоном; списка ещё не было — дождаться. «Интеграции» открывались 8–10 с, потому что
        ``claude mcp list`` опрашивает все серверы (жучок c61216d5)."""
        cached = self._cached(home)
        if not fresh and cached[0]:
            if time.time() - cached[0] >= 30:
                self._refresh_bg(home)
            return cached[1]
        out = []
        for line in _claude("list", home=home).stdout.splitlines():
            if m := LINE.match(line.strip()):
                name = m["name"]
                out.append({"name": name, "target": m["target"], "ok": m["mark"] == "✔", "state": m["state"],
                            "removable": not name.startswith(("claude.ai ", "plugin:"))})
        self._store(home, (time.time(), out))
        return out

    def add(self, preset_id: str, name: str, values: dict, home: Path | None = None) -> str:
        p = next((x for x in PRESETS if x["id"] == preset_id), None)
        if not p:
            raise ValueError("нет такого шаблона")
        if not NAME.match(name):
            raise ValueError("имя: латиница в нижнем регистре, цифры, - или _ (2–41 знак)")
        vals = values_of(p, values)
        if p["type"] == "http":
            cfg = http_config(p, vals)
        elif p["type"] == "builtin":
            cfg = builtin(p, name, vals, home)
        else:
            cmd = shlex.split(vals["command"])
            env = dict(line.split("=", 1) for line in vals.get("env", "").splitlines() if "=" in line)
            cfg = {"type": "stdio", "command": cmd[0], "args": cmd[1:], "env": {k.strip(): v.strip()
                                                                                 for k, v in env.items()}}
        secret = next((vals[f["key"]] for f in p["fields"] if f.get("oauth_secret")), "")
        args = ("add-json", name, json.dumps(cfg), "-s", "user")
        r = (_claude(*args, "--client-secret", home=home, env={"MCP_CLIENT_SECRET": secret}) if secret
             else _claude(*args, home=home))
        if r.returncode != 0:
            raise ValueError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip()
                             else "claude mcp add-json не сработал")
        if name == WORKSPACE and p.get("server") == WORKSPACE:
            from gas_pult.workspace import setup
            setup.install(home or claude_dir(), setup.command(cfg["env"]))
        self._store(home, (0, []))
        status = next((s for s in self.list(fresh=True, home=home) if s["name"] == name), None)
        return (("✔ подключён" if status["ok"] else f"добавлен, но пока не отвечает: {status['state']}")
                if status else "добавлен") + (f". {p['after']}" if p["after"] else "")

    def remove(self, name: str, home: Path | None = None) -> str:
        if not NAME.match(name):
            raise ValueError("этот сервер удаляется не отсюда")
        r = _claude("remove", name, "-s", "user", home=home)
        if name == WORKSPACE:                                # хук — вместе с сервером; сохранённое живёт до срока
            from gas_pult.workspace import setup
            setup.install(home or claude_dir(), remove=True)
        self._store(home, (0, []))
        if r.returncode != 0:
            raise ValueError((r.stderr or r.stdout).strip() or "не удалось удалить")
        for f in (f"{name}.key", f"{name}.rclone.conf", f"{name}.docs.sqlite"):   # ключ и индекс — вместе с ним
            (secrets_dir(home) / f).unlink(missing_ok=True)
        for sub, pats in ((".calendar", ("calendar-*.json",)), (".mail", ("mail-*.json", "mailstatus-*.json"))):
            kd = secrets_dir(home) / f"{name}{sub}"              # папка с файлом пароля (календарь, почта)
            if kd.is_dir() and not kd.is_symlink():
                for pat in pats:
                    for x in kd.glob(pat):
                        x.unlink(missing_ok=True)
                try:
                    kd.rmdir()
                except OSError:
                    pass
        return "удалён"
