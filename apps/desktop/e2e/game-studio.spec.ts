import { expect, test } from "@playwright/test";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";

test.describe("Game Studio", () => {
  test("lists engines and MCP presets, then scaffolds a real Godot project", async ({ page }) => {
    const directory = await fs.mkdtemp(path.join(os.tmpdir(), "nexus-e2e-game-"));
    const response = await page.request.post("/api/projects", {
      data: { name: "E2E Game", path: directory, description: "Game Studio journey" },
    });
    expect(response.status()).toBe(201);
    const project = await response.json();

    await page.addInitScript(
      ([key, value]) => localStorage.setItem(key, value),
      ["nexus.activeProject", project.id]
    );

    await page.goto("/games");
    await expect(page.getByText("3D Game Creator").first()).toBeVisible();
    await expect(page.getByRole("button", { name: /Godot 4/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /Unity/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /Blender/ })).toBeVisible();
    await expect(page.getByText("Engine MCP").first()).toBeVisible();

    await page.getByRole("button", { name: /Generate 3D project/i }).click();
    await expect(page.getByText(/generated$/)).toBeVisible();
    await expect(page.getByText("project.godot").first()).toBeVisible();

    const written = await fs.stat(path.join(directory, "project.godot"));
    expect(written.isFile()).toBeTruthy();
  });
});
