import { defineConfig } from '@playwright/test'

// No default webServer: tests must name a verified isolated workspace first.
export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  outputDir: '../artifacts/P2-01/playwright',
  use: { baseURL: 'http://127.0.0.1:4173', trace: 'retain-on-failure' },
})
