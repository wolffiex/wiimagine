"""Simulate Wii Remote sensors from any recorded hand path.

Noise defaults come from quiet moments in 6DMG. Real grips, sensor scale errors
and bursts of packet loss are not modelled.
"""

from dataclasses import dataclass, replace

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.signal import savgol_filter
from scipy.spatial.transform import Rotation, Slerp

from .data import G, RATE, Clips


@dataclass
class Sensor:
    acc_noise: float = 0.014  # g
    acc_bias: float = 0.02  # g, constant within a clip
    acc_step: float = 1 / 24  # g, resolution seen in 6DMG
    acc_limit: float = 5.0  # g, largest reading seen in 6DMG
    gyro_noise: float = 0.03  # rad/s
    gyro_bias: float = 0.01  # rad/s left after calibration
    drop: float = 0.018  # chance that a sample repeats the previous one


IDEAL = Sensor(0, 0, 0, np.inf, 0, 0, 0)


def simulate(t, pos, rot, rng, sensor=Sensor(), rate=None, smooth=9):
    """Return (times, gyro, acc) for sensor positions [T, 3] and rotations [T, 3, 3].

    `rate` resamples the output, for example to 100 Hz. `smooth` is the odd
    filter length that keeps optical jitter out of the acceleration; 0 disables it.
    Smoothing assumes evenly spaced times.
    """
    t = np.asarray(t, float)
    if smooth:
        pos = savgol_filter(pos, smooth, 3, axis=0)
    when = t if rate is None else np.arange(t[0], t[-1], 1 / rate)
    turn = Slerp(t, Rotation.from_matrix(rot))
    body = turn(when)
    acc = body.inv().apply(CubicSpline(t, pos)(when, 2) + [0, G, 0]) / G
    half = np.median(np.diff(t)) / 2
    a, b = np.clip(when - half, t[0], t[-1]), np.clip(when + half, t[0], t[-1])
    gyro = (turn(a).inv() * turn(b)).as_rotvec() / (b - a)[:, None]

    noise = lambda size, shape: rng.normal(0, 1, shape) * size
    acc = acc + noise(sensor.acc_bias, 3) + noise(sensor.acc_noise, acc.shape)
    gyro = gyro + noise(sensor.gyro_bias, 3) + noise(sensor.gyro_noise, gyro.shape)
    if sensor.acc_step:
        acc = np.round(acc / sensor.acc_step) * sensor.acc_step
    acc = np.clip(acc, -sensor.acc_limit, sensor.acc_limit)
    kept = rng.random(len(when)) >= sensor.drop
    kept[0] = True
    source = np.maximum.accumulate(np.where(kept, np.arange(len(when)), 0))
    return when, gyro[source], acc[source]


def simulate_clips(clips: Clips, seed=0, sensor=Sensor()) -> Clips:
    """Replace the recorded sensor data with simulated data from the same paths."""
    rng = np.random.default_rng(seed)
    gyro, acc = clips.gyro.copy(), clips.acc.copy()
    for i, n in enumerate(clips.length):
        _, gyro[i, :n], acc[i, :n] = simulate(
            np.arange(n) / RATE, clips.pos[i, :n], clips.rot[i, :n], rng, sensor
        )
    return replace(clips, gyro=gyro, acc=acc)
