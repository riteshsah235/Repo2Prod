import { defineConfig, devices } from '@playwright/test'

// Uses an installed Chrome when CHROME_PATH is set (CI images and sandboxes without downloads).
const launchOptions = process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}
const base = { launchOptions }

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 120_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: process.env.E2E_BASE_URL || 'http://127.0.0.1:4173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    { name: 'phone-se', use: { ...devices['iPhone SE'], browserName: 'chromium', ...base } },
    { name: 'phone-android', use: { ...devices['Pixel 7'], ...base } },
    { name: 'tablet', use: { ...devices['iPad Mini'], browserName: 'chromium', ...base } },
    { name: 'laptop', use: { viewport: { width: 1280, height: 800 }, ...base } },
    { name: 'desktop', use: { viewport: { width: 1920, height: 1080 }, ...base } },
  ],
})
