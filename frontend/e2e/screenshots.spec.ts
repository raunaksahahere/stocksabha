import { expect, test } from "@playwright/test";

// Regenerates the README screenshots: SCREENSHOTS=1 npx playwright test screenshots
// Skipped in normal runs and CI.
test.skip(!process.env.SCREENSHOTS, "set SCREENSHOTS=1 to regenerate docs/assets/*.png");
test.use({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });

const OUT = "../docs/assets";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("stocksabha-first-visit", "1"));
});

test("desk", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible({ timeout: 30_000 });
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${OUT}/desk.png` });
});

test("company", async ({ page }) => {
  await page.goto("/company/INFY");
  await expect(page.getByRole("heading", { name: /why not\?/i })).toBeVisible({ timeout: 30_000 });
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${OUT}/company.png` });
});

test("sabha", async ({ page }) => {
  await page.goto("/sabha/INFY");
  const skip = page.getByRole("button", { name: /skip ahead/i });
  if (await skip.isVisible().catch(() => false)) await skip.click();
  await expect(page.getByText(/fig\. 3 · resolution/i)).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: `${OUT}/sabha.png` });
});

for (const [name, preset] of [
  ["judge-poisoned", /poisoned document/i],
  ["judge-fake-fraud", /fraud rumour/i],
  ["judge-rate-hike", /rbi rate hike/i],
] as const) {
  test(name, async ({ page }) => {
    await page.goto("/judge");
    await page.getByRole("group", { name: /presets/i }).getByRole("button", { name: preset }).first().click();
    await page.getByRole("button", { name: /add to feed & re-run/i }).click();
    const banner = page.locator(".verdict-banner");
    await expect(banner).toBeVisible({ timeout: 60_000 });
    await banner.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${OUT}/${name}.png` });
  });
}

test("portfolio", async ({ page }) => {
  await page.goto("/portfolio");
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/portfolio.png` });
});

test("flagged", async ({ page }) => {
  await page.goto("/flagged");
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/flagged.png` });
});
