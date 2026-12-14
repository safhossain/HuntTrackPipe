// Browser tests (DESIGN.md section 17). Starts its own sandbox: throwaway data,
// fake providers, and ports apart from both `npm run dev` and `npm run sandbox`.
import { defineConfig } from '@playwright/test'
import { SANDBOX_DIR, UI_URL } from './e2e/env'

export default defineConfig({
  testDir: './e2e',
  // One sandbox and one workbook are shared, so tests run one at a time.
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: UI_URL,
    // The installed Edge: no browser download. HTP_E2E_CHANNEL=chrome to switch.
    channel: process.env.HTP_E2E_CHANNEL || 'msedge',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: `npm run sandbox -- --api-port 8120 --ui-port 5290 --fake-port 8121 --dir "${SANDBOX_DIR}"`,
    cwd: '..',
    url: `${UI_URL}/api/health`,
    reuseExistingServer: false,
    timeout: 90_000,
  },
})
