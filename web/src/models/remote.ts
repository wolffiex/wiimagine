import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { paint } from './surface';

/** Half width, height and length in metres, and where the middle sits relative to the grip. */
export const REMOTE_HALF = [0.0182, 0.0154, 0.074];
export const REMOTE_CENTER = [0, 0, -0.024];

/** A white Wii-style remote, buttons up, pointing along -z. The origin is the grip. */
export function createRemote() {
  const parts: THREE.BufferGeometry[] = [];
  const add = (geometry: THREE.BufferGeometry, color: string, x: number, y: number, z: number) => {
    const part = geometry.index ? geometry.toNonIndexed() : geometry;
    part.deleteAttribute('uv');
    parts.push(paint(part.translate(x, y, z), color));
  };
  const [w, h, l] = REMOTE_HALF.map((half) => half * 2);
  const top = REMOTE_HALF[1];
  const front = REMOTE_CENTER[2] - REMOTE_HALF[2];
  const box = (x: number, y: number, z: number, r: number) => new RoundedBoxGeometry(x, y, z, 2, r);
  const disc = (r: number, height: number) => new THREE.CylinderGeometry(r * 0.93, r, height, 28);

  add(new RoundedBoxGeometry(w, h, l, 4, 0.006), '#f4f5f3', ...(REMOTE_CENTER as [number, number, number]));
  // Dark sensor window on the front end.
  add(box(w * 0.74, h * 0.55, 0.003, 0.001), '#15171a', 0, 0.001, front + 0.0003);
  // Power, D-pad, A.
  add(disc(0.0032, 0.0016), '#d8574a', -0.0115, top, front + 0.009);
  add(box(0.0205, 0.004, 0.0068, 0.001), '#c3c8ca', 0, top, front + 0.025);
  add(box(0.0068, 0.004, 0.0205, 0.001), '#c3c8ca', 0, top, front + 0.025);
  add(disc(0.0066, 0.0045), '#c9ced1', 0, top, front + 0.048);
  // Minus, home, plus.
  add(disc(0.0032, 0.0022), '#c3c8ca', -0.0112, top, front + 0.068);
  add(disc(0.0032, 0.0022), '#7fc4dc', 0, top, front + 0.068);
  add(disc(0.0032, 0.0022), '#c3c8ca', 0.0112, top, front + 0.068);
  // Speaker holes, 1, 2, lights.
  for (let row = 0; row < 5; row++)
    for (let column = 0; column < 4; column++)
      add(new THREE.CylinderGeometry(0.0007, 0.0007, 0.0006, 8), '#6d7376',
        (column - 1.5) * 0.0036, top, front + 0.08 + row * 0.0032);
  add(disc(0.0046, 0.003), '#c9ced1', 0, top, front + 0.106);
  add(disc(0.0046, 0.003), '#c9ced1', 0, top, front + 0.12);
  for (let light = 0; light < 4; light++)
    add(box(0.0024, 0.0008, 0.0024, 0.0003), light === 0 ? '#39b6ff' : '#9fa8ab',
      (light - 1.5) * 0.0062, top, front + 0.135);
  // B trigger underneath.
  add(box(0.018, 0.006, 0.024, 0.002), '#dfe2e2', 0, -top - 0.0005, front + 0.044);

  const geometry = mergeGeometries(parts);
  return new THREE.Mesh(
    geometry, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.32 }));
}
