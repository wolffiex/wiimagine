# Running games on the TV

Status on December 29, 2026: the full system runs with a simulated remote on a virtual 1080p screen, at 60 frames per second on the Intel graphics. The real remote, TV and sound are untested.

This computer reads the remote, runs the game and drives the TV over HDMI. It is an Intel N95 with integrated graphics, Bluetooth and no desktop.

| Part | Job |
|---|---|
| Python controller process | Reads the remote, records raw samples, runs the tracker, sends poses |
| Local WebSocket | Carries poses to the game, and rumble or game events back |
| Chrome with Three.js | Draws the game and plays sound, using the newest pose for each frame |
| Vite | Serves the game and reloads it when code changes |
| Sway | Shows Chrome full screen at 1080p, 60 Hz, without a desktop |

The controller process can replay a recording or simulate a remote instead of reading a real one. Games can then be built and tested with no remote or TV, and Playwright can take screenshots.

## Decisions

**Read the remote through `hidraw`.** The kernel's `hid-wiimote` driver turns on the gyro. The controller process keeps the driver's accelerometer and Motion Plus devices open so it stays on, then reads complete raw reports from `hidraw`. This keeps acceleration, rotation and buttons from the same report together, and allows factory calibration.

**Draw with Three.js in Chrome.** Games will be generated and changed often, so quick reloads and easy automated testing matter most. The estimated cost is about one frame more delay than drawing directly to the screen. If measured delay is too high, only the renderer needs replacing, because poses arrive over a socket.

**Avoid Ubuntu's Chromium package.** It installs a snap, which has known problems with Wayland. Use Google's Chrome package.

## Measure first

1. Report rate, jitter and gaps from the real remote, including while it is held still. The driver may pause reports when nothing changes.
2. Bluetooth stability. Keep a USB adapter as a fallback.
3. Frame times at 1080p, with Chrome confirmed to be using the Intel graphics.
4. Delay from hand movement to light on the screen, with the TV's game mode on and off.

## Pairing the remote

Run `sudo scripts/pair-remote.py`, then press the red SYNC button under the battery cover. Press it again if the lights stop before the script says it is connected. Do not use 1+2, which does not save the pairing.

The script works around two problems found on December 29, 2026: some remotes answer only a limited Bluetooth search, and one froze when BlueZ asked it to describe itself. A frozen remote shows four steady lights until its batteries are removed.

Keep BlueZ 5.72, since version 5.73 broke Wii Remote pairing.

## Remotes tested

Tracking needs a gyro, so it needs a Wii Remote Plus, or a Wii Remote with a Wii MotionPlus attached.

| Remote | Gyro | Reports per second | Notes |
|---|---|---|---|
| A | None | 59 | Freezes when asked to describe itself; replies are cut short |
| B | None | 228 | Pairs and reports reliably |

Both have identical accelerometer calibration, which genuine remotes should not share, so both are probably third-party.
