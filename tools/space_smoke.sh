#!/usr/bin/env bash
# Сквозная проверка тестового пространства (tests/e2e/space_smoke/run.py) — ночью и после каждой выкладки.
# Настройка — файл ~/.config/gas-pult/space-smoke.env (0600, в git не попадает):
#   (необязательно: GAS_SMOKE_PYTHON=путь к python с Playwright — снимок экрана при красном шаге)
#   GAS_SMOKE_BASE=https://<адрес панели>   GAS_SMOKE_COOKIE_FILE=~/.config/gas-pult/space-smoke.cookie   GAS_SMOKE_SPACE=<слово пространства>
# Не настроено — тихо выходит (0). Выкладку не держит: после выкладки таймер/путь запускает его отдельной службой.
#   tools/space_smoke.sh               — один прогон (ночной)
#   tools/space_smoke.sh --after-deploy — после выкладки: подождать, пока панель поднимется; откатилась — не проверять
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV="${GAS_SMOKE_ENV:-$HOME/.config/gas-pult/space-smoke.env}"
# shellcheck disable=SC1090
[ -r "$ENV" ] && . "$ENV"
[ -n "${GAS_SMOKE_BASE:-}" ] && [ -n "${GAS_SMOKE_COOKIE_FILE:-}" ] || { echo "space_smoke: не настроено ($ENV)"; exit 0; }
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/gas-pult-space-smoke"
mkdir -p "$STATE"
if [ "${1:-}" = "--after-deploy" ]; then
  last=$(tail -n 1 "${GAS_DEPLOY_LOG:-$HOME/.local/state/gas-pult-deploy/log}" 2>/dev/null || true)
  case "$last" in *откат*) echo "space_smoke: выкладка откатилась — не проверяю"; exit 0 ;; esac
  sleep "${GAS_SMOKE_DELAY:-60}"                                  # панель и бот поднимаются после перезапуска
fi
exec 9>"${XDG_RUNTIME_DIR:-/tmp}/gas-pult-space-smoke.lock"
flock -n 9 || { echo "space_smoke: прогон уже идёт"; exit 0; }
out="$STATE/last.json"
"${GAS_SMOKE_PYTHON:-python3}" "$HERE/../tests/e2e/space_smoke/run.py" --shot-dir "$STATE/shots" --base "$GAS_SMOKE_BASE" --cookie-file "${GAS_SMOKE_COOKIE_FILE/#\~/$HOME}" \
  --space "${GAS_SMOKE_SPACE:-}" --issue > "$out" 2> "$STATE/last.err"
rc=$?
printf '%s\t%s\t%s\n' "$(date -Is)" "$rc" "${1:-nightly}" >> "$STATE/history.log"
exit 0                                                             # красное — в issue; службу красной не делаем
