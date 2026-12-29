/** The motions named in research.md: sweeps between targets, a key turn, a loop, and holds. */
import { poseAt } from './server.mjs';

const REST = [0, 0, 0];
const LEFT = [-0.27, -0.13, 0.02];
const MIDDLE = [0, -0.13, -0.16];
const RIGHT = [0.27, -0.13, 0.02];
const lift = ([x, , z]) => [x, 0.02, z];

// [seconds, where to be at the end]
const stops = [
  [0.8, REST],
  [0.6, lift(LEFT)], [0.35, LEFT], [0.4, LEFT], [0.35, lift(LEFT)],
  [0.6, lift(MIDDLE)], [0.35, MIDDLE], [0.4, MIDDLE], [0.35, lift(MIDDLE)],
  [0.6, lift(RIGHT)], [0.35, RIGHT], [0.4, RIGHT], [0.35, lift(RIGHT)],
  [0.7, REST],
];
const SWEEPS = stops.reduce((sum, [seconds]) => sum + seconds, 0);
const TWIST = 2.5;
const LOOP = 2;
const HOLD = 1;
export const LOOP_START = SWEEPS + TWIST;
export const TOUR_SECONDS = SWEEPS + TWIST + LOOP + HOLD;

const smooth = (u) => u * u * u * (u * (u * 6 - 15) + 10);

export function tour(time) {
  let t = time % TOUR_SECONDS;
  if (t < SWEEPS) {
    let from = REST;
    for (const [seconds, to] of stops) {
      if (t < seconds) {
        const u = smooth(t / seconds);
        return poseAt(from.map((value, axis) => value + (to[axis] - value) * u));
      }
      t -= seconds;
      from = to;
    }
  }
  t -= SWEEPS;
  if (t < TWIST) {
    const roll = -1.2 * Math.sin((t / TWIST) * 2 * Math.PI);
    return poseAt(REST, [0, 0, Math.sin(roll / 2), Math.cos(roll / 2)]);
  }
  t -= TWIST;
  if (t < LOOP) {
    const angle = smooth(t / LOOP) * 2 * Math.PI;
    return poseAt([0.14 * Math.sin(angle), 0.14 * (1 - Math.cos(angle)) * 0.8, 0]);
  }
  return poseAt(REST);
}
