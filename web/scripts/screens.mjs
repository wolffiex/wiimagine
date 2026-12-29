/**
 * Take screenshots of a game: npm run screens -- [output folder] [game]
 * Starts its own Vite and mock controller on free ports, and stops them afterwards.
 */
import { mkdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { chromium } from '@playwright/test';
import { createServer } from 'vite';
import { browserOptions } from './browser.mjs';
import { poseAt, startMock } from '../mock/server.mjs';
import { LOOP_START, tour } from '../mock/tour.mjs';

const out = resolve(process.argv[2] ?? 'screens');
const game = process.argv[3] ?? 'hand';
mkdirSync(out, { recursive: true });

const turn = (axis, degrees) => {
  const half = (degrees * Math.PI) / 360;
  return [...axis.map((v) => v * Math.sin(half)), Math.cos(half)];
};
const poses = {
  rest: poseAt(),
  high: poseAt([-0.1, 0.12, -0.05]),
  hover: poseAt([0.27, 0, 0.02]),
  touch: poseAt([-0.27, -0.13, 0.02]),
  'roll-left': poseAt([0, 0, 0], turn([0, 0, 1], 60)),
  'roll-right': poseAt([0, 0, 0], turn([0, 0, 1], -70)),
  'yaw-left': poseAt([0, 0, 0], turn([0, 1, 0], 50)),
  'pitch-up': poseAt([0, 0, 0], turn([1, 0, 0], 50)),
  below: poseAt([0.12, -0.3, 0.1]),
};

const vite = await createServer({ root: resolve(import.meta.dirname, '..'), server: { port: 5198 } });
await vite.listen();
const mock = await startMock();
const browser = await chromium.launch(browserOptions);
try {
  const open = async (query = '', prepare = async (_page) => {}) => {
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    page.on('console', (message) => message.type() === 'error' && console.error('page:', message.text()));
    await prepare(page);
    await page.goto(`http://127.0.0.1:5198/?game=${game}&port=${mock.port}${query}`);
    await page.waitForFunction(() => window.wii?.connection.open && window.wii.scene.children.length > 0);
    return page;
  };
  let page = await open();
  const shoot = async (name) => {
    await page.screenshot({ path: join(out, `${name}.png`) });
    console.log(join(out, `${name}.png`));
  };
  for (const [name, pose] of Object.entries(poses)) {
    mock.center();
    // Centering makes the previous position the origin, so go back to the start first.
    mock.pose(poseAt());
    mock.center();
    mock.pose(pose);
    await page.waitForTimeout(700);
    await shoot(name);
  }
  // Close views of the hand itself, moving only the camera.
  if (game === 'hand') {
    mock.pose(poseAt());
    mock.center();
    mock.pose(poseAt());
    const views = { 'close-player': [-0.12, 0.35, 0.5], 'close-left': [-0.6, 0.2, 0.05], 'close-right': [0.6, 0.25, 0.1], 'close-top': [0, 0.65, 0.02] };
    for (const [name, from] of Object.entries(views)) {
      await page.evaluate((at) => {
        wii.camera.position.set(...at);
        wii.camera.lookAt(0.01, 0, 0.03);
      }, from);
      await page.waitForTimeout(300);
      await shoot(name);
    }
  }
  // The loop part of the tour, with its trail and the debug overlay. The page's clock is stepped
  // by hand: without a GPU, drawing is too slow to show a real-time trail.
  await page.close();
  page = await open('&debug=1', (fresh) => fresh.clock.install());
  mock.pose(poseAt());
  mock.center();
  await page.clock.pauseAt(Date.now() + 5000);
  for (let t = LOOP_START; t < LOOP_START + 1.5; t += 0.02) {
    mock.pose(tour(t));
    await page.clock.runFor(20);
    // Reading a pixel waits for the drawing to finish, which stepped frames otherwise do not.
    await page.evaluate(() => {
      const gl = document.getElementById('view').getContext('webgl2');
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
    });
  }
  await shoot('trail-debug');
} finally {
  await browser.close();
  await mock.close();
  await vite.close();
}
