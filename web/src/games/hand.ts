/**
 * Shows exactly what the tracker reports: a hand gripping the remote over three painted
 * targets. The pose is applied as received, never smoothed, limited or pulled to a target.
 */
import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import type { Game, Kit } from '../runtime/game';
import { createGripHand } from '../models/grip-hand';

/** Table top height below the centered hand, metres. */
const TABLE_Y = -0.2;
/** The hand is drawn larger than life so it reads across a room. Its movement is not scaled. */
const HAND_SCALE = 1.55;
const TARGET_RADIUS = 0.085;
/** The grip counts as touching below this height over the table: the drawn hand then rests on it. */
const TOUCH_HEIGHT = 0.085;
const TRAIL_SECONDS = 1.6;

const TARGETS = [
  { color: '#ff6f59', x: -0.27, z: 0.02, note: 392 },
  { color: '#ffc845', x: 0, z: -0.16, note: 494 },
  { color: '#3fc6b0', x: 0.27, z: 0.02, note: 587 },
];

export default function hand({ scene, camera, hud, sound, rumble, event }: Kit): Game {
  camera.fov = 24;
  camera.position.set(0, 0.86, 1.22);
  camera.lookAt(0, -0.1, -0.035);
  camera.updateProjectionMatrix();

  scene.background = backdrop();
  addLights(scene);
  addTable(scene);
  const targets = TARGETS.map((spec, index) => addTarget(scene, spec, index));
  const drop = addDropLine(scene);
  const trail = new Trail(scene);

  const grip = createGripHand();
  grip.name = 'hand';
  grip.scale.setScalar(HAND_SCALE);
  scene.add(grip);
  addHiddenOutline(grip);

  hud.innerHTML = `<div style="position:absolute;top:0;width:100%;text-align:center;opacity:.8">
    Press <b>A</b> to center &nbsp;·&nbsp; Reach down to touch a target</div>`;

  const last = new THREE.Vector3();
  let started = false;

  return {
    update({ position, rotation, time, dt, centered }) {
      grip.position.copy(position);
      grip.quaternion.copy(rotation);
      if (centered || !started) {
        trail.clear();
        last.copy(position);
        started = true;
      }

      targets.forEach((target, index) => {
        const { over, touching } = target.check(last, position);
        if (over && !target.over) {
          rumble(25);
          sound.tone(TARGETS[index].note, 0.12, { type: 'triangle', volume: 0.12 });
          event('target_hover', { target: index });
        }
        if (touching && !target.touching) {
          rumble(80);
          sound.noise(0.09, { hz: 420, volume: 0.5 });
          sound.tone(TARGETS[index].note, 0.6, { type: 'triangle', volume: 0.35 });
          sound.tone(TARGETS[index].note * 1.5, 0.7, { volume: 0.2, delay: 0.07 });
          event('target_hit', { target: index });
        }
        target.show(over, touching, dt);
      });

      drop.update(position);
      trail.update(position, time, camera);
      last.copy(position);
    },
  };
}

function backdrop() {
  const canvas = document.createElement('canvas');
  canvas.width = 480;
  canvas.height = 270;
  const paint = canvas.getContext('2d')!;
  const glow = paint.createRadialGradient(240, 70, 10, 240, 110, 300);
  glow.addColorStop(0, '#5d7f86');
  glow.addColorStop(0.5, '#33505a');
  glow.addColorStop(1, '#17262d');
  paint.fillStyle = glow;
  paint.fillRect(0, 0, 480, 270);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

function addLights(scene: THREE.Scene) {
  scene.add(new THREE.HemisphereLight('#dcebf2', '#7d5a45', 1.2));
  // Almost overhead, so the shadow lies under the hand and its size and offset show height.
  const lamp = new THREE.DirectionalLight('#fff0da', 2.8);
  lamp.position.set(-0.22, 1.2, 0.18);
  lamp.castShadow = true;
  lamp.shadow.mapSize.set(1024, 1024);
  Object.assign(lamp.shadow.camera, { left: -0.75, right: 0.75, top: 0.6, bottom: -0.6, near: 0.1, far: 2 });
  lamp.shadow.radius = 3;
  lamp.shadow.normalBias = 0.004;
  scene.add(lamp);
  const fill = new THREE.DirectionalLight('#cfe6f5', 1.1);
  fill.position.set(-0.6, 0.5, 1);
  scene.add(fill);
}

function addTable(scene: THREE.Scene) {
  const canvas = document.createElement('canvas');
  canvas.width = 1024;
  canvas.height = 512;
  const paint = canvas.getContext('2d')!;
  // Fixed pseudo-random numbers keep screenshots the same from run to run.
  let seed = 7;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let plank = 0; plank < 5; plank++) {
    const y = (plank * 512) / 5;
    paint.fillStyle = `hsl(${20 + random() * 5} 38% ${39 + random() * 6}%)`;
    paint.fillRect(0, y, 1024, 103);
    for (let line = 0; line < 46; line++) {
      const at = y + random() * 102;
      const bend = (random() - 0.5) * 14;
      paint.strokeStyle = `hsl(20 40% ${random() < 0.5 ? 22 : 56}% / ${0.05 + random() * 0.14})`;
      paint.lineWidth = 0.6 + random() * 2;
      paint.beginPath();
      paint.moveTo(0, at);
      paint.bezierCurveTo(340, at + bend, 680, at - bend, 1024, at + bend * 0.5);
      paint.stroke();
    }
    paint.fillStyle = '#3a2115cc';
    paint.fillRect(0, y, 1024, 2);
  }
  const wood = new THREE.CanvasTexture(canvas);
  wood.colorSpace = THREE.SRGBColorSpace;
  wood.anisotropy = 4;

  const top = new THREE.Mesh(
    new RoundedBoxGeometry(0.98, 0.05, 0.62, 4, 0.02), new THREE.MeshLambertMaterial({ map: wood }));
  top.position.set(0, TABLE_Y - 0.025, -0.04);
  top.receiveShadow = true;
  scene.add(top);
}

function addTarget(scene: THREE.Scene, { color, x, z }: (typeof TARGETS)[number], index: number) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 256;
  const paint = canvas.getContext('2d')!;
  const disc = (radius: number, fill: string) => {
    paint.fillStyle = fill;
    paint.beginPath();
    paint.arc(128, 128, radius, 0, Math.PI * 2);
    paint.fill();
  };
  disc(126, color);
  disc(98, '#f3e9d8');
  disc(76, color);
  disc(30, '#f3e9d8');
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;

  const material = new THREE.MeshLambertMaterial({
    map: texture, transparent: true, emissive: color, emissiveMap: texture, emissiveIntensity: 0,
  });
  const painted = new THREE.Mesh(new THREE.CircleGeometry(TARGET_RADIUS, 64), material);
  painted.name = `target-${index}`;
  painted.rotation.x = -Math.PI / 2;
  painted.position.set(x, TABLE_Y + 0.001, z);
  painted.receiveShadow = true;
  scene.add(painted);

  const ripple = new THREE.Mesh(
    new THREE.RingGeometry(0.93, 1, 64),
    new THREE.MeshBasicMaterial({ color, transparent: true, depthWrite: false }),
  );
  ripple.rotation.x = -Math.PI / 2;
  ripple.position.set(x, TABLE_Y + 0.002, z);
  ripple.visible = false;
  scene.add(ripple);

  let age = Infinity;
  const nearest = new THREE.Vector3();
  const path = new THREE.Line3();
  const middle = new THREE.Vector3();
  return {
    over: false,
    touching: false,
    /** Tests the whole path since the last frame, so a fast sweep cannot skip a target. */
    check(from: THREE.Vector3, to: THREE.Vector3) {
      path.set(from, to);
      // A slightly larger edge for leaving stops chatter from a trembling hand.
      const near = (radius: number, height: number) => {
        middle.set(x, Math.min(from.y, to.y), z);
        path.closestPointToPoint(middle, true, nearest);
        return Math.hypot(nearest.x - x, nearest.z - z) < radius && nearest.y - TABLE_Y < height;
      };
      const over = near(TARGET_RADIUS * (this.over ? 1.12 : 1), Infinity);
      const touching = over && near(TARGET_RADIUS * 1.12, TOUCH_HEIGHT * (this.touching ? 1.25 : 1));
      return { over, touching };
    },
    show(over: boolean, touching: boolean, dt: number) {
      if (touching && !this.touching) age = 0;
      this.over = over;
      this.touching = touching;
      const glow = touching ? 0.9 : over ? 0.4 : 0;
      material.emissiveIntensity += (glow - material.emissiveIntensity) * Math.min(1, dt * 18);
      age += dt;
      ripple.visible = age < 0.6;
      ripple.scale.setScalar(TARGET_RADIUS * (1 + age * 1.6));
      ripple.material.opacity = Math.max(0, 1 - age / 0.6);
    },
  };
}

/** A plumb line from the grip to a ring on the table. The ring tightens as the hand comes down. */
function addDropLine(scene: THREE.Scene) {
  const material = new THREE.MeshBasicMaterial({ color: '#ffffff', transparent: true, opacity: 0.55, depthWrite: false });
  const line = new THREE.Mesh(new THREE.CylinderGeometry(0.0013, 0.0013, 1, 6), material);
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.86, 1, 48), material);
  ring.rotation.x = -Math.PI / 2;
  scene.add(line, ring);
  return {
    update({ x, y, z }: THREE.Vector3) {
      const height = y - TABLE_Y;
      line.position.set(x, TABLE_Y + height / 2, z);
      line.scale.y = Math.max(Math.abs(height), 0.0001);
      ring.position.set(x, TABLE_Y + 0.003, z);
      ring.scale.setScalar(0.012 + Math.max(height, 0) * 0.14);
    },
  };
}

/** Draws the parts of the hand that are behind the table, so a hand below it stays visible. */
function addHiddenOutline(grip: THREE.Group) {
  const material = new THREE.MeshBasicMaterial({
    color: '#6f8f98', depthFunc: THREE.GreaterDepth, depthWrite: false,
  });
  for (const part of [...grip.children] as THREE.Mesh[]) {
    const outline = new THREE.Mesh(part.geometry, material);
    outline.renderOrder = 1;
    part.renderOrder = 2;
    grip.add(outline);
  }
}

/** A ribbon through recent grip positions that narrows and fades with age. */
class Trail {
  #points: { at: THREE.Vector3; time: number }[] = [];
  #max = 200;
  #geometry = new THREE.BufferGeometry();
  #positions = new THREE.BufferAttribute(new Float32Array(this.#max * 6), 3);
  #colors = new THREE.BufferAttribute(new Float32Array(this.#max * 8), 4);

  constructor(scene: THREE.Scene) {
    const index: number[] = [];
    for (let i = 0; i < this.#max - 1; i++) {
      const a = i * 2;
      index.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
    }
    this.#geometry.setIndex(index);
    this.#geometry.setAttribute('position', this.#positions);
    this.#geometry.setAttribute('color', this.#colors);
    const ribbon = new THREE.Mesh(this.#geometry, new THREE.MeshBasicMaterial({
      vertexColors: true, transparent: true, depthWrite: false, side: THREE.DoubleSide,
    }));
    ribbon.name = 'trail';
    ribbon.frustumCulled = false;
    scene.add(ribbon);
  }

  clear() {
    this.#points = [];
  }

  update(position: THREE.Vector3, time: number, camera: THREE.Camera) {
    const points = this.#points;
    if (!points.length || points.at(-1)!.at.distanceToSquared(position) > 1e-7)
      points.push({ at: position.clone(), time });
    while (points.length && (time - points[0].time > TRAIL_SECONDS || points.length > this.#max)) points.shift();

    const along = new THREE.Vector3();
    const side = new THREE.Vector3();
    const corner = new THREE.Vector3();
    points.forEach(({ at, time: made }, i) => {
      const fresh = 1 - (time - made) / TRAIL_SECONDS;
      along.subVectors(points[Math.min(i + 1, points.length - 1)].at, points[Math.max(i - 1, 0)].at);
      side.subVectors(camera.position, at).cross(along).setLength(0.002 + 0.006 * fresh);
      if (!Number.isFinite(side.x)) side.set(0, 0, 0);
      for (const sign of [1, -1]) {
        const vertex = i * 2 + (sign > 0 ? 0 : 1);
        corner.copy(at).addScaledVector(side, sign);
        this.#positions.setXYZ(vertex, corner.x, corner.y, corner.z);
        this.#colors.setXYZW(vertex, 0.75, 0.95, 1, fresh * 0.85);
      }
    });
    this.#positions.needsUpdate = this.#colors.needsUpdate = true;
    this.#geometry.setDrawRange(0, Math.max(0, points.length - 1) * 6);
  }
}
