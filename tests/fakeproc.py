"""Страховка от «осиротевших» поддельных claude: тест убили (kill -9, отмена прогона) — фикстура не успела закрыть
tmux, и скрипт-подделка с сервером tmux жили бы днями (29.12: 118 процессов старше суток, 260 МБ).
Подделка в начале запускает сторожа: пока жив процесс теста — ждёт, потом убивает свой скрипт;
окон нет — tmux закрывается сам."""
import os

WATCHDOG = f"( while kill -0 {os.getpid()} 2>/dev/null; do sleep 2; done; kill $$ ) >/dev/null 2>&1 &\n"


def guard(path):
    """Вставить сторожа в поддельный скрипт (после строки #!) и вернуть путь."""
    lines = path.read_text(encoding="utf-8").split("\n", 1)
    path.write_text(lines[0] + "\n" + WATCHDOG + lines[1], encoding="utf-8")
    return path
