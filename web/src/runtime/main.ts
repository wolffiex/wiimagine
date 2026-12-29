import * as THREE from 'three';
import { Connection } from './connection';
import type { Frame, Game, Kit, StartGame } from './game';
import { Sound } from './sound';
import { FrameStats } from './stats';

const params = new URLSearchParams(location.search);
const gameName = params.get('game') ?? 'hand';
const element = (id: string) => document.getElementById(id)!;
const hud = element('hud');
const notice = element('notice');
const errorBox = element('error');
const debug = element('debug');

const connection = new Connection(`ws://127.0.0.1:${params.get('port') ?? 8765}`);
const sound = new Sound();
const stats = new FrameStats();

const renderer = new THREE.WebGLRenderer({
  canvas: element('view') as HTMLCanvasElement,
  antialias: true,
  powerPreference: 'high-performance',
});
// One rendered pixel per 1080p pixel at most: the target is an integrated GPU.
renderer.setPixelRatio(Math.min(devicePixelRatio, 1));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
renderer.toneMapping = THREE.NeutralToneMapping;

let game: Game | null = null;
let scene = new THREE.Scene();
let camera = new THREE.PerspectiveCamera();
let startedAt = 0;

// ---- Starting, replacing and stopping games

let newestLoad = 0;

async function loadGame() {
  const load = ++newestLoad;
  compileError = '';
  let start: StartGame;
  try {
    if (!/^[\w-]+$/.test(gameName)) throw new Error('Game names use letters, digits, - and _ only.');
    // A fresh query makes the browser fetch the edited file again.
    const version = load > 1 ? `?t=${Date.now()}` : '';
    const module = await import(/* @vite-ignore */ `/src/games/${gameName}.ts${version}`);
    if (load !== newestLoad) return;
    start = module.default;
    if (typeof start !== 'function') throw new Error('The module has no default export function.');
  } catch (error) {
    if (load !== newestLoad) return;
    stopGame();
    showError(`Could not load “${gameName}”`, error, compileError);
    return;
  }
  startGame(start);
}

function startGame(start: StartGame) {
  stopGame();
  errorBox.hidden = true;
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(40, 1, 0.02, 50);
  camera.position.set(0, 0.6, 1.4);
  camera.lookAt(0, 0, 0);
  const kit: Kit = {
    scene,
    camera,
    hud,
    sound,
    rumble: (ms) => connection.send({ type: 'rumble', ms: Math.round(ms) }),
    event: (name, data = {}) => connection.send({ type: 'event', name, data }),
    center: () => connection.send({ type: 'center' }),
  };
  startedAt = performance.now();
  try {
    game = start(kit);
    if (typeof game?.update !== 'function') throw new Error('The game did not return an update function.');
  } catch (error) {
    failGame(error);
  }
}

function stopGame() {
  const old = game;
  game = null;
  try {
    old?.dispose?.();
  } catch (error) {
    console.error('Game dispose failed', error);
  }
  scene.traverse((object) => {
    if (object instanceof THREE.Light) object.dispose();
    const { geometry, material } = object as THREE.Mesh;
    geometry?.dispose();
    for (const each of material ? [material].flat() : []) {
      for (const value of Object.values(each)) if (value instanceof THREE.Texture) value.dispose();
      each.dispose();
    }
  });
  if (scene.background instanceof THREE.Texture) scene.background.dispose();
  scene = new THREE.Scene();
  hud.replaceChildren();
}

function failGame(error: unknown) {
  stopGame();
  showError(`“${gameName}” stopped working`, error);
}

function showError(title: string, error: unknown, detail = '') {
  console.error(title, error);
  const heading = document.createElement('strong');
  heading.textContent = title;
  const message = document.createElement('p');
  message.textContent = detail || (error instanceof Error ? error.message : String(error));
  const where = document.createElement('pre');
  if (!detail && error instanceof Error) {
    where.textContent = (error.stack ?? '')
      .split('\n')
      .filter((line) => /\/src\/(games|models)\//.test(line))
      .slice(0, 4)
      .map((line) => line.trim().replace(location.origin, '').replace(/\?[^:]*/, ''))
      .join('\n');
  }
  errorBox.replaceChildren(heading, message, where);
  errorBox.hidden = false;
}

// Errors from a game's own timers and promises, which update() cannot catch.
const fromGame = (error: unknown) => error instanceof Error && /\/src\/games\//.test(error.stack ?? '');
addEventListener('error', (event) => fromGame(event.error) && failGame(event.error));
addEventListener('unhandledrejection', (event) => fromGame(event.reason) && failGame(event.reason));

let compileError = '';
import.meta.hot?.on('vite:error', ({ err }) => {
  compileError = [err.message, err.frame].filter(Boolean).join('\n');
  // This can arrive just after the failed import, when the error is already showing.
  if (!game && !errorBox.hidden) showError(`Could not load “${gameName}”`, err, compileError);
});
import.meta.hot?.on('games:changed', ({ games }: { games: string[] }) => {
  if (games.includes(gameName)) void loadGame();
});

// ---- Connection state on screen

function showNotice() {
  const { open, status } = connection;
  let title = '';
  let detail = '';
  if (!open) {
    title = 'Controller program not running';
    detail = 'Trying to reconnect…';
  } else if (status && !status.connected) {
    title = 'Wii Remote disconnected';
    detail = status.message || 'Press any button on the remote.';
  } else if (status && !status.calibrated) {
    title = 'Hold the remote still';
    detail = status.message || 'Calibrating…';
  } else if (status?.message) {
    detail = status.message;
  }
  const heading = document.createElement('strong');
  heading.textContent = title;
  notice.replaceChildren(...(title ? [heading] : []), detail);
  notice.hidden = !title && !detail;
}
connection.onChange = showNotice;
// Give the first connection a moment before saying anything is wrong.
setTimeout(showNotice, 800);

// ---- Frame loop

const frame: Frame = {
  time: 0,
  dt: 0,
  position: new THREE.Vector3(),
  rotation: new THREE.Quaternion(),
  gyro: new THREE.Vector3(),
  acc: new THREE.Vector3(0, 1, 0),
  held: new Set(),
  pressed: new Set(),
  centered: false,
  connected: false,
};

let previous = performance.now();
let debugDrawn = 0;

renderer.setAnimationLoop((now) => {
  stats.add(now - previous);
  frame.dt = Math.min(Math.max(now - previous, 0) / 1000, 0.1);
  previous = now;

  const width = innerWidth;
  const height = innerHeight;
  const size = renderer.getSize(new THREE.Vector2());
  if (size.x !== width || size.y !== height) renderer.setSize(width, height, false);
  if (camera.aspect !== width / height) {
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }

  const { pose } = connection;
  if (pose) {
    frame.position.fromArray(pose.position);
    frame.rotation.fromArray(pose.rotation);
    frame.gyro.fromArray(pose.gyro);
    frame.acc.fromArray(pose.acc);
    frame.held = new Set(pose.buttons);
  }
  const poseAge = performance.now() - connection.poseArrived;
  Object.assign(frame, connection.takeEdges());
  frame.connected = connection.open && connection.status?.connected === true;
  frame.time = Math.max(now - startedAt, 0) / 1000;

  try {
    game?.update(frame);
    renderer.render(scene, camera);
  } catch (error) {
    failGame(error);
  }

  if (!debug.hidden && now - debugDrawn > 250) {
    debugDrawn = now;
    drawDebug(now, poseAge);
  }
});

// ---- Debug overlay and keys

function drawDebug(now: number, poseAge: number) {
  const { median, p95 } = stats.summary();
  const { open, status, source, tracker, lost, gaps, pose } = connection;
  debug.textContent = [
    `game      ${gameName}`,
    `frame     ${median.toFixed(1)} ms median, ${p95.toFixed(1)} ms p95`,
    `drawing   ${renderer.info.render.calls} calls, ${(renderer.info.render.triangles / 1000).toFixed(0)}k triangles`,
    `poses     ${connection.poseRate(now)} per second`,
    `pose age  ${pose ? `${poseAge.toFixed(1)} ms since arrival` : 'no pose yet'}`,
    `lost      ${lost} in ${gaps} gaps`,
    `source    ${source || '-'}`,
    `tracker   ${tracker || '-'}`,
    `remote    ${!open ? 'no controller program' : status?.connected ? 'connected' : 'disconnected'}`,
  ].join('\n');
}

debug.hidden = params.get('debug') !== '1';
addEventListener('keydown', (event) => {
  if (event.repeat) return;
  if (event.key === 'd') debug.hidden = !debug.hidden;
  if (event.key === 'c') connection.send({ type: 'center' });
});

// Read by the browser tests, and handy in the console.
Object.assign(window, { wii: { connection, get scene() { return scene; }, get camera() { return camera; } } });

void loadGame();
