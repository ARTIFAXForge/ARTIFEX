import { defineConfig, devices } from '@playwright/test'

const frontendPort = 5196
const apiPort = 4016

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  retries: 0,
  reporter: 'list',
  use: {
    baseURL: `http://127.0.0.1:${frontendPort}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: {
    command: 'node scripts/dev-with-mock.mjs',
    url: `http://127.0.0.1:${frontendPort}/login`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      ARTIFEX_FRONTEND_PORT: String(frontendPort),
      ARTIFEX_PREVIEW_PORT: String(apiPort),
    },
  },
})
