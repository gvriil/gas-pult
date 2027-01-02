"""Права на пути API панели (план модульного монолита, docs/MONOLITH-PLAN.md, шаг 1): кто куда может — одной
таблицей рядом с маршрутами. Перенесено из ``webapp.py`` без изменений; ``webapp`` реэкспортирует все имена.

Таблицы: ``OWNER_ONLY`` (только владелец), ``ADMIN_OK`` (что из владельческого можно админу), ``MEMBER_ONLY``,
``CONFIRM`` (команды на сервере — через подтверждение кодом), ``TERMS_FREE`` / ``COUNTRY_FREE`` (до условий и страны),
``SPACE_OK`` (тестировщику пространства), ``FOCUS_GET`` / ``FOCUS_POST`` / ``FOCUS_NO_W`` (фокус-ссылка),
``DEMO_GET`` / ``DEMO_POST`` (демо-ссылка), ``FOCUS_PROJ_*`` (фокус-ссылка на проект), ``BUDGET_PATHS`` (расход
пространства).
"""

import re

STT_STREAM = "/api/stt/stream"                            # голос потоком: WebSocket → служба T-one (задача 46)

# Только владельцу: выполнение команд, закрытие сессий, ключи, модели, люди.
TERM = ("/api/term", "/api/run/term", "/api/commands/term", "/api/term/type", "/api/term/key", "/api/term/close")
OWNER_ONLY = {"/api/bridge/devices", "/api/bridge/pair", "/api/bridge/revoke", "/api/bridge/log",
              "/api/bridge/drafts", "/api/bridge/confirm", "/api/bridge/reject", "/api/bridge/private",
              "/api/focus/browser", "/api/focus/auto",
              "/api/media", "/api/project/file", "/api/run", "/api/commands/run", "/api/commands/mark",
              "/api/commands/output", "/api/close",
              "/api/keys", "/api/keys/remove", "/api/providers", "/api/provider-accounts",
              "/api/voice/choose",
              "/api/models", "/api/openrouter/start", "/api/openrouter/info", "/api/openrouter/models",
              "/api/people", "/api/people/role", "/api/people/remove", "/api/people/name", "/api/fallback", "/api/team",
              "/api/cost/limits", "/api/cost/decide",
              "/api/model/default", "/api/balance/clear", "/api/module/delete", *TERM,
              "/api/stopped/clear",
              "/api/desktop/open",
              "/api/tracks", "/api/tracks/act", "/api/attention", "/api/attention/snooze",
              "/api/deadlines", "/api/board",
              "/api/overview",
              "/api/tasks/run",
              "/api/focus/asks", "/api/focus/ask/allow",
              "/api/spaces", "/api/invite/new", "/api/space/task", "/api/space/connect", "/api/space/budget/add",
              "/api/setup/status", "/api/setup/login", "/api/setup/code", "/api/setup/cancel", "/api/setup/logout",
              "/api/login/code", "/api/login/check"}          # шторка «Нужен вход» (logins.py) — только владельцу
# Админ (people.py, владелец 17.11): из владельческого — только люди, приглашения, пространства (смотреть и
# подключаться) и перезапуск сессий без смены модели. Ключи, деньги, команды на сервере, пространства — нет.
OWNER_ONLY |= {"/api/devices/counts"}        # столбец «Сеансы» в «Пользователях» (devices.py, 19.12): владелец и админ
ADMIN_OK = {"/api/devices/counts", "/api/people", "/api/people/role", "/api/people/remove", "/api/people/access",
            "/api/people/name",
            "/api/spaces",
            "/api/invite/new", "/api/space/connect"}
# «/api/restart» — участнику и выше (владелец 19.12: «Другой поставщик…» у своего чата): поставщика проверяет сам
# маршрут — свой чат, открытые человеку «Поставщики», деньги (``_verify_paid_launch``); админу то же (владелец 19.12)
OWNER_ONLY |= {"/api/people/access", "/api/people/paid-models"}
OWNER_ONLY |= {"/api/q/new", "/api/q/list", "/api/q/answers"}   # анкеты клиентов (0010) — только владелец
OWNER_ONLY |= {"/api/outbox", "/api/voice/recent"}      # тексты сообщений и расшифровок — только владелец
# Интеграции на чат посреди чата — перезапуск окна, как /api/restart: владелец и админ (включить выключенное = доступ)
OWNER_ONLY |= {"/api/chat/mcp"}
# «одна кнопка» (voicecard.py): карточка из сказанного; в пространстве — разбор по словам, без модели владельца
SPACE_VOICE = {"/api/voice/card"}
OWNER_ONLY |= {"/api/place"}                                       # «одно окно»: куда положить поручение (place.py)
OWNER_ONLY |= {"/api/spend"}                                       # расход по ценам API (spend.py)
OWNER_ONLY |= {"/api/subscriptions"}                               # подписки и лимиты (subscriptions.py, GAS-78)
OWNER_ONLY |= {"/api/codex", "/api/codex/model", "/api/codex/login"}   # Codex — подписка владельца (30.11)
ADMIN_OK |= {"/api/chat/mcp"}
# Подтверждение кодом (аудит 09.11): сессия браузера моложе суток (``webauth.CONFIRM_FRESH``) выполняет команды на
# сервере и пишет в терминал только после кода — ответ 403 ``{"code": "confirm", "confirm": "code"}``, панель покажет
# «Подтвердите кодом» и повторит запрос. Mini App в Telegram — доверенное устройство (код ушёл бы в тот же Telegram);
# фокус-ссылка — права и окно задал владелец, код ей прийти некуда.
CONFIRM = {"/api/run", "/api/run/term", "/api/tasks/run", "/api/desktop/open", "/api/commands/run",
           "/api/commands/term", "/api/term/type",
           "/api/term/key",
           "/api/tty/type", "/api/tty/key"}
CONFIRM_API = ("/api/confirm/start", "/api/confirm/verify", "/api/confirm/check")
# Участнику и владельцу, в том числе чтение: интеграции — у каждого свои (его папка Claude Code), наблюдателю — нет.
MEMBER_ONLY = {"/api/mcp", "/api/mcp/connected", "/api/calendars/icloud/check"}
# Живой терминал (задача 50): клавиши и текст прямо в окно, вся история tmux. Только в режиме разработчика (владелец
# и участник с «Экраном терминала» не в простом режиме — ``H.dev_tty``); наблюдателю, пространству и фокусу — нет.
TTY = ("/api/tty", "/api/tty/type", "/api/tty/key", "/api/tty/size")
MEMBER_ONLY |= set(TTY) | {"/api/focus/list"}     # «Фокус-ссылки»: свои — участнику и выше
# «Корзина чатов» (владелец 19.12): участнику и админу — только свои чаты (журнал в их папке Claude Code); сервер
# фильтрует
# по человеку (``Panel.chat_trash_list / chat_restore / chat_delete(person=)``): чужого нет ни в списке, ни по id
MEMBER_ONLY |= {"/api/chat/trash"}
PERSONAL_TASKS = {"/api/tasks", "/api/tasks/add", "/api/tasks/update", "/api/tasks/remove"}
MEMBER_ONLY |= PERSONAL_TASKS      # T550: свои задачи — участнику и админу; владелец — свой список (routes/tasks.py)
OWNER_PRESETS = {"stdio"}               # своя программа на сервере — только владельцу
SELFTEST = "/api/selftest"               # автотест поставщиков (selftest.py): итог и «Проверить сейчас» — владельцу
OWNER_ONLY |= {SELFTEST}
# Ссылки и терминал (владелец 17.11): вкладка в Chrome рабочего стола, выбор «где открыть» по сайту, окно ubuntu-shell
OWNER_ONLY |= {"/api/desktop/url", "/api/links/prefs", "/api/shell/open"}
OWNER_ONLY |= {"/api/shell/list", "/api/shell/new", "/api/shell/hide", "/api/shell/end"}   # вкладки терминала
OWNER_ONLY |= {"/api/calendars/keys", "/api/calendars/key", "/api/calendars/key/remove"}   # секреты календарей
# Мессенджеры «как пользователь» (messengers/, 22.11): у каждого человека свои сессии и переписка (T327)
MESSENGERS = ("/api/messengers", *(f"/api/messengers/{x}" for x in (
    "consent", "off", "tg/login", "tg/code", "tg/password", "link", "pair", "chats", "allow", "history-erase",
    "token", "reconnect")))
# Почта за 1–2 шага (mailsetup.py): ящики лежат у пользователя сервера — владельцу; пространствам — позже.
MAILBOX = ("/api/mailbox", "/api/mailbox/detect", "/api/mailbox/connect", "/api/mailbox/recheck", "/api/mailbox/revoke")
# «Входящие» с колокольчиком (inbox.py): мосты и почта лежат у пользователя сервера — владельцу; пространствам — позже.
INBOX = ("/api/inbox", "/api/inbox/chat", "/api/inbox/read", "/api/inbox/reply", "/api/inbox/task",
         "/api/inbox/replies", "/api/inbox/reply/yes", "/api/inbox/reply/no")
# Свои каналы у каждого человека (решение штаба 21.12, T327; 0015, 0014): участник и админ — только в своей папке
# ``people/<uid>`` (messengers.person), владелец — в своей; наблюдатель, пространство и фокус-ссылка — закрыто.
# «Мессенджер» (hub/, T592): люди и агенты с каналами; своя база у каждого человека, как у мостов.
HUB = ("/api/hub", "/api/hub/feed", "/api/hub/entity", "/api/hub/channel", "/api/hub/user", "/api/hub/import",
       "/api/hub/merge", "/api/hub/send", "/api/hub/send/state", "/api/hub/matches", "/api/hub/signals",
       "/api/hub/match", "/api/hub/mark", "/api/hub/folder")
# «Черновики» во «Входящих» (digests.py): фоновый разбор своих чатов и файлов; открыт там же, где «Входящие»
DIGESTS = ("/api/digests", "/api/digests/prefs", "/api/digests/run", "/api/digests/act")
MEMBER_ONLY |= set(MESSENGERS) | set(MAILBOX) | set(INBOX) | set(HUB) | set(DIGESTS)
# Каналы пространства (владелец 28.12, space_channels.py): в пространствах из ``space_channels`` (config.toml) человек
# подключает свои мессенджеры и почту; папка — у пространства. В остальных — закрыто (SPACE_CLOSED). «Сделать задачей»
# ведёт в личный список (T550) — он в пространстве закрыт, поэтому не входит; связь с людьми пульта
# (``hub/user``) — тоже: их человеку пространства не видно. По ссылке на пространство — нет.
SPACE_CHANNELS = frozenset({*MESSENGERS, *MAILBOX, *INBOX, *HUB, *DIGESTS} - {"/api/inbox/task", "/api/hub/user"})
OWNER_ONLY |= {"/api/project/delete", "/api/project/purge",   # удаление, архив и привязка папки —
               "/api/project/delete-preview", "/api/project/bind"}                                 # владельцу (GAS-24)
# «Переименовать» и «О проекте» (владелец 19.12): и у человека — для проекта, который он создал (``by`` в
# projects.json); чужой и прежний (владельческий) — «проекта нет» (``Panel.own_project``); архив и удаление —
# по-прежнему владельцу
# Брифинг первого лица (GAS-18, brief.py): почта и календарь владельца — только ему
BRIEF = ("/api/brief", "/api/brief/prefs", "/api/brief/act")
OWNER_ONLY |= set(BRIEF)
CONFIRM |= {"/api/desktop/url", "/api/shell/open", "/api/shell/new", "/api/shell/end"}
# Мобильный вид сайтов в «Браузере» (deskmobile.py, 21.11): как сам стол — только владельцу и после кода
OWNER_ONLY |= {"/api/desktop/mobile"}
CONFIRM |= {"/api/desktop/mobile"}
# Вкладки Chrome стола на телефоне (desktabs.py, 22.11): список, миниатюры, открыть/закрыть/адрес — как сам стол
DESK_TABS = ("/api/desktop/tabs", "/api/desktop/tabs/shot", "/api/desktop/tabs/act")
OWNER_ONLY |= set(DESK_TABS)
CONFIRM |= set(DESK_TABS)
# Платежи (billing/, владелец 22.11: «не экономим на безопасности платежей») — только владельцу; изменения — после
# кода подтверждения. Список путей совпадает с ``billing.api.PATHS`` (тест test_billing_boundary).
BILLING_GET = ("/api/billing/plans", "/api/billing/invoices", "/api/billing/invoice")
BILLING_POST = ("/api/billing/plan", "/api/billing/invoice/new", "/api/billing/invoice/issue",
                "/api/billing/invoice/pay", "/api/billing/invoice/void")
OWNER_ONLY |= {*BILLING_GET, *BILLING_POST}
CONFIRM |= set(BILLING_POST)
FUNNEL = "/api/funnel"                   # воронка продукта (funnel.py, аудит 22.11): свод по всем людям — владельцу
OWNER_ONLY |= {FUNNEL}

# Вид панели (роль интерфейса и тумблеры возможностей) — своя настройка человека; потолок задаёт владелец.
PERSONA = "/api/persona"
# До согласия с условиями использования (terms.py) — только это; остальное API отвечает 403 с code="terms".
TERMS_FREE = {"/api/meta", "/api/whatsnew", "/api/terms", "/api/terms/accept", "/api/logout", "/api/help/ask",
              "/api/help/feedback", "/api/prefs", PERSONA}
# Помощник «? Подсказать» — любому вошедшему (и наблюдателю), а на экране входа — и до входа.
HELP_OPEN = ("/api/help/ask", "/api/help/feedback")
# Почта для входа и оповещений (emailcode.py) — своя у каждого вошедшего, в том числе у наблюдателя.
EMAIL_OWN = ("/api/email", "/api/email/bind", "/api/email/confirm", "/api/email/remove", "/api/email/options")
# Вход по почте и второй фактор — до входа (свои лимиты по адресу и IP).
EMAIL_LOGIN = ("/api/login/email/start", "/api/login/email/verify", "/api/login/2fa")
# Ключи входа (passkeys.py): свои у каждого вошедшего; вход по ключу — до входа (лимит по IP).
PASSKEY_OWN = ("/api/passkeys", "/api/passkeys/options", "/api/passkeys/add", "/api/passkeys/remove")
# Активные сеансы (devices.py, 19.12): свои — у каждого вошедшего; чужие (uid) — владелец и админ (проверяет маршрут).
DEVICES_OWN = ("/api/devices", "/api/devices/end", "/api/devices/end-others")
PASSKEY_LOGIN = ("/api/login/passkey/options", "/api/login/passkey/verify")
# Вход через Google и Яндекс ID (oidc.py): привязки — свои у каждого вошедшего; сам вход — переходами браузера.
OIDC_OWN = ("/api/oidc", "/api/oidc/link", "/api/oidc/unlink")
OIDC_PATH = re.compile(r"^/api/login/oidc/(google|yandex)/(start|back)$")
# Уведомления на телефон (webpush.py): подписки и «ящик» — свои у каждого вошедшего, в том числе у наблюдателя.
PUSH_OWN = ("/api/push/key", "/api/push/subscribe", "/api/push/unsubscribe", "/api/push/devices", "/api/push/test",
            "/api/push/last", "/api/notify/prefs")   # и каналы/события (notifyroute.py): менять — владелец
# «Сообщить по готовности» из строки статуса — и наблюдателю: только уведомление ему же в бот.
NOTIFY_DONE = "/api/notify-done"
# «Отзыв» (feedback.py): написать может каждый вошедший, в том числе наблюдатель и пространство.
FEEDBACK = "/api/feedback"
# Отметки короткого тура (пройден / «Не сейчас») — настройка самого человека: менять может и наблюдатель.
TOUR = "/api/tour"
# До выбора страны (country.py) — ещё и выбор страны; остальное — 403 с code="country".
COUNTRY_FREE = TERMS_FREE | {"/api/country"}
# Репозитории GitHub в сессии (задача 43, repos.py): к своей сессии — владелец и тестировщик пространства.
REPOS = ("/api/repos", "/api/repos/add", "/api/repos/remove")
# Тестировщик демо-пространства (задача 31): только это — и только с окнами своего пространства (spaces.Routed.scope).
# Остальное (папки и модули владельца, файлы, интеграции, ключи, люди, модели, расход владельца) — 403 code=space.
USES = "/api/uses"                      # панель отмечает открытые экраны и листы (features.py): только id, без людей
MEMORY = ("/api/memory", "/api/memory/add", "/api/memory/edit", "/api/memory/delete", "/api/memory/restore",
          "/api/memory/toggle")       # «Что пульт помнит обо мне» (personal_memory): свои сведения, человек с аккаунтом
SPACE_OK = TERMS_FREE | set(PUSH_OWN) | set(DEVICES_OWN) | set(TTY) | {USES, FEEDBACK, "/api/mcp",
    "/api/sessions", "/api/country", "/api/prefs", TOUR, "/api/activity", "/api/last", "/api/screen", "/api/ask",
    "/api/hint", "/api/history", "/api/chat/mode", "/api/chat/modes", *MEMORY, "/api/space/remind",
    "/api/chat/pin", "/api/chat/pins", "/api/notices", "/api/notices/seen",
    "/api/tts", "/api/tts/warm", "/api/stt", "/api/voice/cards",
    "/api/scenarios",
    "/api/new",
    "/api/send", "/api/resend", "/api/key", "/api/select", "/api/command", "/api/rename", "/api/help/call",
    "/api/revive",
    "/api/space/sessions", "/api/space/close", "/api/space/resume", "/api/space/delete", "/api/space/restore",
    "/api/space/files", "/api/space/upload", "/api/space/download", "/api/upload", STT_STREAM, *REPOS,
    "/api/invite/device", "/api/invite/qr", "/api/link/tg", *("/api/passkeys", "/api/passkeys/options",
                                                            "/api/passkeys/add", "/api/passkeys/remove"),
}
# «Проекты» пространства (GAS-38): папки home/projects/<имя>, их чаты, «Новый чат в проекте», «Продолжить», «Новый
# проект» — только в своём пространстве (Handler.sp, space_projects.parse). Меню проекта, закрепления — нет.
SPACE_PROJ = ("/api/projects", "/api/project", "/api/project/sessions", "/api/project/history", "/api/project/session",
              "/api/project/resume", "/api/project/new")
# Действия над СВОИМ окном (владелец 19.12: «интерфейс и подменю у всех как у хозяина»): усилие, «сообщить, когда ответ
# готов», уровень уведомлений. Окно берётся общим разрешением ``w`` — только окна своего пространства; чужое окно — 404
# (test_space_isolation). Модель и перезапуск здесь нет: модель — деньги владельца, их открывает уровень «амбассадор»
# (``SPACE_AMB``), перезапуск чужого чата — отказ внутри маршрута.
SPACE_OWN_WINDOW = ("/api/effort", "/api/notify-done", "/api/notify/level")
SPACE_OK |= set(SPACE_OWN_WINDOW)
# «Сохранить вход» по ссылке на пространство: обработчик отдаёт только записи ссылки этого устройства (routes/focus.py)
SPACE_OK |= {"/api/focus/auth", "/api/focus/auth/email", "/api/focus/auth/email/verify", "/api/focus/auth/tg",
             "/api/focus/auth/key", "/api/focus/auth/key/verify"}
# Удалить чат и вернуть из корзины — один адрес и для владельца, и для участника (0015): обработчик сам находит, чей чат
# (``routes.projects.chat_where``); участнику — только своё пространство, чужое окно и проект — «нет».
SPACE_CHAT = ("/api/chat/delete", "/api/chat/restore", "/api/chat/trash", "/api/chat/move")
SPACE_OK |= set(SPACE_CHAT)
# Удалить проект — тот же один адрес (``routes.projects.project_delete`` узнаёт проект пространства по id
# ``s:<имя>:<папка>``). Он же в OWNER_ONLY: не-владельцу вне пространства по-прежнему «только владелец»; человеку в
# СВОЁМ пространстве роль-ворота его пропускают (``SPACE_SHARED``), а свой проект проверяет сам маршрут.
SPACE_SHARED = frozenset({"/api/project/delete"})
SPACE_OK |= SPACE_SHARED
# Закрепить открытый чат и свой порядок в списке — личные настройки человека (``pins[uid]``, ``order[uid]``): один
# адрес для владельца и участника (0015). Окно берётся общим разрешением — только своё; закрепление проектов
# пространства — позже.
SPACE_PERSONAL = ("/api/pin", "/api/order")
SPACE_OK |= set(SPACE_PERSONAL)
SPACE_OK |= set(SPACE_PROJ)
# «Инструкции» пространства и его проектов (instr_space.py): описание, файлы-контекст — только своего пространства.
SPACE_OK |= {"/api/instr", "/api/instr/file", "/api/instr/file/remove", "/api/instr/text"}
# Свои интеграции пространства (GAS-38 (в), space_mcp.py): список, «Подключить», «Отключить» — только своего.
SPACE_MCP = ("/api/space/mcp", "/api/space/mcp/add", "/api/space/mcp/remove")
SPACE_OK |= set(SPACE_MCP) | {"/api/calendars/icloud/check"}      # «Проверить» iCloud перед подключением
# Черновики действий коннекторов (drafts.py): список, «Да», «Нет» — только свои (владельца или своего пространства);
# «Да» — как команда на сервере: свежей сессии браузера — после кода.
DRAFTS = ("/api/drafts", "/api/drafts/yes", "/api/drafts/no", "/api/drafts/retry")   # retry — снова ждёт «Да»
SPACE_OK |= set(DRAFTS) | set(CONFIRM_API)      # «Да» с нового входа просит код — без этих адресов был тупик (28.12)
# Свои задачи и «одна кнопка» (0015, T607): у каждого человека пространства свой файл (``mytasks``), как у участника;
# чужого списка и списка владельца он не видит. «Одна кнопка» в пространстве разбирает по словам, без модели владельца.
# Включает владелец по пространствам: ``assistant_spaces = ["имя"]`` в config.toml; по умолчанию — выключено везде.
SPACE_OK |= PERSONAL_TASKS | SPACE_VOICE
SPACE_ASSISTANT = frozenset(PERSONAL_TASKS | SPACE_VOICE)     # только для пространств из ``assistant_spaces``
CONFIRM |= {"/api/drafts/yes", "/api/hub/send"}   # отправка из «Мессенджера» — как «Да»: свежая сессия браузера
# Амбассадор (владелец 18.12, ``people.LEVELS``): тестировщик, которому владелец в «Людях» открыл смену модели чата в
# своём пространстве. Тестировщику — 403 code=space, как раньше; владельцу — любое пространство; админу — смотреть
# список (смену модели отказывает маршрут: модель и расход — у владельца). Уровень назначает только владелец.
SPACE_AMB = {"/api/space/models", "/api/space/model"}
# Экран нового чата зовёт список интеграций владельца и подсказку «куда отнести задачу» — в пространстве их нет, но и
# ошибки человеку не нужны (19.12, alexey-354: 403 в консоли и сети при каждом новом чате): отдаём пустой ответ.
SPACE_DENIED = "Это действие доступно только владельцу пульта"            # отказ человеку пространства (code=space)
SPACE_EMPTY = {"/api/mcp": {"servers": [], "presets": [], "connectors": [], "cards": []},
               "/api/route": {"route": None}, "/api/cmds": {"cmds": [], "host": ""}}

# Адреса, закрытые человеку пространства, — каждый с явной меткой (владелец 19.12: «новое пространство — не
# прорабатывать заново»). Метки: «участник в своих границах» — SPACE_OK; «пусто» — SPACE_EMPTY (200 без данных);
# «владельцу» — OWNER_ONLY и SPACE_CLOSED (вход, ссылки, интеграции владельца, /api/v1 — свои пути). Адрес без
# метки — красная проверка rules (``api_spec.unlabeled``), а не молчаливый 403 у клиента. Открыть адрес участнику —
# перенести его в SPACE_OK (его тут же проверит test_space_isolation).
SPACE_CLOSED = frozenset({
    *MESSENGERS, *MAILBOX, *INBOX, *HUB, *DIGESTS,
    "/api/active", "/api/agy", "/api/agy/prefs", "/api/bridge/bridge.mjs", "/api/bridge/claim", "/api/bridge/code",
    "/api/bridge/install.ps1", "/api/bridge/install.sh", "/api/bridge/rpc", "/api/bridge/ws", "/api/commands",
    "/api/debug/shell/end",
    "/api/debug/shell/new", "/api/debug/shells", "/api/demo/info", "/api/drafts/check", "/api/email",
    "/api/email/bind", "/api/email/confirm", "/api/email/options", "/api/email/remove", "/api/files",
    "/api/files/revoke", "/api/focus/ask", "/api/focus/ask/allow", "/api/focus/ask/state",
    "/api/focus/back", "/api/focus/back/email", "/api/focus/back/key", "/api/focus/back/key/verify",
    "/api/focus/back/email/verify", "/api/focus/back/tg", "/api/focus/bridge", "/api/focus/bridge/pair",
    "/api/focus/bridge/private", "/api/focus/bridge/revoke", "/api/focus/device", "/api/focus/device/drop",
    "/api/focus/devices", "/api/focus/extend", "/api/focus/guard/email", "/api/focus/guard/options",
    "/api/focus/list", "/api/focus/new", "/api/focus/open", "/api/focus/qr", "/api/focus/revoke", "/api/focus/send",
    "/api/folder", "/api/gate/desktop", "/api/invite", "/api/invite/check", "/api/invite/enter", "/api/login/2fa",
    "/api/login/email/start", "/api/login/email/verify", "/api/login/methods", "/api/login/oidc/{provider}/{step}",
    "/api/login/passkey/options", "/api/login/passkey/verify", "/api/login/start", "/api/login/tg",
    "/api/login/verify", "/api/mcp/add", "/api/mcp/connected", "/api/mcp/finish", "/api/mcp/login",
    "/api/mcp/remove", "/api/model", "/api/module/schedule", "/api/modules", "/api/modules/create", "/api/mt",
    "/api/mt/audio", "/api/mt/card", "/api/offer/{code}", "/api/offer/{code}/{act}", "/api/oidc", "/api/oidc/link",
    "/api/oidc/unlink", "/api/project/about", "/api/project/chat", "/api/project/update", "/api/q/{code}",
    "/api/q/{code}/live", "/api/q/{code}/open", "/api/q/{code}/save", "/api/q/{code}/stt", "/api/q/{code}/submit",
    "/api/restart", "/api/share", "/api/share/devices", "/api/share/devices/new", "/api/share/devices/revoke",
    "/api/share/done", "/api/share/file", "/api/share/list", "/api/space/model", "/api/space/models",
    "/api/v1/activity", "/api/v1/drafts", "/api/v1/files", "/api/v1/files/revoke", "/api/v1/history", "/api/v1/last",
    "/api/v1/project", "/api/v1/project/history", "/api/v1/project/sessions", "/api/v1/projects", "/api/v1/send",
    "/api/v1/sessions", "/api/v1/tasks", "/api/v1/tasks/add", "/api/v1/tasks/update", "/api/voice/preview",
})
OWNER_ONLY |= {"/api/people/level"}
# «Поставщики» человека (владелец 18.12): OpenRouter, Claude, Gemini — открывает только владелец (модель и расход).
OWNER_ONLY |= {"/api/people/providers"}
# Gemini в пространстве (шаг 2): окно «Вход Gemini» открывает владелец — вход Google делает он сам.
OWNER_ONLY |= {"/api/space/agy/login", "/api/space/codex/login"}
# «Перенести в проект…» (владелец 19.12): участнику и админу — свои чаты (окно с их ``by``) в любой проект
# списка; сервер проверяет окно (``Panel.move_api(person=)``), чужое окно — «окна уже нет»
# «Фокус-ссылки» (владелец 19.12): не владелец (участник, админ) выпускает ссылку на своё окно или свой проект и видит,
# продлевает, отзывает только свои (``by`` записи ссылки, routes/focus.py: ``own_link``). Ссылки на пространство, на
# окна и проекты владельца, «Просят доступ» (asks), «Браузер», «Новые окна папки» и «Без срока» — по-прежнему владельцу
# Что тратит деньги: тестировщику — только пока дневной бюджет пространства не исчерпан (клавиши, Esc — можно).
BUDGET_PATHS = {"/api/send", "/api/new", "/api/command", "/api/select", "/api/space/resume", "/api/project/session",
                "/api/project/resume"}
# Лёгкий вход (задача 34): ссылка для входа на другое устройство, её QR и «Привязать Telegram» — свои у каждого.
INVITE_OWN = ("/api/invite/device", "/api/invite/qr", "/api/link/tg")
# Фокус (задача 41, focus.py): с cookie фокуса — только чат одной сессии; окно ``w`` в запросе — только её.
# Настройки самой сессии — тоже здесь: модель, поставщик, усилия, файлы, интеграции (список и вход из её экрана).
# Нет: другие сессии, их создание и переключение, общие настройки пульта (ключи, люди, добавление интеграций).
# Нет и команд на сервере пульта (решение владельца 10.11): ни «Выполнить» (/api/run), ни терминала — только копировать.
FOCUS_GET = {"/api/meta", "/api/whatsnew", "/api/sessions", "/api/history", "/api/screen", "/api/ask", "/api/hint",
             "/api/cmds",
             "/api/tts", "/api/tts/warm", "/api/last", "/api/activity", "/api/space/files", "/api/space/download",
             "/api/mcp", "/api/mcp/connected", "/api/repos"}
FOCUS_POST = {"/api/send", "/api/resend", "/api/key", "/api/select", "/api/command", "/api/revive", "/api/upload",
              "/api/stt", "/api/space/upload", "/api/close", "/api/space/close", "/api/logout", "/api/model",
              "/api/effort", "/api/restart", "/api/mcp/finish", "/api/repos/add", "/api/repos/remove", "/api/uses"}
STT_JOB = ("/api/stt/job", "/api/stt/retry")       # фоновое распознавание (GAS-34): там же, где /api/stt
STT_PICK = ("/api/stt/engines", "/api/stt/engine")  # какой движок распознаёт диктовку: свой выбор каждого человека
SPACE_OK |= set(STT_JOB) | set(STT_PICK) | {"/api/tts/about", "/api/clientlog", "/api/starters", "/api/starter",
                                            "/api/title",
                            "/api/steps", "/api/retry/check"}
FOCUS_GET |= {"/api/tts/about", "/api/starters"}
# Фокус-ссылка — удобства своей сессии (владелец 19.11: «переименования, тёмный/светлый и все остальные»; GAS-13 п.4)
FOCUS_POST |= {"/api/rename", "/api/starter", "/api/title"}
FOCUS_GET |= {"/api/stt/job"}
FOCUS_POST |= {"/api/stt/retry"}
FOCUS_GET |= {"/api/focus/bridge"}                  # фокус-ссылка с «Браузер»: свой компьютер (владелец 17.11)
FOCUS_POST |= {"/api/focus/bridge/pair", "/api/focus/bridge/revoke", "/api/focus/bridge/private"}
# «Открыть на другом устройстве» (владелец 22.11): одноразовая ссылка своей записи — H.focus_do, id из записи
FOCUS_POST |= {"/api/focus/device"}
# «Сохранить вход» по фокус-ссылке (владелец 12.12): почта или свой Telegram — только своя запись (H.focus_do);
# демо-ссылке этих путей нет
FOCUS_AUTH_GET = {"/api/focus/auth", "/api/focus/auth/tg"}
FOCUS_AUTH_POST = {"/api/focus/auth/email", "/api/focus/auth/email/verify", "/api/focus/auth/tg", "/api/focus/auth/key",
                   "/api/focus/auth/key/verify"}
FOCUS_GET |= FOCUS_AUTH_GET
FOCUS_POST |= FOCUS_AUTH_POST
FOCUS_NO_W = {"/api/meta", "/api/whatsnew", "/api/sessions", "/api/upload", "/api/stt", "/api/logout", "/api/mcp",
              "/api/focus/bridge", "/api/focus/bridge/pair", "/api/focus/bridge/revoke", "/api/focus/bridge/private",
              "/api/mcp/connected", "/api/uses", "/api/focus/device"}   # без окна в запросе
FOCUS_NO_W |= set(STT_JOB) | {"/api/tts/about", "/api/starters", "/api/media", "/api/project/file"}
FOCUS_NO_W |= FOCUS_AUTH_GET | FOCUS_AUTH_POST
FOCUS_GET |= {"/api/media", "/api/project/file"}           # картинки и документы из папок этой ссылки
# Единый реестр исполнителей и поставщиков (GAS-79): права как у /api/meta — любому вошедшему, без владельческого
# (вход, ключи, Codex) не владельцу; фокус-ссылке — как участнику; тестировщику пространства — пустые списки.
EXECUTORS = "/api/executors"
FOCUS_GET |= {EXECUTORS}
FOCUS_NO_W |= {EXECUTORS}
SPACE_OK |= {EXECUTORS}
# Демо-ссылка (``mode: "demo"``, focus.py): показ клиенту на нескольких устройствах — смотреть сессии (переписка,
# экран, статус, «Прослушать») и отвечать на вопрос Claude кнопками (/api/select, /api/key — стрелки и Enter, только
# когда на экране вопрос: ``Panel.demo_answer``). Нет: текста, файлов, голоса, модели, усилий, перезапуска,
# завершения, новых сессий, интеграций, репозиториев, команд — 403 focus_scope.
DEMO_GET = {"/api/meta", "/api/whatsnew", "/api/sessions", "/api/history", "/api/screen", "/api/activity", "/api/hint",
            "/api/tts", "/api/tts/warm", "/api/ask", "/api/last"}
DEMO_POST = {"/api/select", "/api/key", "/api/logout"}
# Фокус на проект (ссылка с ``proj``): весь проект — его окна, «Новая сессия в проекте», завершённые чаты; ``id``
# проекта в запросе — только её. Ссылке на одну сессию эти пути закрыты (403), как раньше.
# Ссылка тестового профиля владельца (lab.py): запросы, которые тратят модель чата. Модель ему закрыли — 403
# ``model_closed``, а читать переписку и сменить модель можно (``H.focus_do``).
LAB_USES = {"/api/send", "/api/resend", "/api/command", "/api/revive", "/api/effort", "/api/starter",
            "/api/select", "/api/key"}
FOCUS_PROJ_GET = {"/api/project", "/api/project/sessions", "/api/project/history"}
FOCUS_PROJ_POST = {"/api/project/session", "/api/project/resume"}
# Адрес клиента из заголовков прокси — только если запрос пришёл с этой машины (Caddy, cloudflared).
# Ссылка на пространство (GAS-38, focus.SPACE): права тестировщика этого пространства (SPACE_OK, та же изоляция), но
# без того, что привязывает устройство или человека мимо ссылки: вход на другом устройстве, ключи входа, уведомления.
SLINK = "slink"                                     # who()[0] для входа по ссылке на пространство
SLINK_HEADER = "X-Gp-Slink"                         # страница ссылки: проверяется только её cookie (не вход владельца)
SLINK_NO = set(INVITE_OWN) | set(PASSKEY_OWN) | set(DEVICES_OWN) | set(PUSH_OWN) | {NOTIFY_DONE}
# Протоколы встреч (meetings.py, владелец 22.11): список, протокол, запись, карточка, ссылка — только владельцу.
MEETINGS = ("/api/meetings", "/api/meeting", "/api/meeting/audio", "/api/meeting/card", "/api/meeting/share")
OWNER_ONLY |= set(MEETINGS)
# Ссылка на протокол (focus.MEETING): только её протокол — вид, запись, карточка; «Выйти» на устройстве. Id протокола
# берётся из записи ссылки, не из запроса; остального API (сессии, задачи, другие протоколы) у неё нет — 403.
MEETING_GET = {"/api/mt", "/api/mt/audio", "/api/mt/card"}
MEETING_POST = {"/api/logout"}
# Запись по кускам (recparts.py, владелец 22.11: запись не теряется при блокировке): там же, где /api/stt. Сеанс
# записи — только того, кто его начал (человек, пространство, фокус-ссылка): чужой — «записи нет».
REC = ("/api/rec/chunk", "/api/rec/finish", "/api/rec/drop", "/api/rec/status")
SPACE_OK |= set(REC)
FOCUS_POST |= {"/api/rec/chunk", "/api/rec/finish", "/api/rec/drop"}
FOCUS_GET |= {"/api/rec/status"}
FOCUS_NO_W |= set(REC)
# Токены для 1С и CRM (apitokens.py, решение владельца 22.11 «API с первого дня»): ``/api/v1/<путь>`` — псевдоним
# ``/api/<путь>`` с ``Authorization: Bearer``. Только явный белый список: группа → пути чтения (GET) и записи (POST).
# Запись — только у токена с галочкой «запись». Дальше — обычные права выпустившего (``permit``, пространство).
V1_PREFIX = "/api/v1/"
V1_GET = {
    "sessions": ("/api/sessions", "/api/projects", "/api/project", "/api/project/sessions", "/api/project/history",
                 "/api/history", "/api/last", "/api/activity"),
    "tasks": ("/api/tasks",),
    "drafts": ("/api/drafts",),                  # «Ждут вашего Да» — только смотреть
    "send": (),
    "files": ("/api/files",),                    # свои ссылки обмена файлами (T072 п.5)
}
V1_POST = {
    "sessions": (),
    "tasks": ("/api/tasks/add", "/api/tasks/update"),   # без команд: ``kind=command`` и ``cmd`` — 403 (webapp.v1_call)
    "drafts": (),                                       # «Да» и «Нет» — только человек в панели
    "send": ("/api/send",),                             # сообщение агенту в окно сессии
    "files": ("/api/files", "/api/files/revoke"),       # загрузить файл (ссылка /f/<id>) и отозвать — токен с «запись»
}
# Никогда через токен — даже с «запись»: «Да» человека, команды и терминал, люди, ключи, токены, платежи, настройки.
APITOKENS = ("/api/apitokens", "/api/apitokens/new", "/api/apitokens/revoke")
V1_NEVER = (CONFIRM | set(TERM) | set(TTY) | set(DRAFTS) | set(BILLING_POST) | set(APITOKENS) | set(MESSENGERS) |
            {"/api/drafts/check", "/api/bridge/confirm", "/api/bridge/reject", "/api/tasks/run", "/api/tasks/remove",
             "/api/people", "/api/people/role", "/api/people/remove", "/api/people/access", "/api/people/linux",
             "/api/people/name", "/api/people/paid-models", "/api/keys",
             "/api/keys/remove", "/api/providers", "/api/provider-accounts", "/api/prefs",
             "/api/stt/engine", PERSONA, "/api/notify/prefs",
             "/api/notify/level",
             "/api/model/default", "/api/cost/limits", "/api/invite/new", "/api/focus/new", "/api/close",
             "/api/restart", "/api/login/code"}) - {"/api/drafts"}
assert not ({p for g in V1_POST.values() for p in g} | {p for g in V1_GET.values() for p in g}) & V1_NEVER
# Выпуск и отзыв токенов — свои: владелец пульта и человек пространства (не наблюдатель); не по ссылкам.
SPACE_OK |= set(APITOKENS)
SLINK_NO |= set(APITOKENS) | set(CONFIRM_API)       # код подтверждает вход человека, а не ссылку
SLINK_NO |= PERSONAL_TASKS      # гости одной ссылки делят один uid — личных задач у них нет (ревью #1251)
# Сообщения команды в чат и «Сообщить об ошибке» (teammsg.py, владелец 22.11): написать в чат окна или проекта —
# только владелец (штаб — ещё и ``gas-pult chat say``); отчёт об ошибке — каждый, кто видит чат: свой чат, своё
# пространство, фокус-ссылка — только её окно (``H.focus_call``), наблюдатель тоже; демо-ссылке — нет.
TEAM_SAY = "/api/team/say"
BUG = "/api/bug"
OWNER_ONLY |= {TEAM_SAY}
SPACE_OK |= {BUG}
FOCUS_POST |= {BUG}

# Согласие на подключение (consents.py, владелец 23.11): текст экрана и запись «Понимаю: аккаунт мой…» — участнику и
# выше, тестировщику пространства и фокус-ссылке (её согласие — за её пространством); наблюдателю и токенам — нет.
CONSENT = "/api/consent"
MEMBER_ONLY |= {CONSENT}
SPACE_OK |= {CONSENT}
FOCUS_GET |= {CONSENT}
FOCUS_POST |= {CONSENT}
FOCUS_NO_W |= {CONSENT}
V1_NEVER |= {CONSENT}

# «Админ-отладчик» (владелец 01.12): выдаёт и снимает владелец (код подтверждения), журнал читает владелец. Терминал —
# только в песочнице-пространстве админа (отдельный пользователь Linux), свой путь API — только при живой выдаче
# (``H.debug_slug``): право проверяет ``permit``, а не интерфейс.
OWNER_ONLY |= {"/api/people/debug", "/api/people/debug/log"}
CONFIRM |= {"/api/people/debug", "/api/debug/shell/new"}
DEBUG_PATHS = ("/api/debug/shells", "/api/debug/shell/new", "/api/debug/shell/end")
# «Пользователь Ubuntu» человека (владелец 18.12): смотреть и переназначать — только владелец, не через токен API.
OWNER_ONLY |= {"/api/people/linux"}
OWNER_ONLY |= {"/api/focus/forever"}                    # «Без срока» у ссылки (01.12)
# Тестовые профили владельца (lab.py, 17.12): открывают его подписки — только ему, с подтверждённого входа
LAB = ("/api/lab", "/api/lab/profile", "/api/lab/link")
OWNER_ONLY |= set(LAB)
CONFIRM |= set(LAB)
OWNER_ONLY |= {"/api/connhealth", "/api/connhealth/check", "/api/connhealth/reconnect"}   # подключения (T072 п.8)
