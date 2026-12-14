// Browser Automation runner (Milestone 0.3.0, pillar B; context isolation in 0.4.0 Phase D).
// Invoked by services/browser.py over stdin/stdout with a single JSON payload.
// playwright-core and Chromium are located by services/browser.py detection
// (packaged resources/browser, provisioned data-dir runtime, or dev workspace)
// and passed in the payload. Each run uses a fresh incognito browser context.
// Reports structured JSON on stdout; never writes anything else to stdout.

import { createRequire } from "node:module";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);

function candidateModulePaths(payload) {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const repoRoot = path.resolve(here, "..", "..", "..", "..");
  const candidates = [];
  if (payload.playwrightCore) candidates.push(payload.playwrightCore);
  candidates.push(path.join(repoRoot, "apps", "desktop", "node_modules", "playwright-core"));
  candidates.push(path.join(repoRoot, "node_modules", "playwright-core"));
  return candidates;
}

async function loadPlaywright(payload) {
  for (const candidate of candidateModulePaths(payload)) {
    try {
      const esm = path.join(candidate, "index.mjs");
      if (existsSync(esm)) return await import(pathToFileURL(esm).href);
      if (existsSync(candidate)) return require(candidate);
    } catch {
      // fall through to next candidate / bare specifier
    }
  }
  try {
    return await import("playwright-core");
  } catch {
    return null;
  }
}

async function snapshot(page) {
  const title = await page.title().catch(() => "");
  const url = page.url();
  const bodyText = await page.evaluate(() => document.body?.innerText ?? "").catch(() => "");
  const links = await page
    .evaluate(() =>
      Array.from(document.querySelectorAll("a[href]"))
        .slice(0, 100)
        .map((a) => ({ href: a.href, text: (a.innerText || "").trim().slice(0, 200) })),
    )
    .catch(() => []);
  return {
    title: title || null,
    url,
    text: String(bodyText).slice(0, 8000),
    links,
  };
}

async function runStep(page, step, ctx) {
  switch (step.action) {
    case "goto": {
      const response = await page.goto(step.url, {
        waitUntil: step.waitUntil || "domcontentloaded",
        timeout: step.timeout || 30000,
      });
      return { status: response ? response.status() : null, url: page.url() };
    }
    case "snapshot":
      return await snapshot(page);
    case "click":
      await page.click(step.selector, { timeout: step.timeout || 15000 });
      return { clicked: step.selector, url: page.url() };
    case "fill":
      await page.fill(step.selector, String(step.value ?? ""), { timeout: step.timeout || 15000 });
      return { filled: step.selector };
    case "press":
      await page.keyboard.press(String(step.key));
      return { pressed: step.key };
    case "wait":
      await page.waitForTimeout(Math.min(Number(step.ms || 1000), 60000));
      return { waited_ms: Number(step.ms || 1000) };
    case "wait_selector":
      await page.waitForSelector(step.selector, {
        state: step.state || "visible",
        timeout: step.timeout || 15000,
      });
      return { found: step.selector };
    case "assert_text": {
      const expected = String(step.text);
      const text = await page.evaluate(() => document.body?.innerText ?? "");
      if (!text.includes(expected)) {
        throw new Error(`assert_text failed: page does not contain ${JSON.stringify(expected.slice(0, 120))}`);
      }
      return { found_text: expected.slice(0, 200) };
    }
    case "assert_selector": {
      const count = await page.locator(step.selector).count();
      if (count === 0) throw new Error(`assert_selector failed: no element matches ${step.selector}`);
      return { found: step.selector, count };
    }
    case "screenshot": {
      ctx.shotIndex += 1;
      const name = `${String(ctx.shotIndex).padStart(2, "0")}.png`;
      const file = path.join(ctx.shotsDir, name);
      await page.screenshot({ path: file, fullPage: Boolean(step.fullPage) });
      return { screenshot: file, name };
    }
    default:
      throw new Error(`Unsupported action: ${step.action}`);
  }
}

async function main() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  let payload;
  try {
    payload = JSON.parse(Buffer.concat(chunks).toString("utf-8") || "{}");
  } catch (error) {
    console.log(JSON.stringify({ ok: false, error: `Invalid JSON payload: ${error.message}` }));
    process.exit(2);
  }
  const playwright = await loadPlaywright(payload);
  if (!playwright) {
    console.log(
      JSON.stringify({
        ok: false,
        code: "PLAYWRIGHT_UNAVAILABLE",
        error:
          "playwright-core module not found (packaged: resources/browser). Run scripts/provision-browser-runtime.ps1 or set NEXUS_PLAYWRIGHT_CORE.",
      }),
    );
    process.exit(3);
  }
  const steps = Array.isArray(payload.steps) ? payload.steps : [];
  const ctx = { shotsDir: payload.shotsDir || ".", shotIndex: 0 };
  let browser;
  let context;
  const results = [];
  try {
    browser = await playwright.chromium.launch({
      headless: true,
      executablePath: payload.chromiumPath || undefined,
    });
    // Fresh incognito context per run: no cookies/storage leak between runs.
    context = await browser.newContext();
    const page = await context.newPage();
    let failed = false;
    for (let i = 0; i < steps.length; i += 1) {
      const step = steps[i];
      if (failed && payload.stopOnError !== false) {
        results.push({ step: i, action: step.action, ok: false, skipped: true });
        continue;
      }
      try {
        const detail = await runStep(page, step, ctx);
        results.push({ step: i, action: step.action, ok: true, ...detail });
      } catch (error) {
        failed = true;
        results.push({ step: i, action: step.action, ok: false, error: String(error.message || error).slice(0, 1000) });
      }
    }
    console.log(JSON.stringify({ ok: !failed, results }));
  } catch (error) {
    console.log(JSON.stringify({ ok: false, error: String(error.message || error).slice(0, 1500), results }));
    process.exitCode = 4;
  } finally {
    if (context) await context.close().catch(() => {});
    if (browser) await browser.close().catch(() => {});
  }
}

main();
