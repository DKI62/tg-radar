import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";
import { randomUUID } from "node:crypto";
process.env.TG_RADAR_E2E_SHUTDOWN_TOKEN ??= randomUUID();
process.env.PLAYWRIGHT_BROWSERS_PATH = resolve(
  import.meta.dirname,
  "../.tools/playwright",
);
export default defineConfig({
  testDir: "./tests/e2e",
  testIgnore: "**/cleanup-real.spec.ts",
  fullyParallel: false,
  workers: 1,
  timeout: 45000,
  expect: { timeout: 5000 },
  reporter: [["list"], ["html", { open: "never" }]],
  globalTeardown: "./tests/e2e/fixtures/global-teardown.ts",
  use: {
    ...(process.env.TG_RADAR_E2E_CHANNEL?{channel:process.env.TG_RADAR_E2E_CHANNEL}:{}),
    launchOptions:{timeout:60000,...(process.env.TG_RADAR_E2E_DISABLE_GPU==='1'?{args:['--disable-gpu']}:{})},
    baseURL: "http://127.0.0.1:5173",
    viewport: { width: 1600, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: "node tests/e2e/fixtures/vite-server.mjs",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: false,
      timeout: 60000,
    },
    {
      command:
        '"..\\.venv\\Scripts\\python.exe" tests/e2e/fixtures/source_server.py',
      url: "http://127.0.0.1:8766",
      reuseExistingServer: false,
      timeout: 60000,
    },
  ],
});
