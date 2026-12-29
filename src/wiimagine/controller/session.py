"""Turn raw reports into protocol messages. Live, replay and simulated input all pass through here."""

import json
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from .report import Calibration, decode

STEP = 0.01  # seconds, the remote's usual report interval
GAP = 0.1  # longer silences break the motion instead of being integrated
BIAS_TIME = 1.0  # seconds of stillness needed to measure gyro bias
BIAS_SAMPLES = 20  # fewer than usual, since a still remote may send less often
BIAS_GYRO_SPREAD = 0.06  # rad/s, allows for a hand holding the remote
BIAS_ACC_SPREAD = 0.04  # g
# A slow steady turn looks still, so refuse biases larger than calibration allows.
BIAS_LIMIT = {True: 0.1, False: 0.35}  # rad/s, with and without factory calibration


class Recorder:
    """Append one session to a JSONL file, created when the first remote connects."""

    def __init__(self, folder: Path, **info):
        self.folder, self.info, self.file = folder, info, None

    def write(self, kind, t_ns, **fields):
        if self.file is None:
            if kind != "connect":
                return
            if not self.folder.exists():
                self.folder.mkdir(parents=True)
                (self.folder / ".gitignore").write_text("*\n")
            now = datetime.now().astimezone()
            self.path = self.folder / f"{now:%Y%m%d-%H%M%S-%f}.jsonl"
            self.file = self.path.open("x")
            self.flushed = t_ns
            self._line({"type": "session", "version": 1, "started": now.isoformat(), **self.info})
        self._line({"type": kind, "t_ns": t_ns, **fields})
        if kind != "report" or t_ns - self.flushed > 1e9:
            self.file.flush()
            self.flushed = t_ns

    def _line(self, fields):
        self.file.write(json.dumps(fields, separators=(",", ":")) + "\n")

    def close(self):
        if self.file:
            self.file.close()


class Session:
    """`send(message)` receives every outgoing message as a dict."""

    def __init__(self, tracker, send, recorder=None):
        self.tracker, self.send, self.recorder = tracker, send, recorder
        self.status = {"type": "status", "connected": False, "calibrated": False, "message": ""}
        self.seq = 0
        self.last = None  # time of the previous sample
        self.delays = deque(maxlen=60_000)  # ns from receiving a report to sending its pose

    def _record(self, kind, t_ns, **fields):
        if self.recorder:
            self.recorder.write(kind, t_ns, **fields)

    def set_status(self, connected, calibrated, message):
        status = {"type": "status", "connected": connected, "calibrated": calibrated,
                  "message": message}
        if status != self.status:
            self.status = status
            self.send(status)

    def connect(self, t_ns, acc_bytes, gyro_bytes):
        """Start with a new remote, given its raw factory calibration."""
        self.cal = Calibration.parse(acc_bytes, gyro_bytes)
        self._record("connect", t_ns, acc_calibration=acc_bytes.hex(),
                     gyro_calibration=gyro_bytes.hex(), problem=self.cal.problem,
                     acc_zero=self.cal.acc_zero, acc_one=self.cal.acc_one, gyro=self.cal.gyro)
        self.last = self.bias = None
        self.window = deque()
        self._show_status()

    def disconnect(self, t_ns, message):
        self._record("disconnect", t_ns)
        self.last = None
        self.set_status(False, False, message)

    def _show_status(self):
        steps = [] if self.bias is not None else ["Hold the remote still"]
        self.set_status(True, not steps, ". ".join(steps + [self.cal.problem] * bool(self.cal.problem)))

    def report(self, t_ns, raw):
        started = time.monotonic_ns()
        sample = decode(raw, self.cal)
        fields = {} if sample is None else {
            "gyro": [round(v, 5) for v in sample.gyro.tolist()],
            "acc": [round(v, 5) for v in sample.acc.tolist()], "buttons": sample.buttons}
        self._record("report", t_ns, raw=raw.hex(), **fields)
        if sample is None:
            return
        acc = sample.acc
        gyro = sample.gyro if self.bias is None else sample.gyro - self.bias

        if self.last is None:
            # The button that woke the remote must not count as a new press.
            self.buttons = sample.buttons
            self._start(t_ns, acc)
            dt = STEP
        else:
            dt = (t_ns - self.last) / 1e9
            if dt > GAP:
                dt = STEP
                # Speed and sensor readings from before a silence say nothing about now.
                self.tracker.pause()
        self.last = t_ns
        position = self.tracker.update(dt, gyro[None], acc[None])[0]

        if self.bias is None and self._measure_bias(t_ns, sample):
            gyro = sample.gyro - self.bias
            position = np.zeros(3)
        if "a" in sample.buttons and "a" not in self.buttons:
            self._reset(t_ns, self.tracker.rotation)
            position = np.zeros(3)
        self.buttons = sample.buttons

        rounded = lambda values: [round(v, 5) for v in values.tolist()]
        self.send({"type": "pose", "seq": self.seq, "t": t_ns / 1e9,
                   "position": rounded(position),
                   "rotation": rounded(self.tracker.rotation.as_quat()[0]),
                   "gyro": rounded(gyro), "acc": rounded(acc), "buttons": sample.buttons})
        self.seq += 1
        self.delays.append(time.monotonic_ns() - started)

    def _measure_bias(self, t_ns, sample):
        window = self.window
        window.append((t_ns, sample.gyro, sample.acc))
        while len(window) > 1 and t_ns - window[1][0] >= BIAS_TIME * 1e9:
            window.popleft()
        if t_ns - window[0][0] < BIAS_TIME * 1e9 or len(window) < BIAS_SAMPLES:
            return False
        gyro, acc = (np.array([row[i] for row in window]) for i in (1, 2))
        bias = gyro.mean(0)
        if (gyro.std(0).max() > BIAS_GYRO_SPREAD or acc.std(0).max() > BIAS_ACC_SPREAD
                or np.abs(bias).max() > BIAS_LIMIT[self.cal.factory_gyro]):
            return False
        self.bias = bias
        window.clear()
        self._record("bias", t_ns, gyro=bias.tolist())
        self._start(t_ns, acc.mean(0))
        self._show_status()
        return True

    def _start(self, t_ns, acc):
        """Center, taking tilt from gravity."""
        up = acc / max(np.linalg.norm(acc), 1e-6) if acc.any() else np.array([0.0, 1.0, 0.0])
        self._reset(t_ns, Rotation.align_vectors([[0, 1, 0]], [up])[0])

    def _reset(self, t_ns, rotation):
        """Make here the origin and the pointing direction forward. Tilt is kept."""
        self.tracker.reset(face_forward(rotation).as_matrix().reshape(1, 3, 3))
        self.send({"type": "centered", "t": t_ns / 1e9})

    def center(self, t_ns):
        """Center because the game asked."""
        if self.last is not None:
            self._record("center", t_ns)
            self._reset(t_ns, self.tracker.rotation)

    def event(self, t_ns, name, data):
        self._record("event", t_ns, name=name, data=data)


def face_forward(rotation: Rotation) -> Rotation:
    """Turn about the vertical so the remote points along -z."""
    x, y, z = rotation.apply([0, 0, -1]).reshape(3)
    if abs(y) > 0.95:  # nearly vertical, so use the remote's top face instead
        x, _, z = (rotation.apply([0, 1, 0]).reshape(3)) * np.sign(-y)
    return Rotation.from_euler("y", np.arctan2(x, -z)) * rotation
