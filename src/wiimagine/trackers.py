"""Causal trackers that turn Wii Remote samples into hand movement.

Every tracker handles a batch of N independent remotes. A live game uses N = 1.

    tracker.reset(rotation)            # [N, 3, 3] body to world, from centering
    tracker.update(dt, gyro, acc)      # each [N, 3]; returns position [N, 3]
    tracker.pause()                    # samples were missed; forget recent motion
"""

import numpy as np
from scipy.spatial.transform import Rotation

from .data import G

UP = np.array([0.0, 1.0, 0.0])


class Still:
    """Never moves. Any useful tracker must beat this."""

    def reset(self, rotation):
        self.rotation = Rotation.from_matrix(rotation)
        self.position = np.zeros((len(rotation), 3))

    def update(self, dt, gyro, acc):
        return self.position

    def pause(self):
        pass


class RotationOnly(Still):
    """Follow the gyro and swing the hand on a fixed-length arm."""

    def __init__(self, arm=0.3, tilt_rate=0.5, still_acc=0.06, still_gyro=0.3,
                 still_time=0.1):
        self.arm = arm  # metres from the pivot to the hand
        self.tilt_rate = tilt_rate  # 1/s, how fast gravity corrects tilt
        self.still_acc = still_acc  # g, change from the recent average
        self.still_gyro = still_gyro  # rad/s
        self.still_time = still_time  # seconds of calm that count as stopped

    def reset(self, rotation):
        super().reset(rotation)
        self.start = self._reach()
        self.last_gyro = self.recent_acc = None
        self.quiet = np.zeros(len(rotation))

    def pause(self):
        self.last_gyro = None

    def _reach(self):
        return self.rotation.apply([0, 0, -self.arm])

    def _turn(self, dt, gyro, acc):
        """Update orientation. Sets `stopped` where the sensors stay steady."""
        if self.last_gyro is None:
            self.last_gyro, self.recent_acc = gyro, acc
        self.rotation = self.rotation * Rotation.from_rotvec((gyro + self.last_gyro) / 2 * dt)
        self.last_gyro = gyro
        # Total acceleration barely changes in a gentle sideways sweep, so look
        # for change along each axis instead.
        self.recent_acc = self.recent_acc + (acc - self.recent_acc) * min(dt / 0.1, 1)
        calm = (np.linalg.norm(acc - self.recent_acc, axis=1) < self.still_acc) & (
            np.linalg.norm(gyro, axis=1) < self.still_gyro
        )
        self.quiet = np.where(calm, self.quiet + dt, 0)
        self.stopped = self.quiet >= self.still_time
        size = np.linalg.norm(acc, axis=1)
        trust = self.stopped & (np.abs(size - 1) < 0.1)  # gravity dominates
        measured_up = self.rotation.apply(acc) / np.maximum(size, 1e-6)[:, None]
        fix = np.cross(measured_up, UP) * trust[:, None] * min(self.tilt_rate * dt, 1)
        self.rotation = Rotation.from_rotvec(fix) * self.rotation

    def update(self, dt, gyro, acc):
        self._turn(dt, gyro, acc)
        return self._reach() - self.start


class Physical(RotationOnly):
    """Integrate acceleration with damping, stop detection and a soft reach limit.

    Damping limits drift, but it also pulls the hand back after a sweep until
    stop detection takes over.
    """

    def __init__(self, damping=1.0, reach=0.8, **steadiness):
        super().__init__(**steadiness)
        self.damping = damping  # 1/s, velocity decay
        self.reach = reach  # metres

    def reset(self, rotation):
        super().reset(rotation)
        n = len(rotation)
        self.velocity = np.zeros((n, 3))
        self.raw = np.zeros((n, 3))
        self.last_accel = None

    def pause(self):
        super().pause()
        self.last_accel = None
        self.velocity[:] = 0

    def update(self, dt, gyro, acc):
        self._turn(dt, gyro, acc)
        accel = (self.rotation.apply(acc) - UP) * G
        if self.last_accel is None:
            self.last_accel = accel
        before = self.velocity
        self.velocity = (before + (accel + self.last_accel) / 2 * dt) * np.exp(-self.damping * dt)
        self.last_accel = accel
        self.velocity[self.stopped] = 0
        self.raw = self.raw + (before + self.velocity) / 2 * dt * ~self.stopped[:, None]
        # Compress far positions. A hand at rest stays at rest wherever it is.
        far = np.maximum(np.linalg.norm(self.raw, axis=1, keepdims=True), 1e-9)
        return self.raw * (self.reach * np.tanh(far / self.reach) / far)


TRACKERS = {"still": Still, "rotation": RotationOnly, "physical": Physical}
