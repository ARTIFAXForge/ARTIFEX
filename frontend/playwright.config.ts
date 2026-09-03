import { defineConfig, devices } from '@playwright/test'

const frontendPort = 5196
const apiPort = 4016

// 本地没有 Playwright 下载的浏览器时，可以用系统 Chrome 跑同一套 spec：
//   ARTIFEX_E2E_BROWSER_CHANNEL=chrome npm run test:e2e
// CI 不设该变量，仍用 `npx playwright install chromium` 装的 chromium。
const browserChannel = process.env.ARTIFEX_E2E_BROWSER_CHANNEL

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
      use: {
        ...devices['Desktop Chrome'],
        ...(browserChannel ? { channel: browserChannel } : {}),
      },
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
