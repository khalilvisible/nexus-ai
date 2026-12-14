import { expect, test } from "@playwright/test";

const routes = ["/", "/chat", "/projects", "/files", "/agents", "/workflows", "/skills", "/terminal", "/settings", "/games"];

test("no uncaught page errors across routes", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(`console: ${message.text()}`);
  });
  for (const route of routes) {
    await page.goto(route);
    await page.waitForTimeout(700);
  }
  expect(errors, errors.join("\n")).toEqual([]);
});
