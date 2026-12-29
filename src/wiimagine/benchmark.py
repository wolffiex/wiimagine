"""Score trackers on players they were not tuned on."""

import argparse
import itertools
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from .data import RATE, SPLITS, Clips, fit_alignment, load
from .simulate import simulate_clips
from .trackers import TRACKERS, Physical, RotationOnly

HORIZONS = (0.05, 0.1, 0.25, 0.5, 1.0)
MOVING = 0.02  # metres moved within the window
HOLDING = 0.01  # metres moved within 250 ms


def run(tracker, clips: Clips) -> np.ndarray:
    """Feed samples in order, as a live game would. Returns positions [N, L, 3]."""
    tracker.reset(clips.rot[:, 0])
    out = np.zeros_like(clips.pos)
    for i in range(1, clips.pos.shape[1]):
        out[:, i] = tracker.update(1 / RATE, clips.gyro[:, i], clips.acc[:, i])
    return out


def score(predicted: np.ndarray, clips: Clips) -> dict[str, np.ndarray]:
    """Return each metric with one value per player, in centimetres or degrees."""
    players = np.unique(clips.player)
    result = {}

    def per_player(name, values, use, stat):
        owner = np.broadcast_to(clips.player[:, None], use.shape)
        picked = [values[use & (owner == p)] for p in players]
        result[name] = np.array([stat(v) if len(v) else np.nan for v in picked])

    for h in HORIZONS:
        n = round(h * RATE)
        if clips.pos.shape[1] <= n:
            continue
        true = clips.pos[:, n:] - clips.pos[:, :-n]
        guess = predicted[:, n:] - predicted[:, :-n]
        valid = np.arange(true.shape[1])[None] < (clips.length - n)[:, None]
        moved = np.linalg.norm(true, axis=2)
        error = np.linalg.norm(guess - true, axis=2) * 100
        ms = f"{h * 1000:.0f}ms"
        moving = valid & (moved > MOVING)
        per_player(ms, error, moving, np.median)
        if h == 0.25:
            per_player("250ms p95", error, moving, lambda v: np.percentile(v, 95))
            size = np.linalg.norm(guess, axis=2)
            cos = (guess * true).sum(2) / np.maximum(size * moved, 1e-12)
            # A tracker that reports no movement has no direction: count 90 degrees.
            angle = np.degrees(np.arccos(np.clip(cos, -1, 1)))
            per_player("direction", angle, moving, np.median)
            per_player("hold slide", size * 100, valid & (moved < HOLDING), np.median)
    return result


def interval(values, seed=0):
    """95% bootstrap interval of the mean, resampling players."""
    values = values[np.isfinite(values)]
    picks = np.random.default_rng(seed).integers(0, len(values), (5000, len(values)))
    return np.percentile(values[picks].mean(1), [2.5, 97.5])


def report(scores: dict[str, dict]) -> None:
    metrics = list(next(iter(scores.values())))
    print(f"\n{'mean over players':<18}" + "".join(f"{m:>11}" for m in metrics))
    for name, s in scores.items():
        print(f"{name:<18}" + "".join(f"{np.nanmean(s[m]):>11.1f}" for m in metrics))
    print("Units: cm, except direction in degrees. Lower is better.")
    # The simplest strong baseline is the one a new tracker has to beat.
    print("\n250 ms error compared with rotation")
    base = scores["rotation"]["250ms"]
    for name, s in scores.items():
        if name != "rotation":
            change = 100 * (s["250ms"] / base - 1)
            low, high = interval(change)
            print(f"{name:<18}{change.mean():+6.0f}%  95% interval {low:+.0f}% to {high:+.0f}%"
                  f"  better for {(change < 0).sum()} of {len(change)} players")


def _objective(job):
    """Average error relative to standing still, plus the penalty for sliding in holds."""
    cls, params = job
    s = score(run(cls(**params), _objective.clips), _objective.clips)
    relative = [np.nanmean(s[k]) / _objective.still[k] for k in _objective.still]
    return float(np.mean(relative) + np.nanmean(s["hold slide"]) / 10), params


def _setup():
    clips = load("train").every(4)  # all players, a quarter of the clips, for speed
    s = score(np.zeros_like(clips.pos), clips)
    _objective.clips = clips
    _objective.still = {f"{h * 1000:.0f}ms": np.nanmean(s[f"{h * 1000:.0f}ms"]) for h in HORIZONS}


def tune() -> None:
    # Reach is a comfort limit, not something these short clips can choose.
    grids = {
        RotationOnly: dict(arm=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6], tilt_rate=[0.2, 0.5, 1.0]),
        Physical: dict(damping=[0.0, 1.0, 2.0, 4.0], still_acc=[0.06, 0.12, 0.2, 0.3],
                       still_gyro=[0.3, 0.8, 1.6], still_time=[0.05, 0.1]),
    }
    with ProcessPoolExecutor(3, initializer=_setup) as pool:
        for cls, grid in grids.items():
            jobs = [(cls, dict(zip(grid, v))) for v in itertools.product(*grid.values())]
            ranked = sorted(pool.map(_objective, jobs), key=lambda r: r[0])
            print(f"\n{cls.__name__}: best of {len(jobs)} on train")
            for value, params in ranked[:4]:
                print(f"  {value:.3f}  {params}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SPLITS, default="val")
    parser.add_argument("--simulated", action="store_true",
                        help="also score on simulated sensors for the same movements")
    parser.add_argument("--tune", action="store_true", help="search settings on train")
    parser.add_argument("--fit-alignment", action="store_true",
                        help="fit the optical delay and LED offset on train")
    args = parser.parse_args()
    if args.fit_alignment:
        delay, offset, error = fit_alignment()
        print(f"delay {delay:.3f} s, LED offset {offset.round(4)} m, error {error:.3f} g")
        return
    if args.tune:
        tune()
        return
    clips = load(args.split)
    print(f"{args.split}: {len(clips.length)} clips from {len(np.unique(clips.player))} players")
    report({name: score(run(cls(), clips), clips) for name, cls in TRACKERS.items()})
    if args.simulated:
        clips = simulate_clips(clips)
        print("\nSimulated sensors, same movements")
        report({name: score(run(cls(), clips), clips) for name, cls in TRACKERS.items()})


if __name__ == "__main__":
    main()
