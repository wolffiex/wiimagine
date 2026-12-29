import { rmSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test as base, type Page } from '@playwright/test';
// @ts-ignore plain JavaScript
import * as mockServer from '../mock/server.mjs';

const { poseAt, startMock }: any = mockServer;

const test = base.extend<{ mock: any }>({
  mock: async ({}, use: (mock: any) => Promise<void>) => {
    const mock = await startMock();
    await use(mock);
    await mock.close();
  },
});

const open = async (page: Page, mock: any, query = '') => {
  await page.goto(`/?port=${mock.port}${query}`);
  await expect.poll(() => mock.connections).toBe(1);
  await page.waitForFunction(() => (window as any).wii.connection.status);
};
const handState = (page: Page) =>
  page.evaluate(() => {
    const hand = (window as any).wii.scene.getObjectByName('hand');
    return hand && [...hand.position.toArray(), ...hand.quaternion.toArray()].map((v: number) => +v.toFixed(5));
  });
const events = (mock: any, name: string) =>
  mock.received.filter((message: any) => message.type === 'event' && message.name === name);
const errorBox = (page: Page) => page.locator('#error');

/** Serve a game that exists only in the test. */
const serveGame = (page: Page, name: string, code: string) =>
  page.route(`**/src/games/${name}.ts*`, (route) =>
    route.fulfill({ contentType: 'text/javascript', body: code }));

test('the hand is exactly where the pose says, on and off targets', async ({ page, mock }) => {
  await open(page, mock);
  const half = Math.SQRT1_2;
  for (const [position, rotation] of [
    [[0.12, 0.05, -0.08], [0, 0, 0, 1]],
    // A hair off the center of a target: nothing may pull the hand onto it.
    [[-0.265, -0.13, 0.025], [0, half, 0, half]],
    // Below the table.
    [[0.4, -0.35, 0.1], [half, 0, 0, half]],
  ]) {
    mock.pose(poseAt(position, rotation));
    await expect.poll(() => handState(page)).toEqual([...position, ...rotation].map((v) => +v.toFixed(5)));
  }
});

test('hovering and touching a target send events and rumble once each', async ({ page, mock }) => {
  await open(page, mock);
  mock.pose(poseAt([0.27, 0, 0.02]));
  await expect.poll(() => events(mock, 'target_hover')).toHaveLength(1);
  expect(events(mock, 'target_hit')).toHaveLength(0);
  mock.pose(poseAt([0.27, -0.13, 0.02]));
  await expect.poll(() => events(mock, 'target_hit')).toEqual([
    { type: 'event', name: 'target_hit', data: { target: 2 } },
  ]);
  mock.pose(poseAt([0.271, -0.13, 0.02]));
  await page.waitForTimeout(500);
  expect(events(mock, 'target_hit')).toHaveLength(1);
  expect(mock.received.filter((m: any) => m.type === 'rumble').map((m: any) => m.ms)).toEqual([25, 80]);
});

test('a sweep across a target between two frames still counts, but centering does not', async ({ page, mock }) => {
  await open(page, mock);
  mock.pose(poseAt([-0.27, -0.13, 0.25]));
  await expect.poll(async () => (await handState(page))?.[2]).toBe(0.25);
  mock.pose(poseAt([-0.27, -0.13, -0.25]));
  await expect.poll(() => events(mock, 'target_hit').length).toBe(1);

  mock.pose(poseAt([0.5, -0.13, 0.02]));
  await expect.poll(async () => (await handState(page))?.[0]).toBe(0.5);
  await page.waitForTimeout(300);
  const before = events(mock, 'target_hover').length;
  mock.center();
  mock.pose(poseAt([0.45, -0.13, 0.02]));
  await expect.poll(async () => (await handState(page))?.[0]).toBe(-0.05);
  await page.waitForTimeout(300);
  expect(events(mock, 'target_hover')).toHaveLength(before);
});

test('a game that throws shows the error and leaves the runtime working', async ({ page, mock }) => {
  await serveGame(page, 'broken', `export default () => ({
    update({ pressed }) { if (pressed.has('b')) throw new Error('The dragon has no wings'); } });`);
  await open(page, mock, '&game=broken&debug=1');
  await expect(errorBox(page)).toBeHidden();
  // Press and release at once: the game must still see it.
  mock.pose(poseAt([0, 0, 0], [0, 0, 0, 1], ['b']));
  mock.pose(poseAt());
  await expect(errorBox(page)).toContainText('The dragon has no wings');
  await expect(errorBox(page)).toContainText('/src/games/broken.ts');

  mock.pose(poseAt([0.3, 0, 0]));
  await expect(page.locator('#debug')).toContainText('tracker   mock');
  expect(await page.evaluate(() => (window as any).wii.connection.pose.position[0])).toBe(0.3);
  expect(mock.connections).toBe(1);
});

test('a missing game and an error while starting are readable', async ({ page, mock }) => {
  await open(page, mock, '&game=nothere');
  await expect(errorBox(page)).toContainText('Could not load “nothere”');
  await serveGame(page, 'badstart', `export default () => { throw new Error('No map'); };`);
  await page.goto(`/?port=${mock.port}&game=badstart`);
  await expect(errorBox(page)).toContainText('No map');
});

test('editing a game replaces it, through a syntax error, on the same connection', async ({ page, mock }) => {
  const file = resolve(import.meta.dirname, '../src/games/tmp-hot.ts');
  const code = (text: string) => `import type { Kit } from '../runtime/game';
export default ({ hud }: Kit) => { hud.textContent = '${text}'; return { update() {} }; };\n`;
  try {
    writeFileSync(file, code('first'));
    await open(page, mock, '&game=tmp-hot');
    const hud = page.locator('#hud');
    // Vite's file watcher merges changes made within 50 ms of each other.
    const save = async (text: string) => {
      await page.waitForTimeout(200);
      writeFileSync(file, text);
    };
    await expect(hud).toHaveText('first');
    await save(code('second'));
    await expect(hud).toHaveText('second');
    await save('export default ( => {');
    await expect(errorBox(page)).toContainText('tmp-hot.ts');
    await save(code('third'));
    await expect(hud).toHaveText('third');
    await expect(errorBox(page)).toBeHidden();
    expect(mock.connections).toBe(1);
  } finally {
    rmSync(file, { force: true });
  }
});

test('says what is disconnected and reconnects', async ({ page, mock }) => {
  await open(page, mock);
  const notice = page.locator('#notice');
  mock.pose(poseAt([0.1, 0, 0]));
  await expect.poll(async () => (await handState(page))?.[0]).toBe(0.1);
  await expect(notice).toBeHidden();

  mock.status({ connected: false, message: 'Press any button' });
  await expect(notice).toContainText('Wii Remote disconnected');
  await expect(notice).toContainText('Press any button');
  mock.status({ connected: true, message: '' });
  await expect(notice).toBeHidden();

  const { port } = mock;
  await mock.close();
  await expect(notice).toContainText('Controller program not running');
  expect((await handState(page))[0]).toBe(0.1);
  const again = await startMock({ port });
  try {
    await expect.poll(() => again.connections).toBe(1);
    await expect(notice).toBeHidden();
    again.pose(poseAt([0.2, 0, 0]));
    await expect.poll(async () => (await handState(page))?.[0]).toBe(0.2);
  } finally {
    await again.close();
  }
});

test('the debug overlay counts lost poses and toggles with D', async ({ page, mock }) => {
  await open(page, mock);
  const debug = page.locator('#debug');
  await expect(debug).toBeHidden();
  await page.keyboard.press('d');
  mock.pose(poseAt());
  mock.skip(3);
  mock.pose(poseAt());
  await expect(debug).toContainText('lost      3 in 1 gaps');
  await expect(debug).toContainText('source    simulated');
  await page.keyboard.press('c');
  await expect.poll(() => mock.received.some((m: any) => m.type === 'center')).toBe(true);
});
