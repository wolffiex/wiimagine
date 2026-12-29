"""Input that needs no remote: endless simulated play and recorded sessions.

A source has `run(session)`, which feeds the session until cancelled, and
`rumble(ms)`.
"""

import asyncio
import json
import time

import numpy as np
from scipy.spatial.transform import Rotation

from ..simulate import Sensor, simulate
from .report import encode, factory_bytes

RATE = 100

# (seconds, end x, y, z in metres, end yaw and roll in degrees). None traces a loop.
# Three table targets sit at x = -0.25, 0 and 0.25.
MOVES = [
    (2.0, 0, 0, 0, 0, 0),  # hold: gyro bias, then A
    (0.6, 0.25, 0, 0, -20, 0), (0.8, 0.25, 0, 0, -20, 0),
    (0.9, -0.25, 0, 0, 20, 0), (0.8, -0.25, 0, 0, 20, 0),
    (0.6, 0, 0, 0, 0, 0), (0.6, 0, 0, 0, 0, 0),
    (0.5, 0, 0, 0, 0, -80), (0.4, 0, 0, 0, 0, -80),  # key turn in place
    (0.5, 0, 0, 0, 0, 0), (0.7, 0, 0, 0, 0, 0),
    None, (0.8, 0, 0, 0, 0, 0),
    (0.5, 0.25, 0.05, -0.05, -20, 0), (3.0, 0.25, 0.05, -0.05, -20, 0),  # long hold
    (0.6, 0, 0, 0, 0, 0), (0.6, 0, 0, 0, 0, 0),
]
LOOP_SECONDS, LOOP_RADIUS = 1.4, 0.12
PRESS_A = (1.5, 1.6)  # seconds into the segment


def hand_path():
    """Return times, positions and rotations that start and end at rest in the same pose."""
    poses, last = [], np.zeros(5)
    for move in MOVES:
        seconds, *end = move or (LOOP_SECONDS, *last)
        s = np.arange(round(seconds * RATE)) / round(seconds * RATE)
        s = (s**3 * (10 - 15 * s + 6 * s**2))[:, None]  # smooth start and stop
        part = last + (np.array(end) - last) * s
        if move is None:
            turn = 2 * np.pi * s[:, 0]
            part[:, 0] += LOOP_RADIUS * np.sin(turn)
            part[:, 1] += LOOP_RADIUS * (1 - np.cos(turn))
        poses.append(part)
        last = np.array(end, float)
    poses = np.concatenate([*poses, last[None]])
    rotation = Rotation.from_euler("YZ", poses[:, 3:], degrees=True).as_matrix()
    return np.arange(len(poses)) / RATE, poses[:, :3], rotation


def simulated_reports(seed=0):
    """One segment of 100 Hz reports. It ends where it began, so it can repeat."""
    t, position, rotation = hand_path()
    sensor = Sensor(gyro_noise=0.01)  # 6DMG's level includes real hand tremor
    _, gyro, acc = simulate(t, position, rotation, np.random.default_rng(seed), sensor)
    return [encode(g, a, ("a",) if PRESS_A[0] <= when < PRESS_A[1] else ())
            for when, g, a in zip(t[:-1], gyro, acc)]


async def sleep_until(t_ns):
    await asyncio.sleep(max(0, (t_ns - time.monotonic_ns()) / 1e9))


class Simulated:
    name = "simulated"

    async def run(self, session):
        reports = simulated_reports()
        due = time.monotonic_ns()
        session.connect(due, *factory_bytes())
        while True:
            for raw in reports:
                await sleep_until(due)
                if time.monotonic_ns() - due > 250_000_000:
                    due = time.monotonic_ns()  # this computer paused; do not rush to catch up
                session.report(due, raw)
                due += round(1e9 / RATE)

    def rumble(self, ms):
        pass


class Replay:
    name = "replay"

    def __init__(self, path, loop=False):
        self.path, self.loop = path, loop
        with open(path) as file:
            if not any('"type":"connect"' in line for line in file):
                raise ValueError(f"{path} has no recorded remote")

    def records(self):
        with open(self.path) as file:
            for line in file:
                if not line.endswith("\n"):
                    return  # the last line was cut off by a crash
                yield json.loads(line)

    async def run(self, session):
        while True:
            offset = None
            for record in self.records():
                kind = record["type"]
                if kind == "connect":
                    # Shift recorded times to now. This also skips time spent disconnected.
                    offset = time.monotonic_ns() - record["t_ns"]
                if offset is None or kind not in ("connect", "report", "center", "disconnect"):
                    continue
                t_ns = record["t_ns"] + offset
                await sleep_until(t_ns)
                apply(session, record, t_ns)
            session.disconnect(time.monotonic_ns(), "Replay finished")
            if not self.loop:
                return
            await asyncio.sleep(0.5)

    def rumble(self, ms):
        pass


def apply(session, record, t_ns):
    kind = record["type"]
    if kind == "connect":
        session.connect(t_ns, bytes.fromhex(record["acc_calibration"]),
                        bytes.fromhex(record["gyro_calibration"]))
    elif kind == "report":
        session.report(t_ns, bytes.fromhex(record["raw"]))
    elif kind == "center":
        session.center(t_ns)
    elif kind == "disconnect":
        session.disconnect(t_ns, "Remote disconnected")
