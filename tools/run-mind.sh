#!/bin/zsh
# Bacon's mind (launchd: com.bacon.mind): the Hermes gateway for his profile
# ("bacon", or BACON_HERMES_PROFILE in .env for a second robot's checkout).
# It must start after the brain: Hermes parks the body's tool server if it cannot
# reach it at startup, and Bacon then has no body (10 Dec 2026).
cd "$(dirname "$0")/.."
PORT=$(grep -E '^BACON_TOOLS_PORT=' .env | cut -d= -f2-)
PORT=${PORT:-8774}
until /usr/bin/nc -z 127.0.0.1 "$PORT" 2>/dev/null; do
  sleep 2                      # waits as long as it takes; with BACON_MIND=claude the port never opens
done
PROFILE=$(grep -E '^BACON_HERMES_PROFILE=' .env | cut -d= -f2-)
exec "$HOME/.local/bin/hermes" -p "${PROFILE:-bacon}" gateway run
