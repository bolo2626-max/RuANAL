#!/usr/bin/env bash
# Explicit scripted demo, isolated from existing stores and model credentials.
set -euo pipefail
umask 077

RUANAL_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
RUANAL_PYTHON="$RUANAL_ROOT/.venv/bin/python"
RUANAL_DATA_DIR="$RUANAL_ROOT/data/ai-review-demo"
RUANAL_PORT=18082

if [ ! -x "$RUANAL_PYTHON" ]; then
  printf 'Не знайдено середовище %s. Спочатку виконайте встановлення з README.md.\n' "$RUANAL_PYTHON" >&2
  exit 1
fi
if [ ! -f "$RUANAL_ROOT/frontend/dist/index.html" ]; then
  printf 'Інтерфейс не зібраний. Виконайте: VITE_API_BASE_URL= npm --prefix frontend run build\n' >&2
  exit 1
fi

"$RUANAL_PYTHON" - "$RUANAL_PORT" <<'RUANAL_CHECK'
import socket
import sys

if sys.version_info[:2] != (3, 12):
    raise SystemExit("Для навчального прикладу потрібен Python 3.12.")
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
    try:
        listener.bind(("127.0.0.1", int(sys.argv[1])))
    except OSError:
        raise SystemExit(f"Порт {sys.argv[1]} зайнятий або недоступний. Запуск зупинено; наявний процес не змінено.")
RUANAL_CHECK

mkdir -p "$RUANAL_DATA_DIR"
cd "$RUANAL_ROOT"
printf 'Навчальний RuANAL: http://127.0.0.1:%s\nНавчальний приклад із вигаданими даними; справжній ШІ не використовується.\nЗалиште термінал відкритим. Зупинка: Ctrl+C.\n' "$RUANAL_PORT"

exec env \
  RUANAL_DEMO_MODE=1 \
  RUANAL_COOKIE_SECURE=0 \
  RUANAL_EDITOR_PASSWORD=editor-demo \
  RUANAL_JOURNALIST_PASSWORD=journalist-demo \
  RUANAL_WORKFLOW_DATABASE_URL="sqlite:///$RUANAL_DATA_DIR/workflow.sqlite3" \
  RUANAL_AUTH_DATABASE_PATH="$RUANAL_DATA_DIR/sessions.sqlite3" \
  RUANAL_MEDIA_RU_DIR='' \
  RUANAL_MEDIA_UA_DIR='' \
  MYSQL_HOST=disabled.invalid \
  RUANAL_COLLECTOR_ENABLED=0 \
  RUANAL_AI_MODE=demo \
  RUANAL_AI_ALLOW_SOURCE_PROCESSING=0 \
  RUANAL_AI_API_KEY='' \
  PYTHONPATH="$RUANAL_ROOT/backend" \
  PYTHONUNBUFFERED=1 \
  "$RUANAL_PYTHON" -m uvicorn app.main:app \
  --app-dir "$RUANAL_ROOT/backend" --host 127.0.0.1 --port "$RUANAL_PORT" --workers 1
