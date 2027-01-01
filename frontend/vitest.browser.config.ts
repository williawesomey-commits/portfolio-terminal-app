import { defineConfig } from 'vitest/config';

// The checks that need a real browser: npm run check
const check = { testTimeout: 40_000, hookTimeout: 40_000 };
const SPEED = 'tests/browser/speed.check.ts';
export default defineConfig({
  test: {
    projects: [
      { test: { ...check, name: 'browser', include: ['tests/browser/*.check.ts'], exclude: [SPEED], sequence: { groupOrder: 0 } } },
      // By itself once the others are done, because it measures how fast this Mac draws.
      { test: { ...check, name: 'speed', include: [SPEED], sequence: { groupOrder: 1 } } },
    ],
  },
});
