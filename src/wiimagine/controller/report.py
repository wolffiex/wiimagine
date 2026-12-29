"""Wii Remote Plus byte formats: report 0x35 and the two factory calibrations.

Layouts come from WiiBrew, Linux hid-wiimote and Dolphin. In the remote's own
sensor frame x points left, y toward the player and z up.

NEEDS HARDWARE CHECK: every sign in `_to_project_acc` and `_to_project_gyro`.
Lying flat, `acc` must read about [0, 1, 0]. Turning left, tipping the nose up
and rolling left (counterclockwise to the player) must each read positive, on
gyro y, x and z.
"""

import binascii
from dataclasses import dataclass

import numpy as np

REPORT = 0x35  # buttons, accelerometer and 16 extension bytes
SIZE = 22

# (byte, bit) in the two button bytes that follow the report ID.
BUTTONS = {
    "a": (1, 0x08), "b": (1, 0x04), "1": (1, 0x02), "2": (1, 0x01),
    "plus": (0, 0x10), "minus": (1, 0x10), "home": (1, 0x80),
    "up": (0, 0x08), "down": (0, 0x04), "left": (0, 0x01), "right": (0, 0x02),
}


def _to_project_acc(v):
    x, y, z = v
    return np.array([-x, z, y])


def _to_project_gyro(yaw, roll, pitch):
    # Factory scales for yaw and pitch are negative on known remotes, so a
    # calibrated rate is positive for turning right, rolling left and nose up.
    return np.array([pitch, -yaw, roll])


@dataclass(frozen=True)
class Calibration:
    """Defaults are Dolphin's typical values, used when the factory's are unreadable."""

    acc_zero: tuple = (512, 512, 512)  # 10-bit x, y, z
    acc_one: tuple = (616, 616, 616)  # reading at 1 g
    # Fast block, then slow: 16-bit zeros and scales for yaw, roll, pitch, and deg/s.
    gyro: tuple = (
        ((0x8000,) * 3, (0x3C00, 0xC400, 0x3C00), 1200),
        ((0x8000,) * 3, (0x3C00, 0xC400, 0x3C00), 270),
    )
    problem: str = ""  # shown to the player
    factory_gyro: bool = False

    @classmethod
    def parse(cls, acc: bytes, gyro: bytes) -> "Calibration":
        """Read 20 EEPROM bytes from 0x16 and 32 MotionPlus bytes from offset 0x20."""
        values, bad = {}, []
        for block in (acc[:10], acc[10:20]):
            if len(block) == 10 and (sum(block[:9]) + 0x55) & 0xFF == block[9]:
                zero, one = _ten_bit(block[:4]), _ten_bit(block[4:8])
                if all(a != b for a, b in zip(zero, one)):
                    values |= {"acc_zero": zero, "acc_one": one}
                    break
        else:
            bad.append("accelerometer")
        blocks = [_gyro_block(gyro[i : i + 13]) for i in (0, 16)] if len(gyro) == 32 else []
        if blocks and _gyro_crc(gyro) == gyro[14:16] + gyro[30:32] and all(
            degrees and all(a != b for a, b in zip(zero, scale)) for zero, scale, degrees in blocks
        ):
            values |= {"gyro": tuple(blocks), "factory_gyro": True}
        else:
            bad.append("gyro")
        problem = f"Using typical {' and '.join(bad)} calibration" if bad else ""
        return cls(**values, problem=problem)


def _ten_bit(b):
    return tuple(b[i] << 2 | (b[3] >> shift) & 3 for i, shift in enumerate((4, 2, 0)))


def _gyro_block(b):
    words = tuple(int.from_bytes(b[i : i + 2], "big") for i in range(0, 12, 2))
    return words[:3], words[3:], b[12] * 6


def _gyro_crc(b):
    return binascii.crc32(b[:14] + b[16:30]).to_bytes(4, "big")


@dataclass(frozen=True)
class Sample:
    gyro: np.ndarray  # rad/s, project body axes, startup bias still included
    acc: np.ndarray  # g, project body axes, includes gravity
    buttons: tuple


def has_gyro(raw: bytes) -> bool:
    return len(raw) >= 12 and raw[0] == REPORT and raw[11] & 3 == 2


def decode(raw: bytes, cal: Calibration) -> Sample | None:
    """Return None for reports without gyro data."""
    if not has_gyro(raw):
        return None
    # x has 10 bits. y and z have 9; their lowest bit is always 0.
    acc = np.array([
        raw[3] << 2 | (raw[1] >> 5) & 3,
        raw[4] << 2 | (raw[2] >> 4) & 2,
        raw[5] << 2 | (raw[2] >> 5) & 2,
    ])
    zero = np.array(cal.acc_zero)
    acc = (acc - zero) / (np.array(cal.acc_one) - zero)
    slow = (raw[9] & 2, raw[10] & 2, raw[9] & 1)  # yaw, roll, pitch
    rates = []
    for i in range(3):
        value = raw[6 + i] | (raw[9 + i] & 0xFC) << 6
        zeros, scales, degrees = cal.gyro[1 if slow[i] else 0]
        rates.append((value * 4 - zeros[i]) / (scales[i] - zeros[i]) * np.radians(degrees))
    held = tuple(name for name, (byte, bit) in BUTTONS.items() if raw[1 + byte] & bit)
    return Sample(_to_project_gyro(*rates), _to_project_acc(acc), held)


def encode(gyro, acc, buttons=()) -> bytes:
    """Build the report a remote with typical calibration would send."""
    cal = Calibration()
    raw = bytearray(SIZE)
    raw[0] = REPORT
    right, up, back = acc
    for i, g in enumerate((-right, back, up)):
        value = int(np.clip(round(cal.acc_zero[i] + g * (cal.acc_one[i] - cal.acc_zero[i])), 0, 1023))
        raw[3 + i] = value >> 2
        if i == 0:
            raw[1] |= (value & 3) << 5
        else:
            raw[2] |= (value & 2) << (3 + i)
    raw[11] = 2
    slow_bits = ((9, 2), (10, 2), (9, 1))
    for i, rate in enumerate((-gyro[1], gyro[2], gyro[0])):
        rate = np.degrees(rate)
        slow = abs(rate) < 400
        zeros, scales, degrees = cal.gyro[int(slow)]
        value = zeros[i] + rate / degrees * (scales[i] - zeros[i])
        value = int(np.clip(round(value / 4), 0, 0x3FFF))
        raw[6 + i] = value & 0xFF
        raw[9 + i] |= (value >> 6) & 0xFC
        if slow:
            byte, bit = slow_bits[i]
            raw[byte] |= bit
    for name in buttons:
        byte, bit = BUTTONS[name]
        raw[1 + byte] |= bit
    return bytes(raw)


def factory_bytes(cal=Calibration()) -> tuple[bytes, bytes]:
    """Pack calibration as a remote stores it, with valid checksums."""
    def ten_bit(v):
        return bytes([*(x >> 2 for x in v), (v[0] & 3) << 4 | (v[1] & 3) << 2 | v[2] & 3])

    acc = ten_bit(cal.acc_zero) + ten_bit(cal.acc_one) + b"\x40"
    acc += bytes([(sum(acc) + 0x55) & 0xFF])
    fast, slow = (
        b"".join(v.to_bytes(2, "big") for v in (*zero, *scale)) + bytes([degrees // 6, 0])
        for zero, scale, degrees in cal.gyro
    )
    crc = binascii.crc32(fast + slow).to_bytes(4, "big")
    return acc * 2, fast + crc[:2] + slow + crc[2:]
