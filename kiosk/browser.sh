#!/usr/bin/env bash
# Run Chrome full screen with its own profile. Closing it closes the display.
google-chrome-stable --kiosk --ozone-platform=wayland \
  --user-data-dir="$HOME/.local/share/wiimagine/chrome" \
  --no-first-run --no-default-browser-check --disable-session-crashed-bubble \
  --password-store=basic --autoplay-policy=no-user-gesture-required \
  "${WIIMAGINE_URL:-http://127.0.0.1:5173/?game=hand}"
swaymsg exit
