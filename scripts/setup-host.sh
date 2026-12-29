#!/usr/bin/env bash
# Install what this computer needs to read a Wii Remote and show games over HDMI.
# Written for Ubuntu 24.04. Safe to run again. Does not reboot or change login.
#
# It changes the system in these ways:
# - installs BlueZ, Sway, PipeWire and Google Chrome, and adds Google's apt source
# - lets the plugdev group read Wii Remotes (/etc/udev/rules.d/60-wiimote.rules)
# - turns Bluetooth on at boot, and sets RefreshDiscovery = false for all devices
#   in /etc/bluetooth/main.conf, keeping a copy as main.conf.before-wiimagine
# - installs a systemd service for the TV display, which you start by hand
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=l # list services that want a restart, but leave them running
root() { sudo --preserve-env=DEBIAN_FRONTEND,NEEDRESTART_MODE "$@"; }

root apt-get update
root apt-get -o DPkg::Lock::Timeout=120 install -y --no-install-recommends \
  bluez sway grim pipewire pipewire-pulse pipewire-alsa wireplumber alsa-utils

# Google's package, because Ubuntu's Chromium is a snap. It also adds Google's
# apt source, so Chrome updates with the rest of the system.
if ! command -v google-chrome-stable >/dev/null; then
  dir=$(mktemp -d)
  chmod 755 "$dir"
  curl -fsSL -o "$dir/chrome.deb" \
    https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
  root apt-get -o DPkg::Lock::Timeout=120 install -y --no-install-recommends "$dir/chrome.deb"
  rm -r "$dir"
fi

# Let the plugdev group read Wii Remotes without root.
sudo tee /etc/udev/rules.d/60-wiimote.rules >/dev/null <<'RULES'
KERNEL=="hidraw*", KERNELS=="0005:057E:03[03][06].*", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="input", KERNEL=="event*", KERNELS=="0005:057E:03[03][06].*", GROUP="plugdev", MODE="0660"
RULES
sudo udevadm control --reload
# Some third-party remotes freeze when asked to describe themselves on each connection.
conf=/etc/bluetooth/main.conf
[ -e "$conf.before-wiimagine" ] || sudo cp "$conf" "$conf.before-wiimagine"
if grep -q '^#\?RefreshDiscovery *=' "$conf"; then
  sudo sed -i 's/^#\?RefreshDiscovery *=.*/RefreshDiscovery = false/' "$conf"
else
  sudo sed -i '0,/^\[General\]/s//[General]\nRefreshDiscovery = false/' "$conf"
fi
sudo systemctl enable --now bluetooth

# The TV display. Started by hand, not at boot.
repo=$(cd "$(dirname "$0")/.." && pwd)
sed -e "s|@USER@|$(id -un)|" -e "s|@REPO@|$repo|" "$repo/kiosk/wiimagine-kiosk.service" |
  sudo tee /etc/systemd/system/wiimagine-kiosk.service >/dev/null
sudo systemctl daemon-reload
echo "Host setup complete"
