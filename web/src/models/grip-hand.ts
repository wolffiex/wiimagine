import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { createRemote, REMOTE_CENTER, REMOTE_HALF } from './remote';
import { blend, limb, meshSurface, paint, roundedBox, type Distance } from './surface';

/*
 * A right hand in a fixed grasp around the remote. Millimetres, in remote axes, with the grip
 * at the origin. The palm lies along the remote's right side, the fingers pass underneath and
 * their tips come up on the left, and the thumb rests on A.
 */
interface Finger {
  /** Knuckle, two joints, tip. */
  joints: number[][];
  radii: number[];
  /** Where this finger's bone meets the wrist. */
  root: number[];
}

const FINGERS: Finger[] = [
  { joints: [[34, 5, -17], [21, -27, -36], [-5, -31, -40], [-26, -14, -39]], radii: [10.5, 9.2, 8.3, 7.2], root: [27, -9, 70] },
  { joints: [[37, -7, -5], [9, -33, -16], [-19, -29, -17], [-28.5, -3, -17]], radii: [11, 9.5, 8.6, 7.5], root: [28, -15, 72] },
  { joints: [[35, -18, 9], [7, -34, 4], [-19, -29, 3.5], [-28.5, -4, 4]], radii: [10.5, 9, 8.1, 7.1], root: [25, -22, 73] },
  { joints: [[29, -27, 24], [7, -33, 23], [-14, -29, 22], [-27, -9, 22]], radii: [9.5, 7.8, 7, 6.2], root: [20, -28, 74] },
];
const THUMB: Finger = {
  joints: [[25, 17, 25], [14, 26, -8], [1, 24, -35]],
  radii: [12, 10.2, 8.6],
  root: [21, -4, 62],
};
const WRIST = [23, -17, 88];
const ELBOW_DIRECTION = new THREE.Vector3(0.22, -0.07, 0.97).normalize();
const SLEEVE_START = 46;

const alongForearm = (distance: number, side = 0) => [
  WRIST[0] + ELBOW_DIRECTION.x * distance,
  WRIST[1] + ELBOW_DIRECTION.y * distance + side,
  WRIST[2] + ELBOW_DIRECTION.z * distance + side * 0.07,
];

const remote = roundedBox(
  REMOTE_CENTER.map((v) => v * 1000), REMOTE_HALF.map((v) => v * 1000), 6);

function handDistance(): Distance {
  const chain = ({ joints, radii }: Finger) =>
    joints.slice(1).map((joint, i) => limb(joints[i], joint, radii[i], radii[i + 1]));
  const fingers = FINGERS.map(chain);
  const thumb = chain(THUMB);
  const palm = [
    ...FINGERS.map(({ joints, radii, root }) => limb(joints[0], root, radii[0], 13)),
    // Pads at the base of the thumb and along the little finger's side.
    limb(THUMB.root, THUMB.joints[0], 17, 13),
    limb([17, -28, 40], [18, -27, 72], 12, 13),
    // Fill the back of the hand.
    limb([32, 1, 14], [27, -7, 58], 13, 15),
    // Web between thumb and index finger.
    limb([28, 12, 12], [30, 4, -4], 9, 8),
    // Wrist and forearm: two bones side by side make it wider than it is thick.
    limb(alongForearm(0, 9), alongForearm(SLEEVE_START + 30, 11), 18, 22),
    limb(alongForearm(0, -9), alongForearm(SLEEVE_START + 30, -11), 18, 22),
  ];
  return (x, y, z) => {
    let hand = palm[0](x, y, z);
    for (let i = 1; i < palm.length; i++) hand = blend(hand, palm[i](x, y, z), 12);
    let digits = Infinity;
    for (const finger of fingers) {
      let one = finger[0](x, y, z);
      for (let i = 1; i < finger.length; i++) one = blend(one, finger[i](x, y, z), 4);
      digits = digits === Infinity ? one : blend(digits, one, 1.2);
    }
    hand = blend(hand, digits, 7);
    let one = thumb[0](x, y, z);
    for (let i = 1; i < thumb.length; i++) one = blend(one, thumb[i](x, y, z), 5);
    hand = blend(hand, one, 9);
    // Leave out flesh hidden deep inside the remote.
    return Math.max(hand, -2.5 - remote(x, y, z));
  };
}

const SKIN = new THREE.Color('#e0a07c');
const FLUSH = new THREE.Color('#cf7a62');
const SHADE = new THREE.Color('#8a4a38');

function skinGeometry() {
  const distance = handDistance();
  const end = alongForearm(SLEEVE_START + 15);
  const geometry = meshSurface(distance, [-46, -90, -58], [66, 46, end[2]], 2.1);

  // Bake soft shading into the creases, and a little red into knuckles and fingertips.
  const flushed = [...FINGERS, THUMB].flatMap(({ joints }) => joints.slice(-3));
  const position = geometry.getAttribute('position');
  const normal = geometry.getAttribute('normal');
  const colors = new Float32Array(position.count * 3);
  const color = new THREE.Color();
  for (let i = 0; i < position.count; i++) {
    const p = [position.getX(i), position.getY(i), position.getZ(i)];
    const n = [normal.getX(i), normal.getY(i), normal.getZ(i)];
    let open = 0;
    for (const reach of [4, 10]) {
      const [x, y, z] = p.map((v, axis) => v + n[axis] * reach);
      open += THREE.MathUtils.clamp(Math.min(distance(x, y, z), remote(x, y, z)) / reach, 0, 1) / 2;
    }
    let red = 0;
    for (const joint of flushed) {
      const away = Math.hypot(p[0] - joint[0], p[1] - joint[1], p[2] - joint[2]);
      red = Math.max(red, THREE.MathUtils.clamp(1 - (away - 7) / 8, 0, 1));
    }
    color.copy(SKIN).lerp(FLUSH, red * 0.45).lerp(SHADE, (1 - open) * 0.85);
    color.toArray(colors, i * 3);
  }
  geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  return geometry;
}

/** A fingernail on the outside of a fingertip, `out` pointing away from the remote. */
function nail({ joints, radii }: Finger, out: THREE.Vector3) {
  const tip = new THREE.Vector3(...joints.at(-1)!);
  const forward = tip.clone().sub(new THREE.Vector3(...joints.at(-2)!)).normalize();
  const up = out.clone().addScaledVector(forward, -out.dot(forward)).normalize();
  const radius = radii.at(-1)!;
  const place = new THREE.Matrix4()
    .makeBasis(new THREE.Vector3().crossVectors(up, forward), up, forward)
    .scale(new THREE.Vector3(radius * 0.72, radius * 0.34, radius * 0.95));
  place.setPosition(tip.addScaledVector(up, radius * 0.76).addScaledVector(forward, radius * 0.12));
  const geometry = new THREE.SphereGeometry(1, 20, 14).applyMatrix4(place);
  geometry.deleteAttribute('uv');
  return paint(geometry, '#f3c3ad');
}

function sleeve() {
  // Radius against distance from the wrist: a folded cuff, then cloth, closed at the end.
  const profile = [
    [23, 6], [30, 1], [33.5, 0], [35.5, 3], [36, 9], [35.5, 19], [33.5, 22],
    [33.5, 25], [35, 34], [35, 46], [31, 53], [20, 56], [0, 57],
  ].map(([r, along]) => new THREE.Vector2(r, along + SLEEVE_START));
  const geometry = new THREE.LatheGeometry(new THREE.SplineCurve(profile).getPoints(48), 40);
  const side = new THREE.Vector3(0, 1, 0).addScaledVector(
    ELBOW_DIRECTION, -new THREE.Vector3(0, 1, 0).dot(ELBOW_DIRECTION)).normalize();
  const across = new THREE.Vector3().crossVectors(ELBOW_DIRECTION, side);
  geometry.applyMatrix4(new THREE.Matrix4()
    .makeBasis(across, ELBOW_DIRECTION, side)
    .scale(new THREE.Vector3(0.88, 1, 1.06))
    .setPosition(...(WRIST as [number, number, number])));
  geometry.deleteAttribute('uv');
  paint(geometry, '#2f6f7e');
  const colors = geometry.getAttribute('color');
  const cuff = new THREE.Color('#3f8b99');
  const uvCount = 49;
  for (let i = 0; i < colors.count; i++)
    if ((i % uvCount) / 48 < 0.6) colors.setXYZ(i, cuff.r, cuff.g, cuff.b);
  return geometry;
}

/**
 * Hand and remote as one group, in metres, with the grip at the group's origin.
 * Set the group's position and quaternion from a pose. Two draw calls.
 */
export function createGripHand() {
  const parts = [
    skinGeometry(),
    ...FINGERS.map((finger) => nail(finger, new THREE.Vector3(-1, -0.15, 0))),
    nail(THUMB, new THREE.Vector3(0.12, 1, 0)),
    sleeve(),
  ];
  const geometry = mergeGeometries(parts).scale(0.001, 0.001, 0.001);
  const hand = new THREE.Mesh(
    geometry, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.62 }));
  const group = new THREE.Group();
  group.add(hand, createRemote());
  group.traverse((object) => (object.castShadow = object.receiveShadow = true));
  return group;
}
