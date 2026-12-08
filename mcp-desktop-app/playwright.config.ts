import { defineConfig } from "@playwright/test";
import fs from "node:fs/promises";
import path from "node:path";

process.env.PLAYWRIGHT_BROWSERS_PATH ||= "0";

const videosDir = path.resolve(__dirname, "videos");

export default defineConfig({
  testDir: "./e2e",
  outputDir: "test-results",
  globalSetup: async () => {
    await fs.rm(videosDir, { recursive: true, force: true });
    await fs.mkdir(videosDir, { recursive: true });
  },
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [
    ["list"],
    ["html", { outputFolder: "playwright-report", open: "never" }]
  ],
  use: {
    baseURL: "http://127.0.0.1:5173",
    viewport: { width: 1280, height: 800 },
    video: { mode: "on", size: { width: 1280, height: 800 } },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    launchOptions: { slowMo: 150 }
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  webServer: [
    {
      command: "node test-server.cjs",
      url: "http://127.0.0.1:9999/health",
      reuseExistingServer: true,
      timeout: 15_000
    },
    {
      command: "npm run dev",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: true,
      timeout: 30_000
    }
  ]
});
