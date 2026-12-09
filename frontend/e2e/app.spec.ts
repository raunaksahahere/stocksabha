import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const API = "http://127.0.0.1:8010";
const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

async function audit(page: Page) {
  const res = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(res.violations, JSON.stringify(res.violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })), null, 2)).toEqual([]);
}

async function forecasts(page: Page): Promise<Record<string, number>> {
  const r = await page.request.get(`${API}/forecasts`);
  const body = await r.json();
  const list: { company: string; probability: number }[] = Array.isArray(body) ? body : body.forecasts ?? Object.values(body);
  return Object.fromEntries(list.map((f) => [f.company, f.probability]));
}

test.beforeEach(async ({ page }) => {
  // the first-visit disclaimer has its own test; skip it elsewhere
  await page.addInitScript(() => localStorage.setItem("stocksabha-first-visit", "1"));
});

test("first visit shows the disclaimer dialog with focus inside it, and it passes axe", async ({ page }) => {
  await page.addInitScript(() => localStorage.removeItem("stocksabha-first-visit"));
  await page.goto("/");
  const dialog = page.getByRole("dialog", { name: /before you start/i });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("button", { name: /i understand/i })).toBeFocused();
  await audit(page);
  await dialog.getByRole("button", { name: /i understand/i }).click();
  await expect(dialog).toBeHidden();
});

test("keyboard: skip link moves focus to the main content; desk passes axe", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: /skip to content/i });
  await expect(skip).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#main$/);
  await audit(page);
});

test("company page shows a cited forecast, the risk meter and the 'why not' case", async ({ page }) => {
  await page.goto("/company/TCS");
  await expect(page.getByRole("heading", { name: /^TCS/, level: 1 })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("meter")).toHaveAttribute("aria-valuenow", /^[1-5]$/);
  await expect(page.getByRole("heading", { name: /why not\?/i })).toBeVisible();
  await page.getByRole("button", { name: /^open source 1:/i }).first().click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText(/Rs [\d,]+\.\d Cr|%/);
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
  await audit(page);
});

test("the Sabha convenes, every seat speaks, and a resolution is read", async ({ page }) => {
  await page.goto("/sabha/TCS");
  // opening a company's Sabha convenes it straight away (replay mode when no LLM is reachable)
  const skip = page.getByRole("button", { name: /skip ahead/i });
  if (await skip.isVisible().catch(() => false)) await skip.click();
  await expect(page.getByText(/fig\. 3 · resolution/i)).toBeVisible({ timeout: 30_000 });
  const speeches = page.locator("main article");
  expect(await speeches.count()).toBeGreaterThanOrEqual(9);
  await expect(speeches.first()).toContainText(/Order\. This Sabha is convened on TCS/);
  // audit the settled page: the agenda chips cross-fade for 0.3 s when the last stage lights up
  await expect(page.locator(".agenda li.now")).toContainText(/resolution/i);
  await page.waitForTimeout(400);
  await audit(page);
});

test("market shock: a poisoned document is blocked and no forecast moves", async ({ page }) => {
  const before = await forecasts(page);
  await page.goto("/judge");
  await page.getByRole("group", { name: /presets/i }).getByRole("button", { name: /poisoned document/i }).click();
  await page.getByRole("button", { name: /add to feed & re-run/i }).click();
  await expect(page.locator(".verdict-banner")).toContainText(/manipulative|dropped|blocked|quarantin/i, { timeout: 60_000 });
  expect(await forecasts(page)).toEqual(before);
  await audit(page);
});

test("market shock: a fake fraud rumour is held pending verification and no forecast moves", async ({ page }) => {
  const before = await forecasts(page);
  await page.goto("/judge");
  await page.getByRole("group", { name: /presets/i }).getByRole("button", { name: /fraud rumour/i }).click();
  await page.getByRole("button", { name: /add to feed & re-run/i }).click();
  await expect(page.locator(".verdict-banner")).toContainText(/pending|verification|manipulative/i, { timeout: 60_000 });
  expect(await forecasts(page)).toEqual(before);
});

for (const path of ["/", "/company/HDFCBANK", "/judge", "/portfolio"]) {
  test(`320 px wide: ${path} reflows without horizontal scrolling`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 });
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    const { scroll, width } = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, width: window.innerWidth }));
    expect(scroll).toBeLessThanOrEqual(width);
  });
}
