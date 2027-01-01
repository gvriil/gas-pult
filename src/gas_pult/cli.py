"""Командная строка: ``gas-pult [run|init|doctor|voices|service|asr|webapp|geoip|offer|email|secrets|last|version]``."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

from gas_pult import __version__, config, rogroup, setup, transcripts
from gas_pult.telegram import Api, TelegramError
from gas_pult.voice import catalog

UNIT = "gas-pult.service"
AGENT = "com.github.gvriil.gas-pult"


def cmd_run(_):
    from gas_pult.bot import Pult

    try:
        cfg = config.load()
    except config.ConfigError as e:
        raise SystemExit(str(e)) from None
    Pult(cfg).run()


def cmd_init(a):
    """Мастер: токен (скрытым вводом) → проверка → ID владельца по первому сообщению боту → config.toml."""
    print("gas-pult: настройка.\n1) В Telegram откройте @BotFather → /newbot → скопируйте токен.")
    token = os.environ.get("GAS_PULT_TOKEN") or getpass.getpass("Токен бота (ввод скрыт): ").strip()
    api = Api(token)
    try:
        me = api("getMe")
    except (TelegramError, OSError) as e:
        raise SystemExit(f"Токен не подошёл: {api.redact(e)}") from None
    print(f"   ✓ бот @{me['username']}")
    owners = a.owner
    if not owners:
        print(f"2) Напишите своему боту @{me['username']} любое сообщение (например /start) — жду 3 минуты…")
        owners = [_wait_owner(api)]
    path = config.save(owners, token)
    print(f"   ✓ владелец {owners} · настройки: {path} · токен: {path.parent / 'token'} (0600)")
    try:
        api("sendMessage", chat_id=owners[0], text="✅ gas-pult подключён. Запустите службу: gas-pult service install")
    except TelegramError:
        pass
    print("\nДальше:\n  gas-pult voices install irina   # голос (нужен пакет gas-pult[voice])\n"
          "  gas-pult doctor                 # проверка\n  gas-pult service install        # запуск в фоне")


def _wait_owner(api: Api) -> int:
    offset, deadline = None, time.time() + 180
    for u in api("getUpdates", timeout=0):   # старые сообщения не считаем
        offset = u["update_id"] + 1
    while time.time() < deadline:
        for u in api("getUpdates", timeout=30, **({"offset": offset} if offset else {})):
            offset = u["update_id"] + 1
            frm = (u.get("message") or {}).get("from") or {}
            if frm.get("id") and not frm.get("is_bot"):
                name = frm.get("username") or frm.get("first_name") or ""
                answer = input(f"   Сообщение от {name} (ID {frm['id']}). Это вы? [Y/n] ").strip().lower()
                if answer in ("", "y", "yes", "д", "да"):
                    api("getUpdates", offset=offset, timeout=0)    # подтверждаем, чтобы бот не увидел его снова
                    return frm["id"]
    raise SystemExit("Сообщение не пришло. Запустите `gas-pult init --owner <ваш ID>` (ID подскажет @userinfobot).")


def cmd_doctor(_):
    ok = True

    def check(name, good, hint=""):
        nonlocal ok
        ok &= bool(good)
        print(f"{'✓' if good else '✗'} {name}" + ("" if good or not hint else f" — {hint}"))

    check(f"Python {sys.version.split()[0]}", sys.version_info >= (3, 11), "нужен 3.11+")
    check("tmux", shutil.which("tmux"), "sudo apt install tmux / brew install tmux")
    try:
        cfg = config.load()
    except config.ConfigError as e:
        check("настройки", False, str(e))
        return sys.exit(1)
    check(f"настройки: владельцы {cfg.owners}, сессия «{cfg.session}», хост «{cfg.host}»", True)
    st = setup.status(cfg.claude)                      # то же, что «Проверка» в боте и панели
    for c in st["checks"]:
        if c["name"] != "tmux":
            check(c["name"], c["ok"], c["hint"])
    if not st["ready"]:
        print(f"  Бот и панель работают и без Claude: /start в боте — мастер входа. Вручную — {setup.DOC_URL}")
    try:
        check(f"бот @{Api(cfg.token)('getMe')['username']}", True)
    except (TelegramError, OSError) as e:
        check("бот", False, Api(cfg.token).redact(e))
    voices = catalog.installed()
    check("голос: " + (", ".join(catalog.label(v) for v in voices) or "нет"), voices,
          'pip install "gas-pult[voice]" && gas-pult voices install irina (необязательно)')
    check("распознавание голосовых (faster-whisper)", catalog.has("faster_whisper"), 'pip install "gas-pult[voice]"')
    check("ffmpeg", catalog.has("imageio_ffmpeg") or shutil.which("ffmpeg"), "pip install imageio-ffmpeg")
    from gas_pult import asr  # необязательная служба — на итог проверки не влияет
    print(f"{'✓' if asr.status() else '·'} распознавание потоком (служба T-one)" +
          ("" if asr.status() else " — не запущена, голос распознаёт whisper; gas-pult asr install --enable"))
    for name, good, hint in rogroup.checks():          # демо-пространства: у бота и панели должна быть pult-ro
        check(name, good, hint)
    sys.exit(0 if ok else 1)


def cmd_voices(a):
    if a.action == "list" or not a.names:
        have = set(catalog.installed(personal=True))
        for group, names in (("Piper (gas-pult[voice]) — запасной синтез: в выборе не показывается, читает, когда "
                              "других голосов нет", catalog.PIPER),
                             ("Silero v5 (естественнее, gas-pult[silero]) — демо, CC BY-NC-SA: только некоммерческое "
                              "использование, видит лишь владелец при personal_voices = true", catalog.SILERO),
                             ("Pokka 1.0 — один голос на русский и английский, Apache-2.0, ~500 МБ", catalog.POKKA)):
            print(group)
            for n, lbl in names.items():
                print(f"  {'✓' if n in have else ' '} {n:8} {lbl}")
        return
    for n in a.names:
        if n in catalog.NONCOMMERCIAL:
            print(f"! {n}: Silero — лицензия только некоммерческая (CC BY-NC-SA). В пульте голос появится у владельца "
                  "лишь при personal_voices = true в config.toml; для клиентов не включайте.")
        try:
            catalog.install(n)
            print(f"✓ {n}")
        except (RuntimeError, OSError) as e:
            raise SystemExit(f"✗ {n}: {e}") from None


def _python_cmd() -> list[str]:
    return [sys.executable, "-m", "gas_pult", "run"]


def cmd_service(a):
    path_env = os.pathsep.join(dict.fromkeys([str(Path(sys.executable).parent), str(Path.home() / ".local/bin"),
                                              "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]))
    if sys.platform == "darwin":
        plist = Path.home() / "Library/LaunchAgents" / f"{AGENT}.plist"
        target = f"gui/{os.getuid()}"
        subprocess.run(["launchctl", "bootout", f"{target}/{AGENT}"], capture_output=True)
        if a.action == "uninstall":
            plist.unlink(missing_ok=True)
            return print("✓ служба удалена")
        log = config.data_dir() / "gas-pult.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_bytes(plistlib.dumps({"Label": AGENT, "ProgramArguments": _python_cmd(), "RunAtLoad": True,
                                          "KeepAlive": True, "EnvironmentVariables": {"PATH": path_env},
                                          "StandardOutPath": str(log), "StandardErrorPath": str(log)}))
        subprocess.run(["launchctl", "bootstrap", target, str(plist)], check=True)
        return print(f"✓ служба запущена (launchd). Лог: {log}")
    unit = Path.home() / ".config/systemd/user" / UNIT
    if a.action == "uninstall":
        subprocess.run(["systemctl", "--user", "disable", "--now", UNIT], capture_output=True)
        unit.unlink(missing_ok=True)
        subprocess.run(["systemctl", "--user", "daemon-reload"])
        return print("✓ служба удалена")
    unit.parent.mkdir(parents=True, exist_ok=True)
    _group, wrap = rogroup.ready()                     # группа pult-ro есть — бот запускается с ней (sg / newgrp)
    unit.write_text(f"""[Unit]
Description=gas-pult — Telegram-пульт сессий Claude Code
After=network-online.target
Wants=network-online.target

[Service]
ExecStart={rogroup.exec_start(_python_cmd(), wrap)}
Environment=PATH={path_env}
Restart=always
RestartSec=10
# tmux, запущенный пультом, живёт в своей группе — не убивать его (и Claude в нём) при перезапуске
KillMode=process

[Install]
WantedBy=default.target
""")
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", UNIT], check=True)
    subprocess.run(["systemctl", "--user", "restart", UNIT], check=True)
    print(f"✓ служба запущена: systemctl --user status {UNIT} · лог: journalctl --user -u {UNIT} -f")
    if wrap:
        print(f"  бот запускается с группой {rogroup.GROUP_RO} через {wrap[0]}; панель (gas-pult webapp) получает её "
              "сама при запуске")
    elif _group is not None and rogroup.member(_group):
        print(f"  ! группа {rogroup.GROUP_RO} у пульта не появится: {rogroup.HINT_TOOL}")
    linger = subprocess.run(["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger"],
                            capture_output=True, text=True).stdout
    if "Linger=yes" not in linger:
        print(f"  Чтобы пульт работал без входа в систему: sudo loginctl enable-linger {os.environ.get('USER', '')}")


def cmd_asr(a):
    """Служба распознавания речи T-one (задача 46): install | uninstall | status | check <файл>."""
    from gas_pult import asr
    from gas_pult.asr import install

    if a.action == "install":
        try:
            extra = {"giga": True} if getattr(a, "giga", False) else {}      # GigaAM — только по флагу
            return install.install(a.python, Path(a.model).expanduser() if a.model else None, a.enable, **extra)
        except (OSError, ValueError, subprocess.CalledProcessError) as e:
            raise SystemExit(f"Ошибка: {e}") from None
    if a.action == "uninstall":
        return install.uninstall()
    st = asr.status()
    if a.action == "status":
        print(f"Служба распознавания: {st}" if st else
              "Служба распознавания не запущена — пульт распознаёт whisper. Включить: gas-pult asr install --enable")
        raise SystemExit(0 if st else 1)
    if not a.file:
        raise SystemExit("gas-pult asr check <файл со звуком> [--realtime]")
    if not st:
        raise SystemExit("служба распознавания не запущена")
    try:
        pcm = asr.decode(Path(a.file).expanduser(), 16000)
    except asr.Unavailable as e:
        raise SystemExit(f"Ошибка: {e}") from None
    dur, step = len(pcm) / 32000, 3200                       # кусок 100 мс — как шлёт панель
    with asr.Stream(16000, partials=True) as s:
        t0, first, sent = time.perf_counter(), None, 0.0

        def pump():
            nonlocal sent
            for i in range(0, len(pcm), step):
                if a.realtime:                                # как живой микрофон: кусок — когда он «записан»
                    time.sleep(max(0.0, t0 + (i + step) / 32000 - time.perf_counter()))
                s.audio(pcm[i:i + step])
            sent = time.perf_counter()
            s.end()

        threading.Thread(target=pump, daemon=True).start()
        for ev in s.events(dur + 60):
            if "partial" in ev and first is None and ev["partial"]:
                first = time.perf_counter() - t0
            if "final" in ev:
                lag = time.perf_counter() - sent
                print(f"длина {dur:.1f} с · первый текст {first if first is None else round(first, 2)} с от начала · "
                      f"итог через {lag:.2f} с после конца записи (в службе {ev.get('lag_ms')} мс)")
                return print(ev["final"])
            if "error" in ev:
                raise SystemExit(f"Ошибка: {ev['error']}")


def cmd_webapp(a):
    from gas_pult import webapp

    try:
        cfg = config.load()
    except config.ConfigError as e:
        raise SystemExit(str(e)) from None
    if a.tunnel and not shutil.which("cloudflared"):
        raise SystemExit("Для --tunnel нужен cloudflared: https://developers.cloudflare.com/cloudflare-one/"
                         "connections/connect-networks/downloads/")
    webapp.serve(cfg, a.port, a.tunnel, a.url)


def cmd_geoip(a):
    """База GeoIP (db-ip lite, CC BY 4.0): ``status`` — есть ли и от какого числа; ``update`` — скачать свежую.
    Скачивается только по этой команде владельца; страна по IP дальше ищется локально, без внешних запросов."""
    from gas_pult import country

    folder = config.data_dir() / "geoip"
    if a.action == "update":
        print(f"Скачиваю базу стран по IP с db-ip.com в {folder} …", flush=True)
        try:
            path = country.update(folder)
        except RuntimeError as e:
            raise SystemExit(f"GeoIP: {e}") from None
        print(f"✓ {path} ({path.stat().st_size // 1024} КБ). {country.ATTRIBUTION} — {country.ATTRIBUTION_URL}, "
              "лицензия CC BY 4.0.\n  Панель подхватит новый файл сама, перезапуск не нужен.")
        return
    g = country.GeoIP(folder)
    if not (p := g.path()):
        return print(f"Базы GeoIP нет ({folder}). Страна по IP — «нет данных». Загрузить: gas-pult geoip update")
    print(f"База GeoIP: {p} · от {time.strftime('%d.%m.%Y', time.localtime(p.stat().st_mtime))} · "
          f"{country.ATTRIBUTION} ({country.ATTRIBUTION_URL}, CC BY 4.0)")
    for ip in a.ips:
        print(f"  {ip} → {g.lookup(ip) or 'нет данных'}")


def cmd_storage(a):
    """Хранение служебных данных (``sqlstore.py``, docs/STORAGE.md): status | backup | verify | enable dual|sqlite |
    disable (= json). Включение снимает копию JSON (один раз) и переносит данные; disable выгружает новое из SQLite."""
    from gas_pult import sqlstore

    data = config.data_dir()
    if a.action == "enable":
        if a.mode not in ("dual", "sqlite"):
            raise SystemExit("Укажите режим: gas-pult storage enable dual  (или sqlite)")
        r = sqlstore.enable(data, a.mode)
        print(f"✓ Режим «{a.mode}» включён (storage в config.toml). Службы подхватят его без перезапуска.")
        print(f"  Копия JSON: {r['backup'] or 'снималась раньше — см. gas-pult storage status'}")
        for n, k in r["imported"].items():
            print(f"  {n}: {'уже в SQLite' if k is None else f'перенесено записей — {k}'}")
        print("  Проверить: gas-pult storage verify · вернуть JSON: gas-pult storage disable")
        return
    if a.action == "disable":
        r = sqlstore.disable(data)
        for n, k in r["exported"].items():
            print(f"  {n}: из SQLite в JSON — записей {k}")
        print("✓ Режим «json»: служебные данные снова только в JSON-файлах. База pult.sqlite3 осталась копией.")
        return
    if a.action == "backup":
        print(f"✓ Копия JSON: {sqlstore.backup(data, force=True)}")
        return
    if a.action == "verify":
        if not sqlstore.db_path(data).exists():
            return print("Базы SQLite нет — сравнивать не с чем (режим json). Включить: gas-pult storage enable dual")
        bad = 0
        for n, r in sqlstore.verify(data).items():
            diff = r["missing"] + r["extra"] + r["differ"]
            bad += len(diff)
            line = "совпадает" if not diff else (f"расходится: нет в SQLite {r['missing'][:5]}, лишние "
                                                 f"{r['extra'][:5]}, разные {r['differ'][:5]}")
            print(f"  {n}: JSON {r['json']} · SQLite {r['sqlite']} — {line}")
        if bad:
            raise SystemExit(f"✗ Расхождений: {bad}. В режиме sqlite это нормально (JSON не пишется); в dual — "
                             "перенести заново: gas-pult storage enable dual")
        return print("✓ JSON и SQLite совпадают.")
    st = sqlstore.status(data)
    print(f"Режим: {st['mode']} · база: {st['db']}" + ("" if st["exists"] else " (ещё не создана)"))
    if st["exists"]:
        print(f"  схема {st['schema']} · журнал {st['journal']} · {st['size'] // 1024} КБ · "
              f"копия JSON: {st['backup'] or 'нет'}")
        for n, c in st["collections"].items():
            where = "новое только в SQLite" if c["sqlite_only"] else ("JSON = SQLite" if c["json_in_sync"] and
                                                                      c["imported"] else "JSON менялся отдельно")
            print(f"  {n}: строк {c['rows']} · {where if c['imported'] else 'не переносилось'}")


def cmd_usage(a):
    """Отчёт по функциям панели сейчас: файл ``usage-ГГГГ-ММ.md`` в данных пульта и текст в консоль. В Telegram
    его шлёт бот сам, 1-го числа."""
    from gas_pult import features

    data = config.data_dir()
    r = features.report(features.Uses(data / "features.json"))
    path = features.write(data, r)
    print(features.markdown(r))
    print(f"Сохранено: {path}")


def cmd_funnel(a):
    """Воронка продукта из ``product-events.jsonl``: вошли → получили первый ответ → сказали «Да», по дням."""
    from gas_pult import funnel

    space = a.space
    if space and space != "-":
        from gas_pult import tenants
        try:
            space = tenants.check_slug(space)
        except ValueError as e:
            raise SystemExit(str(e)) from None
    r = funnel.report(funnel.Funnel(config.data_dir()).read(), a.days, "" if space == "-" else space)
    print(funnel.text(r))


def cmd_inbox(a):
    """Старый inbox пульта → Google Диск (#217): в папку проекта, если проект известен по журналам Claude Code,
    иначе в ``gas-pult/Входящие-архив``. Локальная копия удаляется только после сверки размера на Диске."""
    from gas_pult import drive_inbox

    try:
        cfg = config.load()
        setting, roots = cfg.drive_root, cfg.roots()
    except config.ConfigError:                     # без настроек — значения по умолчанию
        dflt = config.Config(token="", owners=[])
        setting, roots = dflt.drive_root, dflt.roots()
    root = drive_inbox.drive_root(setting)
    if not root:
        raise SystemExit("Google Диск выключен: drive_root = \"\" в config.toml")
    claude = a.claude_dir or os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"
    claude_dir = Path(os.path.expanduser(claude)) / "projects"
    try:
        rows = drive_inbox.migrate(config.data_dir() / "inbox", root, roots, claude_dir=claude_dir, dry_run=a.dry_run)
    except OSError as e:
        raise SystemExit(f"Ошибка: {e}") from None
    for r in rows:
        mark = "→" if r["ok"] else "✗"
        print(f"{mark} {r['file']} ({r['size']} Б) {r['to']}{'  ' + r['error'] if r['error'] else ''}")
    ok = sum(r["ok"] for r in rows)
    verb = "перенесу" if a.dry_run else "перенесено"
    print(f"Итого: {verb} {ok} из {len(rows)}" + (" (проверка, ничего не менял)" if a.dry_run else ""))
    if ok != len(rows):
        raise SystemExit(1)


def invite_qr(link: str, hint: str) -> Path:
    """PNG с QR ссылки — в данных пульта (папка 0700, файл 0600): показать с экрана или распечатать."""
    from gas_pult import qr
    from gas_pult.config import data_dir

    d = data_dir() / "invites"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    d.chmod(0o700)
    f = d / f"qr-{hint}.png"
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(qr.png_of(link))
    f.chmod(0o600)
    return f


def cmd_invite(a):
    """Одноразовые приглашения тестировщиков (invites.py, docs/TENANTS.md): ссылка на 7 дней, пространство и роль;
    вход по ней (или по короткому коду, или по QR) — без Telegram, именем, или через Telegram. list — какие есть;
    revoke — отозвать."""
    from gas_pult import invites

    try:
        if a.action == "create":
            if not a.arg:
                raise SystemExit("Укажите пространство: gas-pult invite create <имя>")
            inv = invites.new(a.arg, a.role)
            base = (a.url or "").rstrip("/")
            link = f"{base}/invite/{inv['code']}"
            print(f"✓ Приглашение в «{a.arg}» ({a.role}), 7 дней, один вход — ссылкой, QR или кодом.")
            print(f"  Ссылка: {link}" if base else
                  f"  Путь: /invite/{inv['code']} — перед ним адрес панели (--url https://…)")
            print(f"  Код:    {inv['short']}  (экран входа → «Есть код приглашения?»)")
            print(f"  QR:     {invite_qr(link, inv['hint'])}" if base else
                  "  QR:     нужен адрес панели — добавьте --url https://…")
            print(f"  Отозвать: gas-pult invite revoke {inv['hint']}")
        elif a.action == "list":
            items = invites.listing()
            if not items:
                return print("Приглашений нет.")
            for x in items:
                till = time.strftime("%d.%m %H:%M", time.localtime(x["exp"]))
                print(f"{x['hint']}…  {x['tenant']} · {x['role']} · {x['state']} · до {till}")
        elif a.action == "revoke":
            if not a.arg:
                raise SystemExit("Укажите код: gas-pult invite revoke <код>")
            print(f"✓ Отозвано: {invites.revoke(a.arg)}… — ссылка больше не работает.")
    except (ValueError, OSError) as e:
        raise SystemExit(f"Приглашение: {e}") from None


def cmd_smoke(a):
    """Сеанс для ночной проверки пространства (smoke_session.py): синтетический участник без Telegram и почты и его
    сеанс панели на 90 дней — в файл 0600 (по умолчанию ``<config>/space-smoke.cookie``). Куки на экран не выводятся."""
    from gas_pult import config, smoke_session, webauth
    from gas_pult.people import People

    try:
        cfg = config.load()
        people = People(cfg.data / "people.json", cfg.owners)
        uid, made = smoke_session.ensure_person(people, a.space)
        token = smoke_session.issue(webauth.Auth(cfg.data / "web_sessions.json"), uid)
        f = Path(a.out).expanduser() if a.out else config.config_dir() / smoke_session.COOKIE_FILE
        smoke_session.write_cookie(f, token)
    except (ValueError, OSError) as e:
        raise SystemExit(f"Сеанс проверки: {e}") from None
    who = "Заведён синтетический участник" if made else "Участник уже есть"
    print(f"✓ {who} пространства «{a.space}»; сеанс на 90 дней записан в {f} (0600).")
    print("  Куки на экран не выводятся; «Завершить» в «Сеансах» гасит сеанс.")


def cmd_offer(a):
    """Предложения GASTECH (offers.py, docs/OFFERS.md): new — новый неугадываемый код и файл 0600 в
    ``<config>/offers/``; list — какие есть; revoke — отозвать (страница сразу отвечает 404)."""
    from gas_pult import offers

    try:
        if a.action == "new":
            if a.file:
                text = Path(a.file).read_text(encoding="utf-8")
            elif a.name:
                text = offers.example_text()
            else:
                raise SystemExit("Укажите файл-шаблон или --name \"Имя бизнеса\" (тогда — пример с этим именем).\n"
                                 "Пример: gas-pult offer example > my.toml")
            if a.expires and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.expires):
                raise SystemExit("--expires — дата ГГГГ-ММ-ДД")
            code, path = offers.create(text, a.name or "", a.expires or "")
            base = (a.url or "").rstrip("/")
            print(f"✓ Предложение: {path} (0600)")
            print(f"  Ссылка: {base}/offer/{code}" if base else
                  f"  Путь: /offer/{code} — перед ним адрес панели (--url https://…)")
            o = offers.load(code)
            print("  ⚠️ Срок уже прошёл: ссылка отвечает 404. Поправьте expires в файле." if not o else
                  f"  Действует до {offers.expires_text(o)}" if o["expires"] else "  Без срока")
            print("  Отозвать: gas-pult offer revoke " + code)
        elif a.action == "list":
            items = offers.listing()
            if not items:
                return print(f"Предложений нет ({offers.offers_dir()}).")
            for x in items:
                till = f" · до {x['expires']}" if x["expires"] else ""
                print(f"{x['code']}  {x['business']} · {x['state']}{till} · {', '.join(x['modules'])}")
        elif a.action == "revoke":
            if not a.file:
                raise SystemExit("Укажите код: gas-pult offer revoke <код>")
            print(f"✓ Отозвано: {offers.revoke(a.file)} — страница отвечает «не найдена».")
        elif a.action == "example":
            print(offers.example_text(), end="")
    except offers.OfferError as e:
        raise SystemExit(f"Предложение: {e}") from None
    except OSError as e:
        raise SystemExit(f"Предложение: {e}") from None


def cmd_email(a):
    """Почта для входа по коду (emailcode.py, docs/AUTH.md): status — включена ли; password — пароль приложения SMTP
    в secrets.json (0600, ввод скрыт); test <адрес> — пробное письмо, чтобы проверить настройки до кнопки в панели."""
    from gas_pult import emailcode, providers

    if a.action == "password":
        pw = getpass.getpass("Пароль приложения SMTP (ввод скрыт; пусто — удалить): ").strip()
        providers.save_key(emailcode.PASSWORD_KEY, pw or None)
        return print(f"✓ {'Сохранён' if pw else 'Удалён'}: {providers.secrets_file()} (0600). "
                     "Перезапустите панель: systemctl --user restart gas-pult-webapp")
    try:
        section = config.load().email
    except config.ConfigError as e:
        raise SystemExit(str(e)) from None
    smtp = emailcode.smtp_settings(section)
    if not smtp:
        miss = [k for k in ("host", "user") if not (section.get(k) or (k == "host" and section.get("provider")))]
        if not (section.get("password") or providers.load_keys().get(emailcode.PASSWORD_KEY)):
            miss.append("пароль (gas-pult email password)")
        return print("Почта выключена: в config.toml нет секции [email] или в ней не хватает: "
                     f"{', '.join(miss) or '—'}. Пример — config.example.toml, подробно — docs/AUTH.md.")
    print(f"Почта включена: {smtp.host}:{smtp.port} (SSL), вход {smtp.user}, отправитель {smtp.sender}.")
    if a.action == "test":
        to = emailcode.normalize(a.to)
        if not to:
            raise SystemExit("Укажите адрес: gas-pult email test name@example.com")
        try:
            emailcode.send(smtp, emailcode.message(smtp, to, "Проверка почты gas-pult",
                                                   "Это пробное письмо: почта пульта настроена верно.\n"))
        except (OSError, emailcode.smtplib.SMTPException) as e:
            raise SystemExit(f"Не отправилось: {type(e).__name__}: {e}") from None
        print(f"✓ Письмо отправлено на {to}.")


def cmd_oidc(a):
    """Вход через Google и Яндекс ID (oidc.py, docs/AUTH.md): status — включён ли; secret google|yandex — секрет
    приложения в secrets.json (0600, ввод скрыт), чтобы не держать его в config.toml."""
    from gas_pult import oidc, providers

    if a.action == "secret":
        if a.provider not in oidc.PROVIDERS:
            raise SystemExit("Укажите, чей секрет: gas-pult oidc secret google | yandex")
        title = oidc.PROVIDERS[a.provider]["title"]
        sec = getpass.getpass(f"Секрет приложения {title} (ввод скрыт; пусто — удалить): ").strip()
        providers.save_key(oidc.secret_key(a.provider), sec or None)
        return print(f"✓ {'Сохранён' if sec else 'Удалён'}: {providers.secrets_file()} (0600). "
                     "Перезапустите панель: systemctl --user restart gas-pult-webapp")
    try:
        cfg = config.load()
    except config.ConfigError as e:
        raise SystemExit(str(e)) from None
    o = oidc.Oidc({"google": cfg.google, "yandex": cfg.yandex}, None, cfg.data / "oidc.json", base=lambda: a.url or "")
    for p, meta in oidc.PROVIDERS.items():
        sec, s = getattr(cfg, p), o.settings(p)
        if s:
            print(f"{meta['title']}: включён · client_id …{s['client_id'][-6:]} · возврат {s['redirect_uri']}")
            continue
        miss = [x for x, ok in (("client_id", sec.get("client_id")),
                                (f"секрет (gas-pult oidc secret {p})",
                                 sec.get("client_secret") or providers.load_keys().get(oidc.secret_key(p))),
                                ("redirect_uri (или --url панели)", sec.get("redirect_uri") or a.url)) if not ok]
        print(f"{meta['title']}: выключен — в [{p}] config.toml не хватает: {', '.join(miss) or 'https-адреса'}.")


def own_window() -> tuple[str, str]:
    """Окно tmux, из которого запущена команда (агент в сессии пульта): (id, имя); вне tmux — («», «»)."""
    pane = os.environ.get("TMUX_PANE", "")
    if not pane:
        return "", ""
    r = subprocess.run(["tmux", "display-message", "-p", "-t", pane, "#{window_id}\t#{window_name}"],
                       capture_output=True, text=True)
    wid, _, name = r.stdout.strip().partition("\t")
    return (wid, name) if r.returncode == 0 and wid.startswith("@") else ("", "")


def cmd_tgbiz(a):
    """Служба ``gas-pult-tgbiz``: токен — файл коннектора (``~/.config/gastech-mcp/tg-business-bot.token``), владельцы —
    ``owners`` пульта (только им бот отвечает в личке)."""
    from gas_pult import tgbiz_bot
    from gas_pult.connectors import tgbiz_mcp
    try:
        token = tgbiz_mcp._key()
    except Exception as e:                                # нет файла или не токен — понятная ошибка, не трассировка
        raise SystemExit(f"нет токена бота: {e}") from None
    tgbiz_bot.run(token, config.load().owners)


def cmd_bridge_code(a):
    import json as _json
    import urllib.request

    from gas_pult import webapp
    req = urllib.request.Request(a.panel.rstrip("/") + "/api/bridge/code", b"{}",
                                 {"Content-Type": "application/json",
                                  "X-GP-Local": webapp.bridge_local_token(config.data_dir())})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = _json.loads(r.read())
    url = a.url or "https://<адрес панели>"
    print(f"Код: {d['code']} (10 минут)\nНа компьютере: node gas-pult-bridge.mjs pair {url} {d['code']}")
    if a.url:                                        # установка одной командой (bridge_install.py)
        from gas_pult import bridge_install
        c = bridge_install.commands(a.url, d["code"])
        print(f"Или одной командой — Mac: {c['mac']}\nWindows (PowerShell): {c['win']}")


def cmd_bridge_confirm(a):
    """Убрано (штаб 22.11): агент от того же пользователя Linux мог вызвать команду сам и обойти «Да» человека.
    «Да» — только кнопкой в панели (approvals.py). Команда оставлена, чтобы объяснить это, а не молча пропасть."""
    from gas_pult.connectors import _core
    raise SystemExit(_core.CONFIRM_ONLY_PANEL)


def cmd_bridge_mcp(a):
    """MCP по stdio (строка — сообщение JSON-RPC) → панель ``/api/bridge/rpc`` → мост на компьютере пользователя →
    Playwright MCP ``--extension``. Секрет — файл ``bridge-local.token`` в папке данных пульта."""
    import json as _json
    import urllib.request

    from gas_pult import webapp
    token = webapp.bridge_local_token(config.data_dir())
    window = ""                                      # окно агента: сервер выдаёт только его устройства
    if os.environ.get("TMUX_PANE"):
        try:
            window = subprocess.run(["tmux", "display-message", "-p", "-t", os.environ["TMUX_PANE"], "#{window_id}"],
                                    capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            window = ""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = _json.loads(line)
        except ValueError:
            continue
        body = _json.dumps({"msg": msg, "device": a.device, "window": window}).encode()
        req = urllib.request.Request(a.panel.rstrip("/") + "/api/bridge/rpc", body,
                                     {"Content-Type": "application/json", "X-GP-Local": token})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                out = _json.loads(r.read() or b"{}")
        except Exception as e:                           # панель недоступна — ответ агенту, а не обрыв
            out = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32003, "message": f"пульт: {e}"}}
        if "id" in msg and out.get("jsonrpc"):
            sys.stdout.write(_json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def cmd_pi(a):
    """Собрать добавку к системному промпту окон Pi: свод главных правил и оверлей модели → ``<конфиг>/pi/append.md``;
    пульт передаёт её Pi ключом ``--append-system-prompt`` при каждом запуске окна (новые окна и «Перезапустить»)."""
    from gas_pult import harness, pi_journal
    from gas_pult.config import write_private
    try:
        text = pi_journal.compose_overlay(Path(a.src).expanduser(), a.model)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    out = harness.Pi.overlay()
    out.parent.mkdir(parents=True, exist_ok=True)
    write_private(out, text)
    print(f"готово: {out} ({len(text)} символов) — подключится при следующем запуске окна Pi")


def cmd_task(a):
    """Задачи владельца (#203): агент или человек кладёт задачу — она видна сверху в панели и в боте (/tasks)."""
    from gas_pult import tasks

    t = tasks.Tasks(config.data_dir() / "tasks.json")
    if a.action == "list":
        names = {w["id"]: f"{w['idx']}:{w['name']}" for w in _windows()}
        group = None
        for x in t.list():
            if x["status"] == "done" and not a.all:
                continue
            g = "Выполнено" if x["status"] == "done" else f"Q{x['q']} · {tasks.QUADRANTS[x['q']]}" if x["q"] \
                else tasks.QUADRANTS[0]
            if g != group:
                print(("\n" if group else "") + f"== {g}")
                group = g
            print(f"{x['id']}  [{tasks.STATUS_TITLES[x['status']]}] {tasks.TITLES[x['kind']]}: {x['title']}"
                  + (f" · срок {x['due']}" + (" (просрочено)" if x["overdue"] else "") if x.get("due") else "")
                  + (f" — дальше: {x['next']}" if x.get("next") and x["status"] != "done" else "")
                  + (f" · чат {names.get(x['chat'], x['chat'] + ' (окна нет)')}" if x.get("chat") else ""))
        return
    if a.action in ("show", "take", "point", "drop") or (a.action == "done" and (a.proof or a.file)):
        return _task_act(t, a)
    if a.action in ("done", "undo"):
        if not a.id:
            raise SystemExit("нужен id задачи: gas-pult task done <id>")
        x = t.get(a.id) or {}
        if a.action == "done" and (x.get("accept") or x.get("tries")) and own_window()[0]:
            return _task_act(t, a)                       # закрывает агент: есть критерии — спросим доказательство
        try:
            x = t.update(a.id, {"status": "done" if a.action == "done" else "todo"})
        except (ValueError, LookupError) as e:
            raise SystemExit(f"не записал: {e}") from None
        print(f"{x['id']}: {tasks.STATUS_TITLES[x['status']]}")
        return
    if a.action == "add" and a.id and not a.title:     # «gas-pult task add "Позвонить в банк"» — заголовок без --title
        a.title, a.id = " ".join(a.id.split()), ""
    d = {k: v for k, v in {"title": a.title, "kind": a.type, "next": a.next, "status": a.status, "link": a.link,
                           "cmd": a.cmd, "phone": a.phone, "to": a.to, "draft": a.draft, "with": a.with_,
                           "when": a.when, "question": a.question,
                           "options": a.option or None, "due": a.due, "remind_at": a.remind_at, "tz": a.tz,
                           "scope": a.scope, "accept": a.accept, "files": a.file}.items() if v}
    for k in ("urgent", "important"):                  # да/нет — и «нет» тоже значение (не пропускаем)
        if getattr(a, k) != "":
            d[k] = getattr(a, k)
    try:
        if a.q:
            d = tasks.set_quadrant(d, a.q)
        if a.action == "update":
            if not a.id:
                raise SystemExit("нужен id задачи: gas-pult task update <id> --next …")
            if a.chat:                                 # сменить чат задачи (или «none» — отвязать)
                d.update({"chat": "", "sid": ""} if a.chat == "none" else _chat(a.chat))
            if not d:
                raise SystemExit("нечего менять: укажите --next, --status, --chat или поля типа")
            x = t.update(a.id, d)
        else:
            _, name = own_window()
            if a.chat and a.chat != "none":
                d.update(_chat(a.chat))
            elif not a.chat:
                d.update(_own_chat())
            if d.get("sid") or d.get("chat"):
                d.setdefault("chat_title", _chat_title(d.get("sid", ""), d.get("chat", "")))
            if not d.get("next") and d.get("status", "todo") != "done" and (d.get("chat") or d.get("sid")):
                d["next"] = "продолжить в чате"              # «добавь задачу …» из чата — одной фразой
            x = t.add(d, by=a.by or (f"агент · {name}" if name else "агент"))
    except (ValueError, LookupError) as e:
        raise SystemExit(f"не записал: {e}") from None
    print(f"задача {x['id']}: {x['title']} [{tasks.STATUS_TITLES[x['status']]}]"
          + (f" · чат {x['chat']}" if x.get("chat") else ""))
    if x.get("remind_at"):                             # точное время — агент повторяет его человеку
        from gas_pult import reminders
        print(("уже стоит, новую не создал: " if x.get("dup") else "напомню: ") + reminders.human(x)
              + (f" · {reminders.SCOPES[x['scope']]}" if x.get("scope") else ""))


def _task_act(t, a):
    """Исполнитель задачи: показать, взять, отметить сделанное, закончить, оставить (``taskruns.py``)."""
    from gas_pult import projects, taskruns

    if not a.id:
        raise SystemExit(f"нужен id задачи: gas-pult task {a.action} <id>")
    try:
        if a.action == "show":
            if not (x := t.get(a.id)):
                raise LookupError("задачи уже нет")
            return print(taskruns.brief(x))
        own = _own_chat()
        d = projects.Store(config.data_dir() / projects.FILE, str(Path.home())).read()
        me = {"who": a.by or _who(own.get("chat", "")), "chat": projects.chat_id_of(d, own.get("sid", ""))}
        x = t.act(a.id, {"done": "finish"}.get(a.action, a.action), me, text=a.text, proof=a.proof, files=a.file or (),
                  force=a.force)
    except (ValueError, LookupError) as e:
        raise SystemExit(f"не записал: {e}") from None
    print(taskruns.brief(x) if a.action == "take" else f"{x['id']}: {tasks_title(x)}")


def tasks_title(x: dict) -> str:
    from gas_pult import tasks
    return tasks.STATUS_TITLES[x["status"]] + (f" — отмечено: {x['point']['text'][:120]}" if x.get("point")
                                               and x["status"] != "done" else "")


def _who(wid: str) -> str:
    """Кто исполнитель — словами: агент, поставщик и модель, окно."""
    from gas_pult import harness, models
    w = _window(wid) or {}
    h, prof = harness.of(w) if w.get("harness") else None, models.BY_ID.get(w.get("profile") or "")
    name = h.title if h else "Claude Code" if os.environ.get("CLAUDE_CODE_SESSION_ID") else "агент"
    return " · ".join(x for x in (name, prof["title"] if prof and prof["id"] != "claude" else "", w.get("asked") or "",
                                  w.get("name") or "") if x)


def _own_chat() -> dict:
    """Чат, из которого агент ставит задачу («добавь задачу …», владелец 21.11): разговор — ``CLAUDE_CODE_SESSION_ID``
    (его ставит Claude Code), окно — ``TMUX_PANE``; окна нет — ищем окно по разговору. Ничего нет — пусто."""
    sid = transcripts.valid_sid(os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    own = own_window()[0]
    if own and not sid:
        sid = _sid_of(own)
    if sid and not own:
        own = next((w["id"] for w in _windows() if w.get("sid") == sid), "")
    return {k: v for k, v in {"chat": own, "sid": sid}.items() if v}


def _chat_title(sid: str, wid: str) -> str:
    """Название чата по смыслу (``gas-pult title`` или панель), иначе имя окна — для строки «из чата «…»»."""
    from gas_pult import projects
    try:
        rec = projects.Store(config.data_dir() / projects.FILE, os.path.expanduser("~")).read()["sessions"].get(sid)
    except (OSError, KeyError, TypeError):
        rec = None
    title = (rec or {}).get("title") or ""
    if not title and wid:
        title = (_window(wid) or {}).get("name", "")
    return title


def _sid_of(wid: str) -> str:
    """id разговора окна (метка или живой процесс) — по нему задача найдёт чат и после перезапуска окна."""
    return (_window(wid) or {}).get("sid") or ""


def _windows() -> list[dict]:
    from gas_pult.tmux import Tmux
    try:
        return Tmux(config.load().session).windows()
    except (config.ConfigError, OSError):
        return []


def _window(ref: str) -> dict | None:
    """Окно по тому, как его называют люди: «@12» (id tmux), «13» (номер в строке tmux) или имя («gastech-site»)."""
    ref = str(ref or "").strip()
    ws = _windows()
    if ref.startswith("@"):
        return next((w for w in ws if w["id"] == ref), None)
    if ref.isdigit():
        return next((w for w in ws if str(w.get("idx")) == ref), None)
    same = [w for w in ws if w.get("name") == ref]
    return same[0] if len(same) == 1 else None


def _chat(ref: str) -> dict:
    """Поля чата задачи по ``--chat``; окна нет — понятная ошибка, а не молчание."""
    w = _window(ref)
    if not w:
        names = ", ".join(f"{x['idx']}:{x['name']}" for x in _windows()[:30]) or "окон нет"
        raise SystemExit(f"окно «{ref}» не найдено — укажите @id, номер или имя. Сейчас: {names}")
    return {"chat": w["id"], "sid": w.get("sid") or ""}


def cmd_title(a):
    """Название чата по смыслу — для агента (владелец 20.11: «названия чатов везде — по смыслу: кто, что, сумма или
    срок»). Разговор — ``CLAUDE_CODE_SESSION_ID`` (его ставит Claude Code в окружение агента) или ``--sid``.
    Название своё: автоматика его не перетирает, человек меняет в «⋯» чата."""
    from gas_pult import projects

    title = " ".join(" ".join(a.text).split())[:projects.TITLE_MAX]
    if not title:
        raise SystemExit('Название пустое: gas-pult title "Долг: ООО Ромашка — 46 000 ₽, счёт за ноябрь"')
    sid = transcripts.valid_sid(a.sid or os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    if not sid:
        raise SystemExit("Не знаю, какой это чат: команда — для агента в чате пульта (или --sid <id разговора>)")
    store = projects.Store(config.data_dir() / projects.FILE, os.path.expanduser("~"))
    try:
        store.set_chat(sid, store.of_path(store.read(), os.getcwd()) or "", title=title)
    except OSError as e:
        raise SystemExit(f"Не вышло сохранить название: {e.strerror or e}") from None
    print(f"Чат назван: «{title}»")


def cmd_notify(a):
    """Своё уведомление владельцам в бот — для агента («готово, нужен ваш ответ»). Ответ (reply) на него уйдёт
    в окно, из которого отправлено (``tgroutes``). Уровни уведомлений окна на него не действуют: это явная просьба.
    Приём — как ``bb push-notifications send`` (#189 п. 1)."""
    from gas_pult import tgroutes

    text = " ".join(a.text).strip() or (sys.stdin.read().strip() if not sys.stdin.isatty() else "")
    if not text:
        raise SystemExit("Текст уведомления пуст: gas-pult notify \"Готово, посмотрите\"")
    try:
        cfg = config.load()
    except config.ConfigError as e:
        raise SystemExit(str(e)) from None
    wid, name = (a.window, a.window) if a.window else own_window()
    head = f"🔔 [{name}] " if name else "🔔 "
    api, routes, sent = Api(cfg.token), tgroutes.Routes(cfg.data / "tg_routes.json"), 0
    for chat in cfg.owners:
        try:
            r = api("sendMessage", chat_id=chat, text=(head + text)[:3900])
        except TelegramError as e:
            print(f"не дошло до {chat}: {api.redact(e)}", file=sys.stderr)
            continue
        sent += 1
        if wid:
            routes.bind(chat, r.get("message_id"), wid)
    if not sent:
        raise SystemExit("уведомление не доставлено ни одному владельцу")
    print(f"отправлено владельцам: {sent}" + (f" · ответ придёт в окно {wid}" if wid else ""))


def chat_window(panel, target: str) -> str:
    """Окно сессии пульта по ``@N``, ``<сессия>:<имя>`` или имени tmux — id окна; не нашлось или имён два — отказ."""
    target = str(target or "").strip()
    if target.startswith("@"):
        return target
    sess, _, name = target.rpartition(":")
    own = getattr(panel.tmux, "session", "main")
    if sess and sess != own:
        raise SystemExit(f"окна пульта — в сессии tmux «{own}», а не «{sess}»")
    hits = [w for w in panel.tmux.windows() if w.get("name") == name and not w.get("space")]
    if len(hits) != 1:
        raise SystemExit(f"окно «{target}» не найдено" if not hits else f"окон «{name}» несколько — укажите @N")
    return hits[0]["id"]


def cmd_chat(a, panel=None, sleep=time.sleep):
    """``gas-pult chat move <окно> <папка проекта> [--wait]`` — «Перенести в проект…» из штаба: та же логика, что
    в панели (``Panel.chat_move``). Идёт ход: без ``--wait`` перенос встаёт в очередь панели (сделает фоновый цикл,
    когда окно освободится), с ``--wait`` — команда ждёт конца хода сама."""
    from gas_pult import chat_move

    if a.action == "say":
        return cmd_chat_say(a)
    if panel is None:
        from gas_pult import webapp

        try:
            cfg = config.load()
        except config.ConfigError as e:
            raise SystemExit(str(e)) from None
        panel = webapp.Panel(cfg)
    wid = chat_window(panel, a.window)
    folder = os.path.realpath(os.path.expanduser(a.folder))
    pid = panel.projects.of_path(panel.project_data(fresh=True), folder)
    if not pid or not os.path.isdir(folder):
        raise SystemExit(f"папка {a.folder} — не проект пульта (откройте в ней чат или «Новый проект»)")
    deadline = time.time() + a.timeout
    while True:
        try:
            owner = next(iter(panel.cfg.owners), None)     # команда — из терминала владельца сервера: действует он
            r = panel.chat_move(wid, pid, uid=owner, defer=not a.wait)
            break
        except chat_move.Busy:
            if time.time() > deadline:
                raise SystemExit("чат всё ещё отвечает — не дождался; повторите или уберите --wait") from None
            sleep(5)
        except chat_move.Failed as e:
            raise SystemExit(f"{e} (окно {e.wid})") from None
        except (ValueError, LookupError) as e:
            raise SystemExit(f"не перенёс: {e}") from None
    if r.get("pending"):
        print(f"{wid}: чат отвечает — перенесу в «{r['project_name']}», как только закончит (очередь панели)")
    else:
        print(f"{wid} → {r['id']}: чат продолжается в «{r['project_name']}»; старый журнал — в корзине чатов")
    return r


def cmd_chat_say(a, tmux=None):
    """``gas-pult chat say <окно|проект> "<текст>"`` — сообщение команды в чат (teammsg.py): карточка «Команда» в
    переписке окна (``@N``, ``main:<имя>``) или всех окон проекта (``pXXXXXXXXXX``). В tmux и Claude не уходит."""
    from gas_pult import projects, teammsg

    text = " ".join([a.folder, *(getattr(a, "rest", None) or [])]).strip()
    ref = str(a.window or "").strip()
    data = config.data_dir()
    try:
        if teammsg.PID.match(ref):
            known = projects.Store(data / projects.FILE, os.path.expanduser("~")).read().get("projects") or {}
            if ref not in known and not ref.startswith("s:"):
                raise SystemExit(f"проекта {ref} нет — id проекта: «⋯» проекта в панели или projects.json")
            to = teammsg.target(proj=ref)
        else:
            if tmux is None:
                from gas_pult.tmux import Tmux
                try:
                    tmux = Tmux(config.load().session)
                except config.ConfigError as e:
                    raise SystemExit(str(e)) from None
            wid = chat_window(types.SimpleNamespace(tmux=tmux), ref)   # chat_window ждёт panel.tmux
            w = next((x for x in tmux.windows() if x["id"] == wid), None)
            if not w:
                raise SystemExit(f"окна {wid} нет")
            to = teammsg.target(w=wid, sid=w.get("sid") or "")
        m = teammsg.TeamMsgs(data / teammsg.FILE).say(to, text, getattr(a, "kind", "info") or "info")
    except ValueError as e:
        raise SystemExit(f"не записал: {e}") from None
    print(f"сообщение команды {m['id']} → {'проект ' + to['proj'] if to.get('proj') else 'окно ' + to['w']}")
    return m


def cmd_last(a):
    print(transcripts.last_answer(os.path.abspath(a.path)) or "ответов не найдено")


def cmd_secrets(a):
    """Хуки скрытия секретов (``secrets_guard``) в папке Claude Code: поставить, убрать, проверить."""
    from gas_pult import injection_guard, secrets_guard

    d = Path(a.config_dir or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    if a.action == "status":
        ok = secrets_guard.installed(d) and injection_guard.installed(d)
        print(f"Скрытие секретов и защита от ловушек в {d}: {'стоит' if ok else 'не стоит — gas-pult secrets install'}")
        raise SystemExit(0 if ok else 1)
    try:
        secrets_guard.install(d, python=a.python, remove=a.action == "uninstall",
                              files=str(config.data_dir() / secrets_guard.FILES_DIR))
        injection_guard.install(d, python=a.python, remove=a.action == "uninstall")   # ловушки в данных и ПДн
    except ValueError as e:
        raise SystemExit(f"Ошибка: {e}") from None
    if a.action == "install":
        print("Новые сессии Claude Code в этой папке — со скрытием; открытые — после перезапуска.")


def cmd_connectors(a):
    """Сторож входа коннекторов (``connwatch``, ``relogin``): watch [--dry-run | --install | --uninstall] · vault init ·
    forget [harness:имя] — забыть разрешённые права (следующий вход — через владельца)."""
    from gas_pult import connwatch

    if a.action == "vault":
        if a.sub != "init":
            raise SystemExit("gas-pult connectors vault init")
        try:
            print(connwatch.vault_init())
        except RuntimeError as e:
            raise SystemExit(f"Ошибка: {e}") from None
        return
    if a.action == "forget":
        gone = connwatch.forget(config.data_dir(), a.sub)
        print("забыл: " + ", ".join(gone) if gone else "нечего забывать")
        return
    if (a.install or a.uninstall) and a.dry_run:
        print("было бы (--dry-run, ничего не записано и не запущено):")
        for x in connwatch.install(remove=a.uninstall, dry=True):
            print("  " + x)
        return
    if a.install or a.uninstall:
        files = connwatch.install(remove=a.uninstall)
        print("таймер убран" if a.uninstall else
              f"таймер раз в 30 минут: {', '.join(files)} · systemctl --user list-timers {connwatch.UNIT}.timer")
        return
    pats = connwatch.excludes()
    items = connwatch.collect()
    for c in items:
        if c["name"] == "*":
            print(f"{connwatch.TITLES.get(c['harness'], c['harness'])}: {c['detail']}")
            continue
        mark = " (исключён)" if connwatch.excluded(c, pats) else ""
        print(f"  {c['harness']:8} {c['state']:10} {c['name']}{mark}" + (f" — {c['detail']}" if c["detail"] else ""))
    acts = connwatch.Watch(config.data_dir()).run(items, pats, dry=a.dry_run)
    head = "было бы (--dry-run, ничего не записано):" if a.dry_run else "сделано:"
    print(head if acts else "переходов нет")
    for x in acts:
        print("  " + x)
    if not a.dry_run:                                   # проверка работой (T072 п.8): журналы вызовов, запасной путь
        from gas_pult import connhealth, drive_inbox

        try:
            cfg = config.load()
            root = drive_inbox.drive_root(cfg.drive_root)
        except config.ConfigError:
            root = None
        res = connhealth.run_all(connhealth.Health(config.data_dir()),
                                 [c for c in items if not connwatch.excluded(c, pats)],
                                 fallbacks={"gdrive": connhealth.drive_fallback(root)})
        print("проверка работой:" if res else "проверка работой: вызовов для оценки нет")
        for x in res:
            print("  " + x)


def cmd_dedup(a):
    """Поиск и безопасное схлопывание дублей чатов (без удаления .jsonl): по умолчанию только предпросмотр."""
    from gas_pult import focus, projects, tmux

    data = config.data_dir()
    home = os.path.expanduser("~")
    st = projects.Store(data / projects.FILE, home)
    homes: list = [None]
    base = data / "people"
    if base.is_dir():
        homes += sorted(x / "claude" for x in base.iterdir() if (x / "claude" / "projects").is_dir())
    open_sids: set[str] = set()
    try:
        cfg = config.load()
        for w in tmux.Tmux(cfg.session).windows():
            if w.get("sid"):
                open_sids.add(str(w["sid"]))
    except (config.ConfigError, OSError, LookupError):
        pass
    plan = projects.dedup_scan(st, homes, open_sids=open_sids)
    if not plan:
        print("Дублей чатов не найдено.")
        return
    total_dup = sum(len(x["supersede"]) for x in plan)
    print(f"Найдено цепочек дублей: {len(plan)} (копий к скрытию: {total_dup}; файлы .jsonl не удаляются):")
    for c in plan:
        mark = " [открыт]" if c.get("open_keep") else ""
        title = c["title"] or c["preview"]
        print(f"  {c['project_name']} · {c['started']} · {title}")
        print(f"    оставить: {c['keep'][:8]}{mark}  скрыть: {', '.join(s[:8] for s in c['supersede'])}")
    if not a.apply:
        print("\nПредпросмотр (ничего не изменено). Применить: gas-pult dedup --apply")
        return
    foc = focus.Focus(data / "focus.json")
    res = projects.apply_dedup(data, st, foc, plan)
    print(f"\nГотово: цепочек {res['chains']}, скрыто флагом {res['hidden']} копий (файлы .jsonl сохранены).")
    print(f"Бэкап: {res['backup']}")
    print(f"Откат: cp -p {res['backup']}/* {data}/ && systemctl --user restart gas-pult gas-pult-webapp")


def cmd_chats(a):
    """Своя история чатов (``conversation.py``): дочитать журналы агентов, проверить базу, выгрузить чат, показатели."""
    from gas_pult import chatstats, conversation, projects, talks

    data = config.data_dir()
    d = projects.Store(data / projects.FILE, os.path.expanduser("~")).read()
    t = talks.Talks(data)
    if a.action == "import":
        with talks.alone(data) as first:
            if not first:
                return None if a.quiet else print("Импорт уже идёт — второй не нужен.")
            t0 = time.time()
            r = t.import_all(d, talks.homes(data), Path(a.what).expanduser() if a.what else None,
                             out=None if a.quiet else print)
        return None if a.quiet else print(f"✓ Чатов {r['chats']}, журналов {r['sessions']}, новых записей {r['new']} "
                                          f"({time.time() - t0:.0f} с). База: {t.store.file}")
    if a.action == "check":
        r = t.store.check()
        bad = r["integrity"] != "ok" or r["orphans"] or r["broken"] or r["mismatch"]
        print(f"{'✗' if bad else '✓'} Чатов {r['conversations']}, журналов {r['sessions']} (без файла {r['lost']}), "
              f"записей {r['messages']}; целостность {r['integrity']}, расхождений {r['mismatch'] + r['broken']}")
        raise SystemExit(1 if bad else 0)
    if a.action == "stats":
        r = chatstats.stats(data, a.days)
        return print(json.dumps(r, ensure_ascii=False) if a.json else chatstats.report(r))
    if a.action == "account":
        return _chats_account(a, data)
    conv = projects.chat_id_of(d, a.what)
    if not (ses := t.store.sessions(conv)):
        raise SystemExit("Такого чата в истории нет. Номер чата — из «Подробнее» в панели или id разговора")
    if a.action == "show":
        return print(chatstats.show(data, conv))
    if a.action == "find":
        found = t.store.find([s["id"] for s in ses], " ".join(a.rest))
        for r in found:
            print(f"№{r.id} · {r.ts[:16].replace('T', ' ')} · {r.role}{' · ' + r.model if r.model else ''}\n{r.text}\n")
        return None if found else print("Не нашлось. Попробуйте другое слово или короче: ищем по всем сообщениям чата.")
    for r in t.store.rows([s["id"] for s in ses], tuple(x for x in conversation.ROLES if x != "mark")):
        print(json.dumps({"role": r.role, "ts": r.ts, "model": r.model, "text": r.text, "meta": r.meta},
                         ensure_ascii=False))
    return None


def _chats_account(a, data: Path):
    """Какому входу Claude владелец отдаёт историю чатов: показать, одобрить, отозвать."""
    from gas_pult import continuation, store

    mine, f = continuation.login(), data / "state.json"
    if not mine:
        raise SystemExit("Вход в Claude Code на этом сервере не выполнен")
    if a.what in ("approve", "revoke"):
        with store.locked(f):
            st = store.load(f)
            st[continuation.OK_ACCOUNTS] = continuation.approve(st, mine, a.what == "approve")
            config.write_private(f, json.dumps(st, ensure_ascii=False, indent=1))
    ok = continuation.approved(store.load(f), mine)
    print(f"Нынешний вход Claude (отметка {continuation.owner_mark(mine)}): " + (
        "одобрен — чаты других аккаунтов продолжаются под ним сами, с контекстом из истории пульта." if ok else
        "не одобрен — у чата другого аккаунта решает человек. Одобрить: gas-pult chats account approve"))


def cmd_lab(a):
    """Режим владельца: тестовые профили на его подписках (``lab.py``). Действует сразу, перезапуск не нужен."""
    from gas_pult import lab

    cfg = config.load()
    mine = lab.of(cfg)
    if a.action != "status":
        try:
            mine.switch(a.action == "on", "cli")
        except ValueError as e:
            raise SystemExit(str(e)) from None
    print("Режим владельца " + ("включён" if mine.on() else "выключен" if mine.allowed else
                                "запрещён на этом сервере (owner_lab_mode = false)"))
    for p in mine.profiles():
        what = ", ".join(lab.WHAT[x] for x in lab.WHAT if x in p["open"]) or "ничего не открыто"
        role = f" ({p['role']})" if p["role"] else ""
        print(f"· {p['name']}{role}: {what if p['live'] else 'выключен'}")


def main(argv: list[str] | None = None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["workspace"]:                       # у рабочей памяти свой разбор: она работает и без пульта
        from gas_pult.workspace.__main__ import main as workspace
        raise SystemExit(workspace(argv[1:]))
    p = argparse.ArgumentParser(prog="gas-pult", description="Telegram-пульт для сессий Claude Code в tmux.")
    p.add_argument("-V", "--version", action="version", version=f"gas-pult {__version__}")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("run", help="запустить пульт (по умолчанию)").set_defaults(fn=cmd_run)
    s = sub.add_parser("init", help="настройка: токен бота и владелец")
    s.add_argument("--owner", type=int, action="append", help="Telegram ID владельца (можно несколько)")
    s.set_defaults(fn=cmd_init)
    sub.add_parser("doctor", help="проверить установку").set_defaults(fn=cmd_doctor)
    s = sub.add_parser("voices", help="голоса: list | install <имя…>")
    s.add_argument("action", choices=["list", "install"], nargs="?", default="list")
    s.add_argument("names", nargs="*")
    s.set_defaults(fn=cmd_voices)
    s = sub.add_parser("service", help="фоновая служба: install | uninstall")
    s.add_argument("action", choices=["install", "uninstall"])
    s.set_defaults(fn=cmd_service)
    s = sub.add_parser("asr", help="распознавание речи (T-one): install [--enable] | uninstall | status | check <файл>")
    s.add_argument("action", choices=["install", "uninstall", "status", "check"], nargs="?", default="status")
    s.add_argument("file", nargs="?", help="check — файл со звуком (ogg, wav, …)")
    s.add_argument("--enable", action="store_true", help="install — сразу включить и запустить службу")
    s.add_argument("--giga", action="store_true", help="install — ещё GigaAM-v4 для итога после «Стоп» (по требованию)")
    s.add_argument("--python", help="install — каким Python создать venv службы (по умолчанию этот)")
    s.add_argument("--model", help="install — готовый model.onnx вместо скачивания (проверяется sha256)")
    s.add_argument("--realtime", action="store_true", help="check — подавать звук в темпе речи, как микрофон")
    s.set_defaults(fn=cmd_asr)
    s = sub.add_parser("webapp", help="Mini App: панель сессий в Telegram")
    s.add_argument("--port", type=int, default=8765)
    g = s.add_mutually_exclusive_group()
    g.add_argument("--tunnel", action="store_true", help="временный HTTPS-адрес Cloudflare (нужен cloudflared)")
    g.add_argument("--url", help="постоянный HTTPS-адрес перед сервером (обратный прокси)")
    s.set_defaults(fn=cmd_webapp)
    s = sub.add_parser("geoip", help="страна по IP: status [IP…] | update (скачать базу db-ip lite)")
    s.add_argument("action", choices=["status", "update"], nargs="?", default="status")
    s.add_argument("ips", nargs="*", help="проверить адреса (только для status)")
    s.set_defaults(fn=cmd_geoip)
    s = sub.add_parser("storage", help="хранение данных: status | backup | verify | enable dual|sqlite | disable")
    s.add_argument("action", choices=["status", "backup", "verify", "enable", "disable"], nargs="?", default="status")
    s.add_argument("mode", nargs="?", help="для enable: dual или sqlite")
    s.set_defaults(fn=cmd_storage)
    s = sub.add_parser("offer", help="предложения бизнесу: new <файл> | new --name … | list | revoke <код> | example")
    s.add_argument("action", choices=["new", "list", "revoke", "example"])
    s.add_argument("file", nargs="?", help="new — файл-шаблон предложения; revoke — код")
    s.add_argument("--name", help="имя бизнеса (new без файла — пример с этим именем)")
    s.add_argument("--expires", help="последний день работы ссылки, ГГГГ-ММ-ДД")
    s.add_argument("--url", help="адрес панели снаружи — чтобы напечатать готовую ссылку")
    s.set_defaults(fn=cmd_offer)
    s = sub.add_parser("invite", help="приглашение тестировщика: create <пространство> | list | revoke <код>")
    s.add_argument("action", choices=["create", "list", "revoke"])
    s.add_argument("arg", nargs="?", help="create — имя пространства; revoke — код или его первые знаки")
    s.add_argument("--role", choices=["member", "viewer"], default="member", help="роль (по умолчанию участник)")
    s.add_argument("--url", help="адрес панели снаружи — чтобы напечатать готовую ссылку")
    s.set_defaults(fn=cmd_invite)
    s = sub.add_parser("smoke", help="проверка пространства: session <пространство> — сеанс синтетического участника")
    s.add_argument("action", choices=["session"])
    s.add_argument("space", help="имя пространства (например, e2e-smoke)")
    s.add_argument("--out", help="куда записать куки (по умолчанию ~/.config/gas-pult/space-smoke.cookie)")
    s.set_defaults(fn=cmd_smoke)
    s = sub.add_parser("email", help="почта для входа по коду: status | password | test <адрес>")
    s.add_argument("action", choices=["status", "password", "test"], nargs="?", default="status")
    s.add_argument("to", nargs="?", help="test — куда отправить пробное письмо")
    s.set_defaults(fn=cmd_email)
    s = sub.add_parser("oidc", help="вход через Google и Яндекс ID: status [--url …] | secret google|yandex")
    s.add_argument("action", choices=["status", "secret"], nargs="?", default="status")
    s.add_argument("provider", nargs="?", help="secret — google или yandex")
    s.add_argument("--url", help="адрес панели снаружи (как у gas-pult webapp --url) — для адреса возврата")
    s.set_defaults(fn=cmd_oidc)
    s = sub.add_parser("secrets", help="скрытие секретов от модели: install | uninstall | status [--config-dir …]")
    s.add_argument("action", choices=["install", "uninstall", "status"], nargs="?", default="status")
    s.add_argument("--config-dir", help="папка Claude Code (по умолчанию $CLAUDE_CONFIG_DIR или ~/.claude)")
    s.add_argument("--python", help="чем запускать хук (по умолчанию — этот Python)")
    s.set_defaults(fn=cmd_secrets)
    s = sub.add_parser("connectors", help="вход коннекторов: watch [--dry-run|--install|--uninstall] · vault init · "
                                          "forget [harness:имя]")
    s.add_argument("action", choices=["watch", "vault", "forget"])
    s.add_argument("sub", nargs="?", default="", help="vault — init; forget — harness:имя (пусто — все)")
    s.add_argument("--dry-run", action="store_true", help="watch — только показать: ни состояния, ни задач, ни событий")
    s.add_argument("--install", action="store_true", help="watch — поставить systemd-таймер раз в 30 минут")
    s.add_argument("--uninstall", action="store_true", help="watch — убрать таймер")
    s.set_defaults(fn=cmd_connectors)
    s = sub.add_parser("usage", help="функции панели: report — что не открывали 30 дней и что в ходу (файл и текст)")
    s.add_argument("action", choices=["report"], nargs="?", default="report")
    s.set_defaults(fn=cmd_usage)
    s = sub.add_parser("funnel", help="воронка продукта: вошли → первый ответ → «Да» (события без ПД, funnel.py)")
    s.add_argument("--days", type=int, default=30, help="за сколько дней (по умолчанию 30)")
    s.add_argument("--space", help="только это пространство; «-» — только без пространства")
    s.set_defaults(fn=cmd_funnel)
    s = sub.add_parser("notify", help="своё уведомление владельцам в бот (агенту: «готово, нужен ответ»)")
    s.add_argument("text", nargs="*", help="текст; пусто — из stdin")
    s.add_argument("--window", default="", help="окно (@N), куда пойдёт ответ; по умолчанию — своё окно tmux")
    s.set_defaults(fn=cmd_notify)
    s = sub.add_parser("title", help="название чата по смыслу (агенту: «Долг: ООО Ромашка — 46 000 ₽, счёт за ноябрь»)")
    s.add_argument("text", nargs="*", help="название: кто · что · сумма или срок")
    s.add_argument("--sid", default="", help="id разговора; по умолчанию — CLAUDE_CODE_SESSION_ID агента")
    s.set_defaults(fn=cmd_title)
    s = sub.add_parser("task", help="задачи: add | list | show | take | point | done | drop | undo | update (#203)")
    s.add_argument("action", choices=["add", "list", "show", "take", "point", "done", "drop", "undo", "update"],
                   help="take — взять в работу, point — отметить сделанное, done --proof — закончить, drop — оставить")
    s.add_argument("id", nargs="?", default="", help="id задачи; у add — заголовок (или --title)")
    s.add_argument("text", nargs="?", default="", help="point: что сделано и что дальше; drop: почему оставил")
    s.add_argument("--accept", default="", help="готово, когда… — критерии приёмки")
    s.add_argument("--proof", default="", help="done: чем подтверждён результат — ссылка, вывод команды, адрес")
    s.add_argument("--file", action="append", help="файл или ссылка по задаче, можно несколько")
    s.add_argument("--force", action="store_true", help="take: забрать у другого исполнителя")
    s.add_argument("--title", default="")
    s.add_argument("--type", default="", help="command | call | write | meeting | decision | check | other")
    s.add_argument("--next", default="", help="что сделать дальше — одна строка")
    s.add_argument("--status", default="", help="todo | doing | waiting | done (по умолчанию todo)")
    s.add_argument("--chat", default="",
                   help="окно задачи: @id, номер в tmux или имя; по умолчанию — своё; none — без чата")
    s.add_argument("--link", default="", help="источник: issue, PR, документ")
    s.add_argument("--cmd", default="", help="команда (тип command)")
    s.add_argument("--phone", default="", help="телефон (тип call)")
    s.add_argument("--to", default="", help="кому (тип write)")
    s.add_argument("--draft", default="", help="черновик сообщения (тип write)")
    s.add_argument("--with", dest="with_", default="", help="с кем встреча (тип meeting)")
    s.add_argument("--when", default="", help="когда (тип meeting)")
    s.add_argument("--question", default="", help="вопрос (тип decision)")
    s.add_argument("--option", action="append", help="вариант решения (тип decision), можно несколько")
    s.add_argument("--urgent", default="", help="срочно: yes | no")
    s.add_argument("--important", default="", help="важно: yes | no")
    s.add_argument("--q", default="", help="квадрант сразу: 1 срочно и важно · 2 важно · 3 срочно · 4 ни то ни другое")
    s.add_argument("--due", default="", help="срок ГГГГ-ММ-ДД (прошёл — задача станет срочной)")
    s.add_argument("--remind-at", default="",
                   help="напомнить в ГГГГ-ММ-ДД ЧЧ:ММ по поясу --tz (телефон и Telegram владельца); отмена — task done")
    s.add_argument("--tz", default="", help="часовой пояс напоминания, например Europe/Moscow (по умолчанию — сервера)")
    s.add_argument("--scope", default="", help="personal (личное — не в рабочую сводку) | work")
    s.add_argument("--all", action="store_true", help="list: и выполненные")
    s.add_argument("--by", default="", help="кто поставил (по умолчанию «агент · окно»)")
    s.set_defaults(fn=cmd_task)
    s = sub.add_parser("tgbiz", help="служба бота Telegram Business: run — читать апдейты в журнал, команды владельца")
    s.add_argument("action", choices=["run"])
    s.set_defaults(fn=cmd_tgbiz)
    s = sub.add_parser("bridge-code", help="код пары для моста на компьютере пользователя (10 минут)")
    s.add_argument("--panel", default=os.environ.get("GAS_PULT_PANEL_URL", "http://127.0.0.1:8765"))
    s.add_argument("--url", default="", help="адрес панели снаружи — для готовой команды")
    s.set_defaults(fn=cmd_bridge_code)
    s = sub.add_parser("bridge-confirm", help="убрано: «Да» — только кнопкой в панели")
    s.add_argument("id")
    s.set_defaults(fn=cmd_bridge_confirm)
    s = sub.add_parser("bridge-mcp", help="MCP «browser-local»: браузер пользователя через мост (stdio, для агентов)")
    s.add_argument("--device", default="", help="id устройства; пусто — первое подключённое")
    s.add_argument("--panel", default=os.environ.get("GAS_PULT_PANEL_URL", "http://127.0.0.1:8765"))
    s.set_defaults(fn=cmd_bridge_mcp)
    s = sub.add_parser("pi", help="Pi: overlay --from <папка профилей> [--model deepseek-v4] — добавка к промпту окон")
    s.add_argument("action", choices=["overlay"])
    s.add_argument("--from", dest="src", required=True, help="папка профилей моделей (_core-short.md, <модель>.md)")
    s.add_argument("--model", default="deepseek-v4", help="профиль модели (имя файла без .md)")
    s.set_defaults(fn=cmd_pi)
    s = sub.add_parser("inbox", help="старый inbox → Google Диск: migrate [--dry-run] (#217)")
    s.add_argument("action", choices=["migrate"])
    s.add_argument("--dry-run", action="store_true", help="показать, что куда пойдёт, ничего не трогая")
    s.add_argument("--claude-dir", default="", help="папка Claude Code (журналы — откуда проект файла)")
    s.set_defaults(fn=cmd_inbox)
    s = sub.add_parser("chat", help="чаты: move <окно> <папка проекта> [--wait] — перенести чат в другой проект; "
                                    "say <окно|проект> \"<текст>\" — сообщение команды в чат (в Claude не уходит)")
    s.add_argument("action", choices=["move", "say"])
    s.add_argument("window", help="окно tmux: main:<имя> или @N; у say — ещё и проект pXXXXXXXXXX")
    s.add_argument("folder", help="move: папка проекта, куда перенести; say: текст сообщения")
    s.add_argument("rest", nargs="*", help=argparse.SUPPRESS)
    s.add_argument("--kind", default="info", help="say: info (по умолчанию) | fixed | ack")
    s.add_argument("--wait", action="store_true", help="идёт ход — ждать его конца (иначе — в очередь панели)")
    s.add_argument("--timeout", type=int, default=6 * 3600, help="сколько секунд ждать с --wait")
    s.set_defaults(fn=cmd_chat)
    s = sub.add_parser("lab", help="режим владельца — тестовые профили на своих подписках: status | on | off")
    s.add_argument("action", nargs="?", default="status", choices=["status", "on", "off"])
    s.set_defaults(fn=cmd_lab)
    s = sub.add_parser("chats", help="своя история чатов: import [папка] | check | stats | show <чат> | export <чат> | "
                                     "find <чат> <слова> | account [approve|revoke]")
    s.add_argument("action", choices=["import", "check", "stats", "show", "export", "find", "account"])
    s.add_argument("what", nargs="?", default="", help="import: папка с восстановленными журналами; show, export и "
                                                       "find: чат; account: approve | revoke")
    s.add_argument("--days", type=float, default=14, help="stats: за сколько дней")
    s.add_argument("--json", action="store_true", help="stats: JSON")
    s.add_argument("rest", nargs="*", help="find: что искать")
    s.add_argument("--quiet", action="store_true", help="без вывода (для фонового запуска)")
    s.set_defaults(fn=cmd_chats)
    s = sub.add_parser("dedup", help="найти и безопасно схлопнуть дубли чатов (по умолчанию только предпросмотр)")
    s.add_argument("--apply", action="store_true", help="применить (с бэкапом, без удаления .jsonl)")
    s.set_defaults(fn=cmd_dedup)
    s = sub.add_parser("last", help="последний ответ Claude в папке (текстом)")
    s.add_argument("path", nargs="?", default=".")
    s.set_defaults(fn=cmd_last)
    sub.add_parser("workspace", help="рабочая память: артефакты, поиск по файлам, выгрузка больших ответов "
                                     "(docs/WORKSPACE.md)")
    a = p.parse_args(argv)
    fn = getattr(a, "fn", None) or cmd_run
    if fn in (cmd_run, cmd_webapp):
        rogroup.regain()                               # группа pult-ro не дошла от systemd --user — получить её
    fn(a)
