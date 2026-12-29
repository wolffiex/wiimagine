import * as THREE from 'three';

/** Signed distance to a shape: negative inside, positive outside. */
export type Distance = (x: number, y: number, z: number) => number;

// blend and limb are adapted from Inigo Quilez's smooth minimum and round cone,
// https://iquilezles.org/articles/distfunctions/. Used under the MIT License:
// see THIRD_PARTY.md.

/** Union of two shapes with a fillet about k wide between them. */
export function blend(a: number, b: number, k: number) {
  const h = Math.max(k - Math.abs(a - b), 0) / k;
  return Math.min(a, b) - h * h * k * 0.25;
}

/** A cone with round ends: radius ra at a, rb at b. */
export function limb(a: number[], b: number[], ra: number, rb: number): Distance {
  const [ax, ay, az] = a;
  const bx = b[0] - ax, by = b[1] - ay, bz = b[2] - az;
  const l2 = bx * bx + by * by + bz * bz;
  const rr = ra - rb;
  const a2 = l2 - rr * rr;
  const il2 = 1 / l2;
  return (x, y, z) => {
    const px = x - ax, py = y - ay, pz = z - az;
    const along = px * bx + py * by + pz * bz;
    const beyond = along - l2;
    const cx = px * l2 - bx * along, cy = py * l2 - by * along, cz = pz * l2 - bz * along;
    const x2 = cx * cx + cy * cy + cz * cz;
    const y2 = along * along * l2;
    const z2 = beyond * beyond * l2;
    const k = Math.sign(rr) * rr * rr * x2;
    if (Math.sign(beyond) * a2 * z2 > k) return Math.sqrt(x2 + z2) * il2 - rb;
    if (Math.sign(along) * a2 * y2 < k) return Math.sqrt(x2 + y2) * il2 - ra;
    return (Math.sqrt(x2 * a2 * il2) + along * rr) * il2 - ra;
  };
}

export function roundedBox(center: number[], half: number[], radius: number): Distance {
  return (x, y, z) => {
    const qx = Math.abs(x - center[0]) - half[0] + radius;
    const qy = Math.abs(y - center[1]) - half[1] + radius;
    const qz = Math.abs(z - center[2]) - half[2] + radius;
    const outside = Math.hypot(Math.max(qx, 0), Math.max(qy, 0), Math.max(qz, 0));
    return outside + Math.min(Math.max(qx, qy, qz), 0) - radius;
  };
}

/** Build a smooth mesh of where `distance` is zero, using surface nets on a grid of `cell`. */
export function meshSurface(distance: Distance, min: number[], max: number[], cell: number) {
  const n = min.map((low, axis) => Math.ceil((max[axis] - low) / cell) + 1);
  const values = new Float32Array(n[0] * n[1] * n[2]);
  const at = (i: number, j: number, k: number) => i + n[0] * (j + n[1] * k);

  // Sample whole blocks at once where the surface is certainly further than a block away.
  const block = 6;
  const reach = block * cell * 1.8;
  for (let k0 = 0; k0 < n[2]; k0 += block)
    for (let j0 = 0; j0 < n[1]; j0 += block)
      for (let i0 = 0; i0 < n[0]; i0 += block) {
        const half = (block * cell) / 2;
        const middle = distance(
          min[0] + i0 * cell + half, min[1] + j0 * cell + half, min[2] + k0 * cell + half);
        for (let k = k0; k < Math.min(k0 + block, n[2]); k++)
          for (let j = j0; j < Math.min(j0 + block, n[1]); j++)
            for (let i = i0; i < Math.min(i0 + block, n[0]); i++)
              values[at(i, j, k)] = Math.abs(middle) > reach
                ? middle
                : distance(min[0] + i * cell, min[1] + j * cell, min[2] + k * cell);
      }

  const positions: number[] = [];
  const vertexOf = new Int32Array(values.length).fill(-1);
  const corners = [0, 1, 2, 3, 4, 5, 6, 7].map((c) => [c & 1, (c >> 1) & 1, c >> 2]);
  const edges = corners.flatMap((_, c) => [1, 2, 4].filter((bit) => !(c & bit)).map((bit) => [c, c | bit]));
  const v = new Float32Array(8);
  for (let k = 0; k < n[2] - 1; k++)
    for (let j = 0; j < n[1] - 1; j++)
      for (let i = 0; i < n[0] - 1; i++) {
        let inside = 0;
        for (let c = 0; c < 8; c++) {
          v[c] = values[at(i + corners[c][0], j + corners[c][1], k + corners[c][2])];
          if (v[c] < 0) inside++;
        }
        if (inside === 0 || inside === 8) continue;
        const sum = [0, 0, 0];
        let crossings = 0;
        for (const [a, b] of edges) {
          if (v[a] < 0 === v[b] < 0) continue;
          const u = v[a] / (v[a] - v[b]);
          for (let axis = 0; axis < 3; axis++)
            sum[axis] += corners[a][axis] + (corners[b][axis] - corners[a][axis]) * u;
          crossings++;
        }
        vertexOf[at(i, j, k)] = positions.length / 3;
        [i, j, k].forEach((index, axis) => positions.push(min[axis] + (index + sum[axis] / crossings) * cell));
      }

  const triangles: number[] = [];
  const step = [1, n[0], n[0] * n[1]];
  for (let k = 1; k < n[2] - 1; k++)
    for (let j = 1; j < n[1] - 1; j++)
      for (let i = 1; i < n[0] - 1; i++) {
        const here = at(i, j, k);
        for (let axis = 0; axis < 3; axis++) {
          const solid = values[here] < 0;
          if (solid === values[here + step[axis]] < 0) continue;
          const u = step[(axis + 1) % 3], w = step[(axis + 2) % 3];
          const quad = [here, here - u, here - u - w, here - w].map((c) => vertexOf[c]);
          if (!solid) quad.reverse();
          triangles.push(quad[0], quad[1], quad[2], quad[0], quad[2], quad[3]);
        }
      }

  // Exact normals from the distance field, and one step onto the surface.
  const normals: number[] = [];
  const e = cell * 0.4;
  for (let i = 0; i < positions.length; i += 3) {
    const [x, y, z] = positions.slice(i, i + 3);
    const normal = new THREE.Vector3(
      distance(x + e, y, z) - distance(x - e, y, z),
      distance(x, y + e, z) - distance(x, y - e, z),
      distance(x, y, z + e) - distance(x, y, z - e),
    ).normalize();
    const off = THREE.MathUtils.clamp(distance(x, y, z), -cell, cell);
    positions[i] -= normal.x * off;
    positions[i + 1] -= normal.y * off;
    positions[i + 2] -= normal.z * off;
    normals.push(normal.x, normal.y, normal.z);
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geometry.setIndex(triangles);
  return geometry;
}

/** Give every vertex a color, so parts can share one material and one draw call. */
export function paint(geometry: THREE.BufferGeometry, color: THREE.ColorRepresentation) {
  const { r, g, b } = new THREE.Color(color);
  const count = geometry.getAttribute('position').count;
  const colors = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) colors.set([r, g, b], i * 3);
  geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  return geometry;
}
