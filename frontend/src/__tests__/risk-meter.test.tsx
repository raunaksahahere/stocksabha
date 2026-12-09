import { cleanup, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { RiskMeter } from "../components/bits";

afterEach(cleanup);

describe("RiskMeter", () => {
  it("exposes the level as an accessible meter with reasons", async () => {
    const { container } = render(<RiskMeter level={4} label="High risk" factors={["large price swings", "results inside the window"]} />);
    const meter = screen.getByRole("meter");
    expect(meter.getAttribute("aria-valuenow")).toBe("4");
    expect(meter.getAttribute("aria-valuetext")).toBe("4 of 5: High risk");
    expect(container.querySelectorAll(".risk-bar.on")).toHaveLength(4);
    expect(screen.getByText("results inside the window")).toBeTruthy();
    const res = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(res.violations).toEqual([]);
  });
});
