import { existsSync } from 'node:fs';

/** Installed Chrome if there is one, else Playwright's own, drawing WebGL without a GPU. */
export const browserOptions = {
  channel: existsSync('/usr/bin/google-chrome-stable') ? 'chrome' : undefined,
  args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--autoplay-policy=no-user-gesture-required'],
};
