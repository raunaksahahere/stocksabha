import { cleanup, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import App from "../App";
import { AppProvider } from "../context";

beforeAll(() => {
  window.scrollTo = () => undefined;
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext; // jsdom has no canvas
  window.matchMedia ??= ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, onchange: null, addListener() {}, removeListener() {}, dispatchEvent: () => false })) as typeof window.matchMedia;
});
afterEach(cleanup);

async function audit(path: string, firstVisit = false) {
  localStorage.setItem("stocksabha-first-visit", firstVisit ? "0" : "1");
  window.history.pushState({}, "", path);
  const { container } = render(
    <AppProvider>
      <App />
    </AppProvider>,
  );
  await screen.findAllByRole("heading", { level: 1 }, { timeout: 4000 });
  // jsdom has no layout engine, so colour contrast is checked separately (design tokens meet WCAG AA).
  const res = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  return res.violations.map((v) => `${v.id}: ${v.nodes.length} node(s) — ${v.help}`);
}

describe("accessibility (axe-core, WCAG 2.1 A/AA rules)", () => {
  for (const path of ["/", "/portfolio", "/flagged", "/judge", "/method"]) {
    it(`${path} has no violations`, async () => {
      expect(await audit(path)).toEqual([]);
    });
  }

  it("first-visit disclaimer is an accessible modal that takes focus", async () => {
    expect(await audit("/", true)).toEqual([]);
    const dialog = screen.getByRole("dialog", { name: /before you start/i });
    expect(dialog.contains(document.activeElement)).toBe(true);
  });

  it("offers a skip link to the main content", async () => {
    await audit("/");
    expect(screen.getByRole("link", { name: /skip to content/i }).getAttribute("href")).toBe("#main");
  });
});
