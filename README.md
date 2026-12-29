# Wiimagine

Motion-controlled games using Wii Remotes, on a Linux computer connected to a TV. A Python process reads the remote and tracks the hand; games are drawn with Three.js in Chrome.

This is an early experiment. The first game shows a virtual hand that follows yours, to reveal exactly what the tracker thinks you did. It works with a simulated remote. Tracking with a real one is untested, because neither remote tried so far has a gyro.

The research plan is in [research.md](research.md), and the plan for running games on the TV is in [docs/architecture.md](docs/architecture.md).

## What you need

- [uv](https://docs.astral.sh/uv/) and Node.js 22 or later
- For a real remote: Linux with Bluetooth, and a Wii Remote Plus or a remote with a Wii MotionPlus attached. Without a gyro, the hand does not move.
- For the TV: Ubuntu 24.04. Developed on an Intel N95 with integrated graphics.

The simulated remote needs only uv, Node.js and a browser.

## Run it

```sh
(cd web && npm install)                            # once
uv run wiimagine-controller --source simulated     # or live, or replay FILE
(cd web && npm run dev)                            # in a second terminal
```

Then open http://127.0.0.1:5173.

To use a real remote or a TV, set up the computer and pair the remote. Both scripts change system settings, listed at the top of each file. Your user must be in the `plugdev` group.

```sh
./scripts/setup-host.sh
sudo scripts/pair-remote.py                        # then press the red SYNC button
```

To show the game on the TV with a real remote, run `sudo systemctl start wiimagine-kiosk`. Stop it with `sudo systemctl stop wiimagine-kiosk`. Live sessions are saved in `recordings/`.

## Tracking benchmark

The benchmark measures how well a tracker recovers hand movement from Wii Remote sensors. It uses [6DMG](https://zenodo.org/records/10471794) (Chen, AlRegib and Juang, 2012; CC BY 4.0): 28 people making 20 gestures with a Wii Remote Plus, filmed by an optical tracker.

```sh
uv run wiimagine-data                # download the data (37 MB)
uv run wiimagine-bench               # score on validation players
uv run wiimagine-bench --simulated   # also score on simulated sensors
uv run wiimagine-bench --tune        # search settings on training players
uv run pytest
```

Use `--split test` only to confirm a finished tracker. Those eight players have not been scored yet.

To add a tracker, give it `reset` and `update` methods as in `src/wiimagine/trackers.py`, then add it to `TRACKERS`. It receives one sample at a time, so the same code can run in a live game.

### What the numbers mean

- **50ms to 1000ms:** error in how far and which way the hand moved over that interval, when it moved more than 2 cm.
- **direction:** angle between the true and estimated movement over 250 ms.
- **hold slide:** false movement over 250 ms while the hand moved less than 1 cm.

### Limits of the data

- Clips last about one second. Long holds and long play are untested.
- Some players were already moving when recording began, so trackers start with the wrong velocity.
- Data is stored at 60 Hz, which hides Bluetooth jitter and lost packets.
- Orientation comes from the remote's own sensors, so rotation error cannot be checked.
- Optical positions arrive about 55 ms late. One correction, fitted on training players, is applied to everyone; individual players vary by about 10 ms.

## License

[MIT](LICENSE). See [THIRD_PARTY.md](THIRD_PARTY.md) for work by others.
