import { defineConfig, devices } from "@playwright/test";
import os from "node:os";
import path from "node:path";

const port = process.env.NEXUS_E2E_PORT ?? "5173";

export default defineConfig({
  testDir: "./e2e",
  // Wait for the backend on :8765 too, not just Vite on :5173 (see
  // e2e/global-setup.ts); otherwise early workers race API startup.
  globalSetup: "./e2e/global-setup.ts",
  timeout: 60_000,
  fullyParallel: false,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: "retain-on-failure",
    headless: true,
    navigationTimeout: 120_000,
  },
  webServer: {
    command: "npm run dev:web",
    cwd: "../..",
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: true,
    timeout: 120_000,
    stdout: "pipe",
    stderr: "pipe",
    env: {
      ...process.env,
      VITE_PORT: port,
      NEXUS_DATA_DIR: path.join(os.tmpdir(), "nexus-e2e-data"),
    },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
