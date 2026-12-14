import { expect, test } from "@playwright/test";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";

test.describe("NEXUS AI user journey", () => {
  test("dashboard loads and the backend is healthy", async ({ page }) => {
    const health = await page.request.get("/api/health");
    expect(health.ok()).toBeTruthy();
    expect((await health.json()).app).toBe("NEXUS AI");

    await page.goto("/");
    await expect(page.getByText("NEXUS AI").first()).toBeVisible();
  });

  test("diagnostics panel explains the runtime", async ({ page }) => {
    await page.goto("/settings");
    await page.getByRole("button", { name: /diagnostics/i }).click();
    await expect(page.getByText("Backend", { exact: true })).toBeVisible();
    await expect(page.getByText("Healthy").first()).toBeVisible();
    await expect(page.getByText(/Backend log|Web development mode/).first()).toBeVisible();
  });

  test("provider discovery errors are visible to the user", async ({ page }) => {
    await page.route("**/api/providers/discover", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          models: [],
          providers: [
            {
              provider_id: "openrouter",
              name: "OpenRouter",
              ok: false,
              models: 0,
              error: "Missing API key: add credentials for this provider in Settings",
              latency_ms: 1,
            },
          ],
          discovered_at: new Date().toISOString(),
        }),
      });
    });

    await page.goto("/settings");
    await page.getByRole("button", { name: /discover models/i }).click();
    await expect(page.getByText(/Missing API key/).first()).toBeVisible();
  });

  test("a project created through the API appears in the workspace", async ({ page }) => {
    const directory = await fs.mkdtemp(path.join(os.tmpdir(), "nexus-e2e-project-"));
    const response = await page.request.post("/api/projects", {
      data: { name: "E2E Project", path: directory, description: "Playwright journey" },
    });
    expect(response.status()).toBe(201);

    await page.goto("/projects");
    await expect(page.getByText("E2E Project").first()).toBeVisible();
  });

  test("chat workspace renders without a model and shows an honest empty state", async ({ page }) => {
    await page.goto("/chat");
    await expect(page.getByText("What should NEXUS build?")).toBeVisible();
    await expect(page.getByText(/No live models yet|Describe an outcome/).first()).toBeVisible();
  });

  test("screenshot verification permission can be enabled", async ({ page }) => {
    await page.goto("/settings");
    await page.getByRole("button", { name: "Permissions" }).click();
    const toggle = page.getByRole("button", { name: "Screenshot verification" });
    await expect(toggle).toBeVisible();
    if ((await toggle.getAttribute("aria-pressed")) !== "true") await toggle.click();
    await expect(toggle).toHaveAttribute("aria-pressed", "true");
  });

  test("workflow and skills pages render", async ({ page }) => {
    await page.goto("/workflows");
    await expect(page.getByText(/Workflow/i).first()).toBeVisible();
    await page.goto("/skills");
    await expect(page.getByText(/Skill/i).first()).toBeVisible();
  });
});
