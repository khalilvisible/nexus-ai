import type { FullConfig } from "@playwright/test";

// Playwright's webServer readiness only waits for the Vite port, but the
// API on :8765 may still be starting (migrations, seeding) when the first
// workers fire. The Vite proxy then returns 500/ECONNREFUSED and tests
// that touch the API immediately (health check, POST /api/projects)
// flake. Wait for the backend health endpoint before running anything.
export default async function globalSetup(_config: FullConfig) {
  const healthUrl = process.env.NEXUS_E2E_API_HEALTH ?? "http://127.0.0.1:8765/api/health";
  const deadline = Date.now() + 90_000;
  let lastError: unknown = null;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(healthUrl);
      if (response.ok) {
        return;
      }
      lastError = new Error(`health returned ${response.status}`);
    } catch (error) {
      lastError = error;
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`Backend did not become healthy at ${healthUrl}: ${String(lastError)}`);
}
