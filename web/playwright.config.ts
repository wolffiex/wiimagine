import { defineConfig } from '@playwright/test';
import { browserOptions } from './scripts/browser.mjs';

const { channel, args } = browserOptions;

export default defineConfig({
  testDir: 'tests',
  outputDir: 'test-results',
  // Only the list: an HTML report would trigger Vite reloads.
  reporter: 'list',
  // Drawing without a GPU is slow, so run one page at a time.
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 20_000 },
  use: {
    baseURL: 'http://127.0.0.1:5199',
    viewport: { width: 640, height: 360 },
    channel,
    launchOptions: { args },
  },
  webServer: { command: 'npx vite --port 5199', url: 'http://127.0.0.1:5199', reuseExistingServer: false },
});
