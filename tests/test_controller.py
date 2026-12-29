import json

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from wiimagine.controller.report import Calibration, decode, encode, factory_bytes
from wiimagine.controller.session import Recorder, Session, face_forward
from wiimagine.controller.sources import Replay, apply, simulated_reports
from wiimagine.trackers import TRACKERS

MS = 1_000_000
FLAT = (0, 1, 0)

# A real remote's EEPROM bytes from WiiBrew.
WIIBREW_ACC = bytes.fromhex("828282159c9c9e38403e")


def report(buttons=(0, 0), acc=(0x80, 0x80, 0x9A), gyro=(0x00, 0x00, 0x00, 0x83, 0x82, 0x82)):
    """Bytes written out by hand. By default: flat, still, slow mode."""
    return bytes([0x35, *buttons, *acc, *gyro]) + bytes(10)


def session(tracker="physical", recorder=None):
    out = []
    s = Session(TRACKERS[tracker](), out.append, recorder)
    s.connect(0, *factory_bytes())
    return s, out


def poses(out):
    return [m for m in out if m["type"] == "pose"]


def hold(s, start_ms, count, step=10, **kwargs):
    raw = encode((0, 0, 0), FLAT, **kwargs)
    for i in range(count):
        s.report((start_ms + i * step) * MS, raw)
    return start_ms + count * step


def test_decodes_a_flat_still_report():
    sample = decode(report(), Calibration())
    np.testing.assert_allclose(sample.acc, [0, 1, 0])
    np.testing.assert_allclose(sample.gyro, 0)
    assert sample.buttons == ()


def test_accelerometer_axes_and_low_bits():
    # The sensor's x points left and y toward the player.
    np.testing.assert_allclose(decode(report(acc=(0x9A, 0x80, 0x80)), Calibration()).acc, [-1, 0, 0])
    np.testing.assert_allclose(decode(report(acc=(0x80, 0x9A, 0x80)), Calibration()).acc, [0, 0, 1])
    low = decode(report(buttons=(0x60, 0x60), acc=(0x80,) * 3), Calibration())
    np.testing.assert_allclose(low.acc * 104, [-3, 2, 2])
    assert low.buttons == ()


# Raw 0x3000 is 4096 above center, or 0x4000 in 16 bits: 4096 * 4 / 0x4400 of full scale.
@pytest.mark.parametrize("gyro, axis, sign", [
    ((0, 0, 0, 0xC3, 0x82, 0x82), 1, 1),  # raw yaw rises turning left
    ((0, 0, 0, 0x83, 0xC2, 0x82), 2, 1),  # raw roll rises rolling left
    ((0, 0, 0, 0x83, 0x82, 0xC2), 0, -1),  # raw pitch rises nose down
])
def test_gyro_axes_and_speed_modes(gyro, axis, sign):
    expected = np.zeros(3)
    expected[axis] = sign * np.radians(0x4000 / 0x4400 * 270)
    np.testing.assert_allclose(decode(report(gyro=gyro), Calibration()).gyro, expected)
    fast = list(gyro)
    byte, bit = {0: (3, 1), 1: (3, 2), 2: (4, 2)}[axis]  # only this axis goes fast
    fast[byte] &= ~bit
    np.testing.assert_allclose(decode(report(gyro=fast), Calibration()).gyro, expected * 1200 / 270)


def test_buttons():
    sample = decode(report(buttons=(0x1F, 0x9F)), Calibration())
    assert set(sample.buttons) == set("a b 1 2 plus minus home up down left right".split())
    assert decode(report(buttons=(0x01, 0x08)), Calibration()).buttons == ("a", "left")


def test_ignores_reports_without_gyro():
    assert decode(report(gyro=(0, 0, 0, 0, 0, 0)), Calibration()) is None  # extension data
    assert decode(report(gyro=(0xFF,) * 6), Calibration()) is None
    assert decode(b"\x31" + report()[1:], Calibration()) is None
    assert decode(report()[:8], Calibration()) is None


def test_encode_round_trip():
    gyro, acc = np.array([1.5, -9.0, 0.2]), np.array([0.5, -2.0, 1.1])
    sample = decode(encode(gyro, acc, ("a", "home")), Calibration())
    np.testing.assert_allclose(sample.gyro, gyro, atol=0.005)
    np.testing.assert_allclose(sample.acc, acc, atol=0.015)
    assert sample.buttons == ("a", "home")


def test_factory_calibration():
    _, gyro = factory_bytes()
    cal = Calibration.parse(WIIBREW_ACC * 2, gyro)
    assert cal.acc_zero == (0x209, 0x209, 0x209) and cal.acc_one == (0x273, 0x272, 0x278)
    assert cal.gyro == Calibration().gyro and cal.factory_gyro and not cal.problem


def test_bad_calibration_falls_back():
    acc, gyro = factory_bytes()
    broken = bytes([WIIBREW_ACC[0] ^ 1]) + WIIBREW_ACC[1:]
    assert Calibration.parse(broken + WIIBREW_ACC, gyro).acc_zero == (0x209,) * 3  # backup copy
    cal = Calibration.parse(broken * 2, bytes([gyro[0] ^ 1]) + gyro[1:])
    assert cal.acc_zero == (512,) * 3 and not cal.factory_gyro
    assert "accelerometer and gyro" in cal.problem
    s, out = session()
    s.connect(0, b"", b"")
    assert "typical" in s.status["message"]


def test_measures_gyro_bias_while_still():
    s, out = session()
    raw = encode((0.05, -0.04, 0.03), FLAT)
    for i in range(110):
        s.report(i * 10 * MS, raw)
    assert not out[0]["calibrated"] and s.status["calibrated"] and s.status["message"] == ""
    np.testing.assert_allclose(poses(out)[-1]["gyro"], 0, atol=1e-6)


def test_turning_is_not_mistaken_for_bias():
    s, _ = session()
    for i in range(300):
        s.report(i * 10 * MS, encode((0, 0.5, 0), FLAT))
    assert not s.status["calibrated"]


def test_centering_keeps_tilt():
    turned = Rotation.from_euler("YXZ", [70, 25, 15], degrees=True)
    expected = Rotation.from_euler("XZ", [25, 15], degrees=True)
    assert (face_forward(turned).inv() * expected).magnitude() < 1e-6
    for pitch in (90, -90):
        turned = Rotation.from_euler("YX", [70, pitch], degrees=True)
        expected = Rotation.from_euler("X", pitch, degrees=True)
        assert (face_forward(turned).inv() * expected).magnitude() < 1e-6


def test_a_centers_once_per_press():
    s, out = session()
    now = hold(s, 0, 110, buttons=("a",))  # held since connecting, so not a press
    assert sum(m["type"] == "centered" for m in out) == 2  # connecting, then gyro bias
    now = hold(s, now, 1)
    for i in range(50):
        s.report((now + i * 10) * MS, encode((0, 2, 0), (0.3, 1, 0)))
    assert np.linalg.norm(poses(out)[-1]["position"]) > 0.05
    out.clear()
    hold(s, now + 500, 5, buttons=("a",))
    assert [m["type"] for m in out[:2]] == ["centered", "pose"]
    assert sum(m["type"] == "centered" for m in out) == 1
    assert out[1]["position"] == [0, 0, 0]
    assert abs(out[1]["rotation"][1]) < 0.01


@pytest.mark.parametrize("tracker", TRACKERS)
@pytest.mark.parametrize("gap", [150, 5_000, 3_600_000])
def test_gap_does_not_move_the_hand(tracker, gap):
    s, out = session(tracker)
    now = hold(s, 0, 110)
    for i in range(30):  # moving and turning quickly when reports stop
        s.report((now + i * 10) * MS, encode((0, 1, 0), (0.8, 1, 0)))
    before = poses(out)[-1]
    hold(s, now + 290 + gap, 20)
    jump = np.subtract([p["position"] for p in poses(out)[-20:]], before["position"])
    assert np.linalg.norm(jump, axis=1).max() < 0.001
    assert [p["seq"] for p in poses(out)] == list(range(160))


def test_replay_matches_the_recording(tmp_path):
    folder = tmp_path / "recordings"
    recorder = Recorder(folder, source="live", tracker="physical")
    s, live = session(recorder=recorder)
    reports = simulated_reports()[:600]
    for i, raw in enumerate(reports):
        s.report((i * 10 + i % 3) * MS, raw)
        if i == 400:
            s.center((i * 10 + 5) * MS)
            s.event((i * 10 + 5) * MS, "target_hit", {"target": 1})
    recorder.close()
    [path] = folder.glob("*.jsonl")
    lines = [json.loads(line) for line in path.open()]
    assert [r["raw"] for r in lines if r["type"] == "report"] == [r.hex() for r in reports]
    assert {"session", "connect", "bias", "center", "event"} <= {r["type"] for r in lines}
    assert (folder / ".gitignore").read_text() == "*\n"

    with path.open("a") as file:
        file.write('{"type":"report","t_')  # cut off by a crash
    for _ in range(2):
        replayed = []
        again = Session(TRACKERS["physical"](), replayed.append)
        for record in Replay(path).records():
            if record["type"] in ("connect", "report", "center"):
                apply(again, record, record["t_ns"])
        assert replayed == live


def test_does_not_record_until_a_remote_connects(tmp_path):
    recorder = Recorder(tmp_path / "recordings")
    Session(TRACKERS["still"](), print, recorder).event(0, "early", None)
    assert not (tmp_path / "recordings").exists()
