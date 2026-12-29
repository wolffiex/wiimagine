#!/usr/bin/env bash
# Start the controller process, the game server and the display. Stops all three together.
#   WIIMAGINE_SOURCE=simulated   use a simulated remote (default: live)
set -euo pipefail
export WIIMAGINE_KIOSK="$(cd "$(dirname "$0")" && pwd)"
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"
cd "$WIIMAGINE_KIOSK/.."

pids=()
stop() { for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; wait; }
trap stop EXIT
trap 'exit 0' INT TERM

.venv/bin/wiimagine-controller --source "${WIIMAGINE_SOURCE:-live}" &
pids+=($!)
(cd web && exec node node_modules/vite/bin/vite.js) &
pids+=($!)
for _ in {1..100}; do
  curl -fs -o /dev/null http://127.0.0.1:5173/ && break
  sleep 0.1
done
sway --config "$WIIMAGINE_KIOSK/sway.conf" &
pids+=($!)
wait "${pids[2]}"
