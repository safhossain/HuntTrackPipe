// Browser tests. Each run starts its own sandbox: throwaway data, fake providers, its own free ports (e2e/env.ts).
// `npm run test:e2e` runs the projects side by side (e2e/run.mjs); with arguments it is plain `playwright test`.
import { defineConfig } from '@playwright/test'
import { ARTIFACTS_DIR, RUN, SANDBOX_DIR, SERVER_LOG, UI_URL } from './e2e/env'

export default defineConfig({
  testDir: './e2e',
  // One sandbox and one workbook are shared within a run, so its tests go one at a time...
  workers: 1,
  // ...but any test may go to any run: this lets --shard split files.
  fullyParallel: true,
  retries: 0,
  // Generous, because runs share the machine (and LibreOffice): a passing test never waits this long.
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  outputDir: ARTIFACTS_DIR,
  use: {
    baseURL: UI_URL,
    trace: 'retain-on-failure',
    screenshot: process.env.HTP_E2E_SCREENSHOTS ? 'on' : 'only-on-failure',
  },
  // Installed browsers: no download. HTP_E2E_CHANNEL=chrome replaces Edge.
  projects: [
    { name: 'edge', use: { channel: process.env.HTP_E2E_CHANNEL || 'msedge' } },
    // The browser the app is really used in. "moz-firefox" drives the normal, installed Firefox in a fresh profile.
    { name: 'firefox', use: { browserName: 'firefox', channel: 'moz-firefox' } },
  ],
  webServer: {
    command: `npm run sandbox -- --api-port ${RUN.api} --ui-port ${RUN.ui} --fake-port ${RUN.fake} --dir "${SANDBOX_DIR}" --log-file "${SERVER_LOG}"`,
    cwd: '..',
    url: `${UI_URL}/api/health`,
    reuseExistingServer: false,
    timeout: 90_000,
  },
})
