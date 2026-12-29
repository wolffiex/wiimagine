"""Load 6DMG: Wii Remote Plus sensor data paired with optical tracking.

World axes: x right, y up, z toward the player. The remote points along -z in
its own axes. Units are seconds, metres, rad/s, and g for acceleration.
"""

import hashlib
import io
import sqlite3
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.signal import savgol_filter
from scipy.spatial.transform import Rotation

G = 9.81
RATE = 60.0
DB = Path(__file__).resolve().parents[2] / "data" / "MotionGesture.db"
URL = "https://zenodo.org/api/records/10471794/files/Motion%20Gesture.zip/content"
SHA256 = "d632ec6673a6dba5755c7047f44d2ad308dc4eb39baa9d90c810fa4ad5413867"

# No player appears in more than one split. Tune on train, compare ideas on
# val, and use test only to confirm a finished tracker.
SPLITS = {
    "train": "B1 C1 C2 D1 F1 J1 J3 J4 M1 M3 R1 S1 S3 T1 W1 Y1".split(),
    "val": "B2 J2 R2 Y2".split(),
    "test": "D2 J5 M2 S2 T2 U1 W2 Y3".split(),
}

# Fitted on train by `wiimagine-bench --fit-alignment`.
OPTICAL_DELAY = 0.055  # seconds the optical position trails the sensors
LED_OFFSET = np.array([0.0147, -0.0054, -0.0359])  # accelerometer to tracked LED, metres


@dataclass
class Clips:
    """N recordings on a 60 Hz grid, padded to a common length L."""

    player: np.ndarray  # [N]
    gesture: np.ndarray  # [N]
    length: np.ndarray  # [N] valid samples per clip
    gyro: np.ndarray  # [N, L, 3] body axes, bias already removed
    acc: np.ndarray  # [N, L, 3] body axes, includes gravity
    rot: np.ndarray  # [N, L, 3, 3] body to world, from 6DMG's own filter
    pos: np.ndarray  # [N, L, 3] accelerometer position in the world

    def every(self, k: int) -> "Clips":
        """Keep every k-th clip and drop padding nobody needs."""
        longest = self.length[::k].max()
        return Clips(self.player[::k], self.gesture[::k], self.length[::k],
                     *(x[::k, :longest] for x in (self.gyro, self.acc, self.rot, self.pos)))


def download() -> None:
    """Fetch the 37 MB gesture archive and unpack its database."""
    from unrar.cffi import rarfile

    if DB.exists() and hashlib.sha256(DB.read_bytes()).hexdigest() == SHA256:
        print(f"Already have {DB}")
        return
    print("Downloading 6DMG (37 MB) from Zenodo")
    with urllib.request.urlopen(URL, timeout=120) as response:
        archive = zipfile.ZipFile(io.BytesIO(response.read()))
    with tempfile.TemporaryDirectory() as tmp:
        rar = Path(tmp) / "gestures.rar"
        rar.write_bytes(archive.read("Motion Gesture/MotionGesture_042511.rar"))
        opened = rarfile.RarFile(str(rar))
        name = next(n for n in opened.namelist() if n.endswith("MotionGesture.db"))
        content = opened.read(name)
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise SystemExit("The database does not match its expected checksum")
    DB.parent.mkdir(exist_ok=True)
    DB.write_bytes(content)
    print(f"Wrote {DB}")


def load(split: str, delay=None, led_offset=None) -> Clips:
    """Load one split, correcting the optical delay and LED position."""
    delay = OPTICAL_DELAY if delay is None else delay
    led_offset = LED_OFFSET if led_offset is None else led_offset
    if not DB.exists():
        raise SystemExit("Data not found. Run: uv run wiimagine-data")
    players = SPLITS[split]
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as db:
        rows = db.execute(
            "select tester, name, length, data from GestureTable where tester in "
            f"({','.join('?' * len(players))}) order by tester, name, trial",
            players,
        ).fetchall()
    clips = []
    for player, gesture, length, blob in rows:
        raw = np.frombuffer(blob, "<f4").reshape(length, 14).astype(float)
        t = raw[:, 0] / 1000
        grid = np.arange(t[0], t[-1] - delay, 1 / RATE)
        step = np.diff(t)
        if len(grid) < 12 or step.min() <= 0 or step.max() > 0.05:
            continue

        def at(columns, when):
            return np.stack([np.interp(when, t, c) for c in columns.T], 1)

        # q and -q are the same rotation; keep signs consistent to interpolate.
        quat = raw[:, [5, 6, 7, 4]]
        flips = np.where((quat[1:] * quat[:-1]).sum(1) < 0, -1, 1)
        quat = quat * np.cumprod(np.r_[1, flips])[:, None]
        rot = Rotation.from_quat(at(quat, grid)).as_matrix()
        pos = at(raw[:, 1:4], grid + delay) - rot @ led_offset
        # Stored as yaw, pitch, roll, which turn about body y, x, z.
        clips.append(
            (player, gesture, at(raw[:, [12, 11, 13]], grid), at(raw[:, 8:11], grid), rot, pos)
        )
    if len(clips) < len(rows):
        print(f"{split}: skipped {len(rows) - len(clips)} of {len(rows)} clips (short or gaps)")
    length = np.array([len(c[2]) for c in clips])

    def pad(i):
        out = np.zeros((len(clips), length.max(), *clips[0][i].shape[1:]))
        for row, clip in zip(out, clips):
            row[: len(clip[i])] = clip[i]
            row[len(clip[i]) :] = clip[i][-1]
        return out

    return Clips(
        np.array([c[0] for c in clips]), np.array([c[1] for c in clips]), length,
        pad(2), pad(3), pad(4), pad(5),
    )


def fit_alignment() -> tuple[float, np.ndarray, float]:
    """Find the delay and LED offset that best explain train accelerometer data."""
    best = None
    for delay in np.arange(0.03, 0.0701, 0.005):
        c = load("train", delay, np.zeros(3))
        smooth = lambda x, d=0: savgol_filter(x, 9, 3, deriv=d, delta=1 / RATE, axis=1)
        inside = np.arange(c.pos.shape[1])[None] < c.length[:, None] - 5
        inside[:, :5] = False
        to_body = np.swapaxes(c.rot, 2, 3)
        ideal = (to_body @ (smooth(c.pos, 2) + [0, G, 0])[..., None])[..., 0] / G
        lever = -(to_body @ smooth(c.rot, 2)) / G
        a = lever[inside].reshape(-1, 3)
        b = (smooth(c.acc) - ideal)[inside].reshape(-1)
        offset = np.linalg.lstsq(a, b, rcond=None)[0]
        error = np.sqrt(np.mean((b - a @ offset) ** 2))
        if best is None or error < best[2]:
            best = (float(delay), offset, float(error))
    return best
