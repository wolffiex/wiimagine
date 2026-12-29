import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from wiimagine.benchmark import run, score
from wiimagine.data import DB, RATE, SPLITS, Clips, load
from wiimagine.simulate import IDEAL, Sensor, simulate
from wiimagine.trackers import TRACKERS, Physical, RotationOnly


def path(seconds=1.0, rate=RATE):
    """A smooth 30 cm sweep to the right with no rotation, starting and ending at rest."""
    t = np.arange(0, seconds + 0.5, 1 / rate)
    s = np.clip(t / seconds, 0, 1)
    pos = np.zeros((len(t), 3))
    pos[:, 0] = 0.3 * (10 * s**3 - 15 * s**4 + 6 * s**5)
    return t, pos, np.tile(np.eye(3), (len(t), 1, 1))


def clip(t, pos, rot, sensor=IDEAL, seed=0):
    _, gyro, acc = simulate(t, pos, rot, np.random.default_rng(seed), sensor)
    return Clips(np.array(["P"]), np.array(["G"]), np.array([len(t)]),
                 gyro[None], acc[None], rot[None], pos[None])


def test_players_never_cross_splits():
    everyone = sum(SPLITS.values(), [])
    assert len(everyone) == len(set(everyone)) == 28


def test_still_remote_reads_one_g_up_in_body_axes():
    t = np.arange(60) / RATE
    rot = np.tile(Rotation.from_euler("x", 90, degrees=True).as_matrix(), (60, 1, 1))
    _, gyro, acc = simulate(t, np.zeros((60, 3)), rot, np.random.default_rng(0), IDEAL)
    np.testing.assert_allclose(acc, np.tile([0, 0, -1], (60, 1)), atol=1e-9)
    np.testing.assert_allclose(gyro, 0, atol=1e-9)


def test_gyro_is_in_body_axes():
    t = np.arange(60) / RATE
    tilt = Rotation.from_euler("z", 90, degrees=True)
    rot = (tilt * Rotation.from_rotvec(np.outer(t, [2.0, 0, 0]))).as_matrix()
    _, gyro, _ = simulate(t, np.zeros((60, 3)), rot, np.random.default_rng(0), IDEAL)
    np.testing.assert_allclose(gyro, np.tile([2.0, 0, 0], (60, 1)), atol=1e-6)


def test_simulator_resamples_and_drops():
    t, pos, rot = path()
    when, gyro, acc = simulate(t, pos, rot, np.random.default_rng(0), Sensor(drop=0.5), rate=100)
    assert np.allclose(np.diff(when), 0.01) and len(acc) == len(gyro) == len(when)
    assert 0.3 < (np.diff(gyro, axis=0) == 0).all(1).mean() < 0.7


def test_undamped_physical_recovers_an_ideal_sweep():
    c = clip(*path())
    end = run(Physical(damping=0, still_time=np.inf, reach=100), c)[0, -1]
    np.testing.assert_allclose(end, [0.3, 0, 0], atol=0.02)


def test_physical_holds_still_away_from_center():
    c = clip(*path(0.5))
    out = run(Physical(), c)[0]
    assert np.linalg.norm(out[-1]) > 0.05
    np.testing.assert_allclose(out[-5:], np.tile(out[-1], (5, 1)), atol=1e-9)


@pytest.mark.xfail(strict=True, reason="known weakness: gentle motion resembles rest")
def test_physical_follows_a_gentle_sweep():
    end = run(Physical(), clip(*path(1.5)))[0, -1]
    np.testing.assert_allclose(end, [0.3, 0, 0], atol=0.1)


def test_twist_in_place_does_not_slide():
    t = np.arange(60) / RATE
    rot = Rotation.from_rotvec(np.outer(np.sin(t * 6), [0, 0, 1.0])).as_matrix()
    c = clip(t, np.zeros((60, 3)), rot)
    for tracker in (Physical(), RotationOnly()):
        assert np.abs(run(tracker, c)).max() < 0.02


@pytest.mark.parametrize("name", TRACKERS)
def test_batch_matches_live_and_ignores_the_future(name):
    a, b = clip(*path(), Sensor(), 1), clip(*path(), Sensor(), 2)
    both = Clips(*(np.concatenate([getattr(a, f), getattr(b, f)])
                   for f in ("player", "gesture", "length", "gyro", "acc", "rot", "pos")))
    batch = run(TRACKERS[name](), both)
    np.testing.assert_allclose(batch[0], run(TRACKERS[name](), a)[0], atol=1e-9)
    a.acc[:, 40:] += 1
    a.gyro[:, 40:] += 1
    np.testing.assert_allclose(run(TRACKERS[name](), a)[0, :40], batch[0, :40], atol=1e-9)


def test_score_ignores_constant_offset_but_not_delay():
    c = clip(*path())
    perfect = score(c.pos + 5, c)
    assert perfect["250ms"][0] < 1e-9 and perfect["direction"][0] < 1e-3
    late = np.concatenate([c.pos[:, :1].repeat(6, 1), c.pos[:, :-6]], 1)
    assert score(late, c)["250ms"][0] > 0.5


@pytest.mark.skipif(not DB.exists(), reason="run: uv run wiimagine-data")
def test_gyro_axes_match_the_recorded_orientation():
    c = load("val")
    r = Rotation.from_matrix(c.rot[:, :-1].reshape(-1, 3, 3))
    turn = (r.inv() * Rotation.from_matrix(c.rot[:, 1:].reshape(-1, 3, 3))).as_rotvec() * RATE
    use = (np.arange(c.rot.shape[1] - 1)[None] < c.length[:, None] - 1).reshape(-1)
    for axis in range(3):
        measured = ((c.gyro[:, 1:] + c.gyro[:, :-1]) / 2)[..., axis].reshape(-1)
        assert np.corrcoef(turn[use, axis], measured[use])[0, 1] > 0.8
